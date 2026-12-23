#!/usr/bin/env python3
"""wf.py - 工作流 Skill 的脚手架与维护工具。

使用 Python 3 标准库，维护查新可联网并复用 gh。所有技能路径在运行时探测，
文件里不写入具体的用户目录。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime
from pathlib import Path

WF_PREFIX = "wf-"
MAKER_ROOT = Path(__file__).resolve().parent.parent
NAME_RE = re.compile(r"^wf-[a-z0-9]+(?:-[a-z0-9]+)*$")
SKIP_DIRS = {
    ".git",
    ".idea",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".venv",
    ".vscode",
    "__pycache__",
    "dist",
    "node_modules",
}
MAX_HASH_BYTES = 2 * 1024 * 1024
MAX_STORED_FILES = 60

CREDENTIAL_FILENAMES = {
    ".env",
    ".git-credentials",
    ".netrc",
    ".npmrc",
    ".pypirc",
    "credentials.json",
    "id_ed25519",
    "id_rsa",
    "secrets.json",
    "service-account.json",
}
CREDENTIAL_SUFFIXES = {".jks", ".key", ".p12", ".pem", ".pfx", ".ppk"}
CREDENTIAL_EXEMPT = ("example", "sample", "template")

TEXT_SUFFIXES = {
    ".cfg",
    ".conf",
    ".css",
    ".csv",
    ".html",
    ".ini",
    ".js",
    ".json",
    ".md",
    ".mdx",
    ".mjs",
    ".ps1",
    ".py",
    ".sh",
    ".toml",
    ".ts",
    ".txt",
    ".yaml",
    ".yml",
}
TEXT_FILENAMES = {"Dockerfile", "Makefile"}

# 检测用的模式本身也要避开这些字面量，否则扫描自带源码时会自我命中。
# 三个平台用户目录的写法都拆成两段拼接，运行结果不变。
PERSONAL_PATH_SUBS = (
    (
        re.compile(
            r"[A-Za-z]:[\\/]+Use" r"rs[\\/]+"
            r"(?!(?:Public|Default(?: User)?|All Users)(?:[\\/]+|$))"
            r"[A-Za-z0-9._ -]+[\\/]+",
            re.IGNORECASE,
        ),
        "~/",
    ),
    (re.compile("/Use" "rs/(?!Shared(?:/|$))[A-Za-z0-9._-]+/"), "~/"),
    (re.compile("/ho" "me/[A-Za-z0-9._-]+/"), "~/"),
    (re.compile("/ro" "ot/"), "~/"),
)

RELATION_LABELS = {
    "reference": "引用",
    "bundle": "内置",
    "inline": "只写步骤",
}


def today() -> str:
    return date.today().isoformat()


def home() -> Path:
    return Path.home()


def discover_roots() -> dict[str, Path]:
    """按优先级探测技能根目录。"""
    candidates = (
        ("shared", home() / ".agents" / "skills"),
        ("codex", home() / ".codex" / "skills"),
        ("claude", home() / ".claude" / "skills"),
        ("library", home() / ".config" / "magpie" / "library" / "skills"),
    )
    roots: dict[str, Path] = {}
    for name, path in candidates:
        if path.is_dir():
            roots[name] = path
    return roots


def magpie_library_file() -> Path:
    return home() / ".config" / "magpie" / "library.json"


def load_magpie_library() -> dict:
    path = magpie_library_file()
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def parse_frontmatter(text: str) -> dict[str, str]:
    """解析顶层的 key: value，并支持 > 与 | 块标量。"""
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    if end == -1:
        return {}
    block = text[3:end].splitlines()
    fields: dict[str, str] = {}
    index = 0
    while index < len(block):
        line = block[index]
        match = re.match(r"^([A-Za-z][A-Za-z0-9_-]*):[ \t]*(.*)$", line)
        if not match:
            index += 1
            continue
        key = match.group(1)
        value = match.group(2).strip()
        if value[:1] in {">", "|"}:
            body: list[str] = []
            index += 1
            while index < len(block) and (
                not block[index].strip() or block[index][:1] in {" ", "\t"}
            ):
                body.append(block[index].strip())
                index += 1
            fields[key] = " ".join(part for part in body if part)
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        fields[key] = value
        index += 1
    return fields


def skill_version(path: Path) -> str:
    """读取 SKILL.md 里 metadata.version 的值。

    只扫描 frontmatter，按行缩进定位 metadata 块，不做跨行正则匹配。
    旧实现用 `(?:[ \\t]+.*\\n)*?` 配合 DOTALL 回溯，遇到几百 KB 的 SKILL.md
    会指数级膨胀（hana-app-creator 的 147 KB 文件直接卡死），这里改成线性扫描。
    """
    text = read_text(path / "SKILL.md") or ""
    if not text.startswith("---"):
        return ""
    end = text.find("\n---", 3)
    if end == -1:
        return ""

    in_metadata = False
    for line in text[3:end].splitlines():
        stripped = line.strip()
        if not in_metadata:
            if stripped == "metadata:":
                in_metadata = True
            continue
        # metadata 块到第一个顶格字段结束。
        if line and not line[0].isspace():
            break
        if stripped.startswith("version:"):
            value = stripped[len("version:") :].strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            return value.strip()
    return ""


def read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def is_credential(rel: Path) -> bool:
    name = rel.name.lower()
    if name.startswith(".env"):
        return not any(marker in name for marker in CREDENTIAL_EXEMPT)
    if name in CREDENTIAL_FILENAMES:
        return True
    return rel.suffix.lower() in CREDENTIAL_SUFFIXES


def is_text_file(path: Path) -> bool:
    return path.suffix.lower() in TEXT_SUFFIXES or path.name in TEXT_FILENAMES


def iter_files(skill_dir: Path):
    for path in sorted(skill_dir.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(skill_dir)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        yield path, rel


DIGEST_SKIP = {
    "sources.json",
    "README.md",
    "README_EN.md",
    "CHANGELOG.md",
    "LICENSE",
    ".gitignore",
}


def file_digests(skill_dir: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for path, rel in iter_files(skill_dir):
        if rel.as_posix() in DIGEST_SKIP:
            continue
        try:
            size = path.stat().st_size
        except OSError:
            continue
        if size > MAX_HASH_BYTES:
            out[rel.as_posix()] = f"size:{size}"
            continue
        try:
            data = path.read_bytes()
        except OSError:
            continue
        out[rel.as_posix()] = "sha256:" + hashlib.sha256(data).hexdigest()
    return out


def digest_of(files: dict[str, str]) -> str:
    hasher = hashlib.sha256()
    for key in sorted(files):
        hasher.update(key.encode("utf-8"))
        hasher.update(b"\0")
        hasher.update(files[key].encode("utf-8"))
        hasher.update(b"\n")
    return "sha256:" + hasher.hexdigest()


def skill_digest(skill_dir: Path) -> tuple[str, dict[str, str]]:
    files = file_digests(skill_dir)
    return digest_of(files), files


def scan_skills() -> list[dict]:
    """列出本机所有技能，按真实路径去重。"""
    roots = discover_roots()
    library_root = roots.get("library")
    library = load_magpie_library()
    library_entries = {
        item.get("name"): item
        for item in library.get("skills", [])
        if isinstance(item, dict) and item.get("name")
    }
    seen: set[Path] = set()
    records: list[dict] = []
    for root_name, root in roots.items():
        for child in sorted(root.iterdir(), key=lambda item: item.name):
            if child.name.startswith(".") or not child.is_dir():
                continue
            doc = child / "SKILL.md"
            if not doc.is_file():
                continue
            try:
                real = child.resolve()
            except OSError:
                continue
            if real in seen:
                continue
            seen.add(real)
            text = read_text(doc) or ""
            fields = parse_frontmatter(text)
            entry = None
            record_root = root_name
            record_rel = child.name
            if library_root is not None:
                try:
                    inside = real.relative_to(library_root.resolve())
                except (OSError, ValueError):
                    inside = None
                if inside is not None:
                    # 库里的技能可能被链接到别的 Agent 目录下，路径一律按库里的算
                    record_root = "library"
                    record_rel = inside.as_posix()
                    entry = library_entries.get(child.name)
            records.append(
                {
                    "name": child.name,
                    "root": record_root,
                    "rel": record_rel,
                    "path": str(child),
                    "description": fields.get("description", ""),
                    "provider": fields.get("x-provider", ""),
                    "source": describe_source(entry, fields, child),
                    "agents": list(entry.get("agents", [])) if entry else [],
                }
            )
    records.sort(key=lambda item: (item["name"]))
    return records


def describe_source(entry: dict | None, fields: dict, path: Path) -> dict:
    if entry:
        source = entry.get("source", {}) or {}
        kind = source.get("kind", "")
        if kind == "github":
            return {
                "kind": "github",
                "repo": source.get("repo", ""),
                "subpath": source.get("path", ""),
                "commit": entry.get("commit", ""),
                "label": "magpie 库",
            }
        if kind == "folder":
            return {"kind": "folder", "dir": source.get("dir", ""), "label": "magpie 库"}
        if not kind:
            # 库里有些记录把来源写成 from: owner/repo（例如手工移交进库的技能）。
            origin = entry.get("from", "") or ""
            if "/" in origin:
                return {
                    "kind": "github",
                    "repo": origin,
                    "subpath": "",
                    "commit": entry.get("commit", ""),
                    "label": "magpie 库",
                }
        return {"kind": kind or "library", "label": "magpie 库"}
    provider = fields.get("x-provider", "")
    if provider:
        return {"kind": "plugin", "provider": provider, "label": f"插件 {provider}"}
    return {"kind": "local", "label": "本机目录"}


def find_skill(name: str) -> dict | None:
    for record in scan_skills():
        if record["name"] == name:
            return record
    return None


def resolve_entry(entry: dict) -> Path | None:
    source = entry.get("source", {}) or {}
    roots = discover_roots()
    root = roots.get(source.get("root") or entry.get("root", ""))
    rel = source.get("rel") or entry.get("rel") or entry.get("name", "")
    candidate = root / rel if root else None
    if candidate is not None and candidate.exists():
        return candidate
    # 安装器可能把技能放到别的根目录；按名字兜底找一次，避免误报缺失。
    name = entry.get("name", "")
    if name:
        for record in scan_skills():
            if record["name"] == name:
                return Path(record["path"])
    return candidate


def bundle_dir_of(wf_dir: Path, entry: dict) -> Path | None:
    rel = entry.get("bundle", {}).get("dir", "")
    if not rel:
        return None
    path = wf_dir / rel
    return path if path.is_dir() else None


def find_wf(name: str) -> Path | None:
    for record in scan_skills():
        if record["name"] != name:
            continue
        path = Path(record["path"])
        if (path / "sources.json").is_file():
            return path
    return None


def list_workflows() -> list[Path]:
    found: list[Path] = []
    for record in scan_skills():
        if not record["name"].startswith(WF_PREFIX):
            continue
        path = Path(record["path"])
        if (path / "sources.json").is_file():
            found.append(path)
    return found


def load_sources(wf_dir: Path) -> dict:
    path = wf_dir / "sources.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SystemExit(f"无法读取 {path}：{exc}") from exc
    if not isinstance(data, dict):
        raise SystemExit(f"{path} 不是对象")
    data.setdefault("workflow", wf_dir.name)
    data.setdefault("sources", [])
    return data


def write_sources(wf_dir: Path, data: dict) -> None:
    data["updated"] = today()
    (wf_dir / "sources.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def source_by_name(data: dict, name: str) -> dict | None:
    for item in data["sources"]:
        if item.get("name") == name:
            return item
    return None


def record_of(record: dict) -> dict[str, str]:
    payload = dict(record["source"])
    payload["root"] = record["root"]
    payload["rel"] = record["rel"]
    return payload


def refresh_env(wf_dir: Path, quiet: bool = False, data=None) -> dict:
    data = load_sources(wf_dir) if data is None else data
    # 先定下 updated，再渲染，保证清单里的日期与 sources.json 一致。
    data["updated"] = today()
    text, plan = render_env(wf_dir, data)
    target = wf_dir / "references" / "environment.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    data["env_digest"] = hashlib.sha256(text.encode("utf-8")).hexdigest()
    write_sources(wf_dir, data)
    if not quiet:
        print(f"已刷新 {target}")
        for line in plan:
            print(f"  {line}")
    return data


def install_command(entry: dict) -> str:
    source = entry.get("source", {}) or {}
    if entry.get("mode") == "bundle" or entry.get("vendor"):
        bundle = entry.get("bundle") or {}
        target = bundle.get("dir") or entry.get("vendor", {}).get("dir") or "vendor/"
        return f"随工作流内置（{target}）"
    if source.get("install"):
        return str(source["install"]).strip()
    if source.get("kind") == "github":
        repo = source.get("repo", "")
        skill = entry.get("name", "")
        if not repo:
            return f"从 magpie 图库安装 {skill}"
        if source.get("subpath"):
            return f"npx --yes skills add {repo} --skill {skill}"
        return f"npx --yes skills add {repo}"
    if source.get("url"):
        return f"打开 {source['url']} 按说明安装"
    if source.get("kind") == "folder":
        return f"来自本机目录 {source.get('dir', '')}（需随工作流提供）"
    if source.get("kind") == "plugin":
        return f"安装插件 {source.get('provider', '')}"
    if source.get("private"):
        return "私有依赖，不随工作流分发"
    return "⚠ 未登记来源，其他人无法安装"


def source_origin(source: dict) -> str:
    """把来源整理成一个可点击或可复制的地址。"""
    source = source or {}
    repo = str(source.get("repo") or "").strip()
    if repo:
        url = str(source.get("url") or f"https://github.com/{repo}").strip()
        subpath = str(source.get("subpath") or "").strip()
        if subpath and "github.com" in url and "/tree/" not in url:
            url = f"{url.rstrip('/')}/tree/HEAD/{subpath}"
        return url
    return str(source.get("url") or "").strip()


def source_gap(entry: dict) -> str:
    """依赖是否缺来源；返回空串表示可以复现。"""
    if entry.get("mode") == "bundle" or entry.get("vendor"):
        return ""
    source = entry.get("source", {}) or {}
    if source.get("private"):
        return ""
    if source.get("repo") or source.get("url") or source.get("install"):
        return ""
    if source.get("kind") == "plugin":
        return ""
    name = entry.get("name", "（未命名）")
    return (
        f"{name} 只登记了本机路径，没有仓库、网址或安装命令。"
        "其他人拿到工作流后不知道去哪安装。"
    )


def source_label(entry: dict) -> str:
    source = entry.get("source", {}) or {}
    if entry.get("mode") == "bundle" or entry.get("vendor"):
        return "内置副本"
    if source.get("repo"):
        label = f"GitHub {source['repo']}"
        if source.get("subpath"):
            label += f" › {source['subpath']}"
        return label
    if source.get("url"):
        return str(source["url"])
    if source.get("install"):
        return "自定义安装命令"
    if source.get("kind") == "plugin":
        return f"插件 {source.get('provider', '')}"
    if source.get("private"):
        return "私有依赖（不分发）"
    return "⚠ 未登记来源"


def dependency_manifest(data: dict) -> dict:
    """只保留会影响安装/版本的字段，用来判断依赖清单有没有变。"""
    sources = []
    for entry in data.get("sources", []) or []:
        if not isinstance(entry, dict):
            continue
        source = entry.get("source", {}) or {}
        sources.append({
            "name": entry.get("name", ""),
            "mode": entry.get("mode", ""),
            "repo": source.get("repo", ""),
            "subpath": source.get("subpath", ""),
            "url": source.get("url", ""),
            "install": source.get("install", ""),
            "version": source.get("version", ""),
            "private": bool(source.get("private")),
            "root": source.get("root", ""),
            "rel": source.get("rel", ""),
        })
    system = []
    for item in data.get("system", []) or []:
        if not isinstance(item, dict):
            continue
        system.append({
            key: item.get(key, "")
            for key in ("name", "version", "url", "install", "check", "latest")
        })
    return {"sources": sources, "system": system}


def dependency_digest(data: dict) -> str:
    payload = json.dumps(dependency_manifest(data), ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def state_dir() -> Path:
    return home() / ".config" / "wf-maker" / "state"


def state_file(wf_dir: Path) -> Path:
    key = hashlib.sha256(str(wf_dir.resolve()).encode("utf-8")).hexdigest()[:12]
    return state_dir() / f"{wf_dir.name}-{key}.json"


def read_state(wf_dir: Path) -> dict:
    path = state_file(wf_dir)
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


def write_state(wf_dir: Path, data: dict, rows: list[dict], blocking: int) -> dict:
    missing = [row["name"] for row in rows if row.get("status") == "missing"]
    payload = {
        "workflow": data.get("workflow") or wf_dir.name,
        "manifest_digest": dependency_digest(data),
        "checked_at": datetime.now().isoformat(timespec="seconds"),
        "status": "ready" if not blocking else "incomplete",
        "missing": missing,
    }
    path = state_file(wf_dir)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except OSError:
        pass
    return payload


SHELL_COMMANDS = {
    "7z",
    "bash",
    "cargo",
    "choco",
    "cmd",
    "curl",
    "dsh",
    "dotnet",
    "git",
    "get-command",
    "go",
    "hana",
    "magpie",
    "node",
    "npm",
    "npx",
    "pip",
    "pipx",
    "powershell",
    "pwsh",
    "py",
    "python",
    "python3",
    "scoop",
    "sh",
    "tar",
    "test-path",
    "unzip",
    "uv",
    "where",
    "where.exe",
    "winget",
}


def looks_like_command(text: str) -> bool:
    """判断 sources.json 里的一条命令是否能直接执行，而不是一句说明。"""
    text = str(text or "").strip()
    if not text:
        return False
    if text.startswith(("确认", "检查", "确保", "看 ", "打开", "人工", "手动", "需要")):
        return False
    first = text.split()[0].strip("\"'")
    if first.startswith("&"):
        first = first[1:].strip("\"'")
    if "=" in first and not first.startswith(("$", "%")):
        parts = text.split()
        first = parts[1].strip("\"'") if len(parts) > 1 else ""
    if not first:
        return False
    if first.lower() in SHELL_COMMANDS:
        return True
    if shutil.which(first):
        return True
    path = Path(first)
    return path.is_file()


def _is_powershell_command(command: str) -> bool:
    lowered = command.lower()
    return (
        "test-path" in lowered
        or "$env:" in lowered
        or "get-" in lowered
        or "set-" in lowered
        or "join-path" in lowered
        or "resolve-path" in lowered
        or lowered.endswith(".ps1")
    )


def run_shell_command(command: str, timeout: int = 15) -> tuple[int | None, str]:
    """执行检查或安装命令；不可执行时返回 (None, "")。"""
    if not looks_like_command(command):
        return None, ""
    args: str | list[str]
    if _is_powershell_command(command):
        shell = shutil.which("pwsh") or shutil.which("powershell") or "powershell"
        args = [shell, "-NoProfile", "-Command", command]
        use_shell = False
    else:
        args = command
        use_shell = True
    try:
        proc = subprocess.run(
            args,
            shell=use_shell,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        return proc.returncode, (proc.stdout + proc.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, str(exc)


VERSION_RE = re.compile(
    r"(?:^|[^0-9A-Za-z])(?:v)?(\d+(?:\.\d+){1,3}(?:[-+][0-9A-Za-z.-]+)?)",
    re.IGNORECASE,
)


def extract_version(text: str) -> str:
    match = VERSION_RE.search(str(text or ""))
    return match.group(1) if match else ""


def version_tuple(value: str) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"\d+", str(value or ""))[:3])


def policy_bump_level(current: str, level: str) -> str:
    """Patch 每次只加 0.0.1；补丁号到 99 时下一次进位到次版本。"""
    if level != "patch":
        return level
    parts = version_tuple(current)
    if len(parts) >= 3 and parts[2] >= 99:
        return "minor"
    return level


def version_matches(expected: str, actual: str) -> bool:
    expected = str(expected or "").strip()
    actual = str(actual or "").strip()
    if not expected or not actual:
        return True
    expected_version = extract_version(expected) or expected.lstrip("vV=").strip()
    actual_version = extract_version(actual) or actual.lstrip("vV=").strip()
    if not expected_version or not actual_version:
        return True
    if any(token in expected for token in ("+", "以上", ">=")):
        return version_tuple(actual_version) >= version_tuple(expected_version)
    if any(token in expected for token in ("<", "以下")):
        return version_tuple(actual_version) <= version_tuple(expected_version)
    return (
        actual_version == expected_version
        or actual_version.startswith(expected_version + ".")
        or expected_version.startswith(actual_version + ".")
    )


def github_headers() -> dict[str, str]:
    headers = {
        "User-Agent": "wf-maker-deps",
        "Accept": "application/vnd.github+json",
    }
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def github_json(url: str, timeout: int = 6):
    if url.startswith("https://api.github.com/repos/") and shutil.which("gh"):
        try:
            result = subprocess.run(["gh", "api", "--hostname", "github.com", url.split(".com/", 1)[1]],
                                    capture_output=True, timeout=timeout, env={**os.environ, "GH_PROMPT_DISABLED": "1"})
            if not result.returncode:
                return json.loads(result.stdout)
        except (OSError, ValueError, subprocess.TimeoutExpired):
            pass
    try:
        request = urllib.request.Request(url, headers=github_headers())
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = response.read().decode("utf-8", "replace")
        return json.loads(payload)
    except (OSError, ValueError, urllib.error.URLError, TimeoutError):
        return None


def github_latest_commit(repo: str, subpath: str = "", timeout: int = 6) -> dict | None:
    if not repo:
        return None
    url = f"https://api.github.com/repos/{repo}/commits?per_page=1"
    if subpath:
        url += "&path=" + urllib.parse.quote(subpath)
    payload = github_json(url, timeout)
    if not isinstance(payload, list) or not payload:
        return None
    item = payload[0] if isinstance(payload[0], dict) else {}
    commit = item.get("commit", {}) if isinstance(item.get("commit"), dict) else {}
    committer = commit.get("committer", {}) if isinstance(commit.get("committer"), dict) else {}
    return {
        "sha": str(item.get("sha") or ""),
        "date": str(committer.get("date") or ""),
        "message": str(commit.get("message") or "").splitlines()[0] if commit.get("message") else "",
    }


def github_repo_from_url(url: str) -> str:
    match = re.search(r"github\.com[/:]([^/\s]+/[^/\s#?]+)", str(url or ""), re.IGNORECASE)
    return match.group(1).removesuffix(".git") if match else ""


def github_latest_release(url: str, timeout: int = 6) -> dict | None:
    repo = github_repo_from_url(url)
    if not repo:
        return None
    payload = github_json(f"https://api.github.com/repos/{repo}/releases/latest", timeout)
    if isinstance(payload, dict) and payload.get("tag_name"):
        return {
            "version": str(payload.get("tag_name") or ""),
            "date": str(payload.get("published_at") or ""),
        }
    commit = github_latest_commit(repo, timeout=timeout)
    if commit:
        return {"version": commit["sha"][:12], "date": commit.get("date", "")}
    return None


def skill_dependency_row(
    wf_dir: Path,
    entry: dict,
    roots: dict[str, Path],
    *,
    offline: bool = False,
    timeout: int = 6,
) -> dict:
    source = entry.get("source", {}) or {}
    name = str(entry.get("name") or "")
    mode = str(entry.get("mode") or "")
    path: Path | None = None
    if mode == "inline" and not entry.get("vendor"):
        path = None
    elif mode == "bundle":
        path = bundle_dir_of(wf_dir, entry)
    elif entry.get("vendor"):
        vendor_dir = str(entry.get("vendor", {}).get("dir") or "")
        path = wf_dir / vendor_dir if vendor_dir else None
    else:
        path = resolve_entry(entry)
    installed = bool(path and path.exists())
    installed_version = skill_version(path) if installed and path.is_dir() else ""
    expected_version = str(source.get("version") or "").strip()
    latest = ""
    latest_state = ""
    if not offline and source.get("repo"):
        info = github_latest_commit(
            str(source.get("repo") or ""),
            str(source.get("subpath") or ""),
            timeout,
        )
        if info and info.get("sha"):
            latest = info["sha"][:12]
            recorded = str(source.get("commit") or "").strip()
            if recorded:
                latest_state = (
                    "up-to-date"
                    if info["sha"].startswith(recorded) or recorded.startswith(info["sha"][: len(recorded)])
                    else "outdated"
                )
            else:
                latest_state = "unpinned"
    status = "ok"
    notes: list[str] = []
    if source.get("repo") and not source.get("commit") and not expected_version:
        notes.append("未锁定提交或版本，无法判断是否最新")
    if mode == "inline" and source.get("kind") == "plugin":
        status = "manual"
        notes.append("由插件提供，脚本无法确认安装状态")
    elif mode == "inline" and not entry.get("vendor"):
        status = "source-missing" if source_gap(entry) else "manual"
        notes.append("只登记步骤，不要求本机安装这个技能")
    elif not installed:
        status = "missing"
    elif expected_version and installed_version and not version_matches(expected_version, installed_version):
        status = "version-mismatch"
    elif source_gap(entry):
        status = "source-missing"
    elif latest_state == "outdated":
        status = "outdated"
    install = install_command(entry)
    return {
        "kind": "skill",
        "name": name,
        "mode": mode,
        "purpose": str(entry.get("uses") or ""),
        "dependency": str(entry.get("dependency") or "optional"),
        "route_role": str(entry.get("route_role") or ""),
        "required": bool(entry.get("required", entry.get("dependency") in {"core", "conditional"})),
        "path": str(path) if path else "",
        "installed": installed,
        "installed_version": installed_version,
        "expected_version": expected_version,
        "latest": latest,
        "latest_state": latest_state,
        "source": source_origin(source),
        "source_label": source_label(entry),
        "source_complete": not bool(source_gap(entry)),
        "install": install,
        "install_auto": looks_like_command(install),
        "status": status,
        "notes": notes,
    }


def system_dependency_row(
    item: dict,
    *,
    offline: bool = False,
    run_checks: bool = True,
    timeout: int = 15,
) -> dict:
    name = str(item.get("name") or "").strip()
    check = str(item.get("check") or "").strip()
    install = str(item.get("install") or "").strip()
    expected_version = str(item.get("version") or "").strip()
    output = ""
    present: bool | None = None
    if run_checks and check:
        code, output = run_shell_command(check, timeout)
        if code is not None:
            present = code == 0
    actual_version = extract_version(output) if output else ""
    version_ok = version_matches(expected_version, actual_version) if expected_version and actual_version else True
    latest = ""
    latest_cmd = str(item.get("latest") or "").strip()
    if not offline:
        if latest_cmd and looks_like_command(latest_cmd):
            code, latest_output = run_shell_command(latest_cmd, timeout)
            if code == 0:
                latest = extract_version(latest_output) or latest_output.splitlines()[0][:60]
        elif item.get("url"):
            release = github_latest_release(str(item["url"]), timeout)
            if release:
                latest = str(release.get("version") or "")
    source = str(item.get("url") or item.get("repo") or "").strip()
    status = "ok"
    notes: list[str] = []
    if not expected_version:
        notes.append("未登记版本，无法判断是否过旧")
    if present is False:
        status = "missing"
    elif expected_version and actual_version and not version_ok:
        status = "version-mismatch"
    elif latest and actual_version and not version_matches(latest, actual_version):
        status = "outdated"
    elif present is None:
        status = "manual"
        notes.append("没有可执行的检查命令，需要人工确认")
    if not install and not source:
        status = "source-missing" if status == "ok" else status
        notes.append("缺安装方式或来源网址")
    return {
        "kind": "system",
        "name": name,
        "mode": "system",
        "purpose": str(item.get("purpose") or ""),
        "dependency": str(item.get("dependency") or "host"),
        "route_role": str(item.get("route_role") or ""),
        "required": bool(item.get("required", item.get("dependency") in {"core", "conditional"})),
        "path": "",
        "installed": present,
        "installed_version": actual_version,
        "expected_version": expected_version,
        "latest": latest,
        "latest_state": "outdated" if status == "outdated" else "",
        "source": source,
        "source_label": source or "⚠ 未登记来源",
        "source_complete": bool(install or source),
        "install": install or "⚠ 未登记安装方式",
        "install_auto": looks_like_command(install),
        "status": status,
        "notes": notes,
    }


def dependency_rows(
    wf_dir: Path,
    data: dict,
    *,
    offline: bool = False,
    run_checks: bool = True,
    timeout: int = 15,
) -> list[dict]:
    roots = discover_roots()
    rows: list[dict] = []
    for entry in data.get("sources", []):
        if not isinstance(entry, dict):
            continue
        rows.append(skill_dependency_row(wf_dir, entry, roots, offline=offline, timeout=min(timeout, 10)))
    for item in data.get("system") or []:
        if not isinstance(item, dict):
            continue
        rows.append(system_dependency_row(item, offline=offline, run_checks=run_checks, timeout=timeout))
    return [row for row in rows if row.get("name")]


STATUS_LABELS = {
    "ok": "正常",
    "missing": "缺失",
    "outdated": "可更新",
    "version-mismatch": "版本不符",
    "source-missing": "来源缺失",
    "manual": "人工确认",
}


def portable_checker_source() -> str:
    """生成可随工作流分发的独立依赖检查器。"""
    return '''#!/usr/bin/env python3
"""依赖自检（由 wf-maker 生成，勿手改）。

检查 sources.json 里登记的技能路径、系统依赖和来源完整性。
不做联网查最新版；需要最新版时用 wf-maker 的 `wf.py deps`。

通过：退出码 0；缺依赖或版本不符：1；跑不动：2。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCES = ROOT / "sources.json"
STATE_DIR = Path.home() / ".config" / "wf-maker" / "state"
ROOTS = {
    "shared": Path.home() / ".agents" / "skills",
    "codex": Path.home() / ".codex" / "skills",
    "claude": Path.home() / ".claude" / "skills",
    "library": Path.home() / ".config" / "magpie" / "library" / "skills",
}
KNOWN = {
    "7z", "bash", "cargo", "choco", "cmd", "curl", "dsh", "dotnet", "git",
    "get-command", "go", "hana", "magpie", "node", "npm", "npx", "pip", "pipx",
    "powershell", "pwsh", "py", "python", "python3", "scoop", "sh", "tar",
    "test-path", "unzip", "uv",
    "where", "where.exe", "winget",
}
VERSION = re.compile(
    r"(?:^|[^0-9A-Za-z])(?:v)?(\\d+(?:\\.\\d+){1,3}(?:[-+][0-9A-Za-z.-]+)?)",
    re.IGNORECASE,
)


def load():
    path = SOURCES
    if not path.is_file():
        raise SystemExit(f"找不到 {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def manifest_digest(data):
    sources = []
    for entry in data.get("sources", []) or []:
        if not isinstance(entry, dict):
            continue
        source = entry.get("source", {}) or {}
        sources.append({
            "name": entry.get("name", ""),
            "mode": entry.get("mode", ""),
            "repo": source.get("repo", ""),
            "subpath": source.get("subpath", ""),
            "url": source.get("url", ""),
            "install": source.get("install", ""),
            "version": source.get("version", ""),
            "private": bool(source.get("private")),
            "root": source.get("root", ""),
            "rel": source.get("rel", ""),
        })
    system = []
    for item in data.get("system", []) or []:
        if not isinstance(item, dict):
            continue
        system.append({
            key: item.get(key, "")
            for key in ("name", "version", "url", "install", "check", "latest")
        })
    payload = json.dumps({"sources": sources, "system": system}, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def state_path():
    key = hashlib.sha256(str(ROOT.resolve()).encode("utf-8")).hexdigest()[:12]
    return STATE_DIR / f"{ROOT.name}-{key}.json"


def read_state():
    path = state_path()
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


def write_state(data, current, blocking):
    payload = {
        "workflow": data.get("workflow") or ROOT.name,
        "manifest_digest": manifest_digest(data),
        "checked_at": datetime.now().isoformat(timespec="seconds"),
        "status": "ready" if not blocking else "incomplete",
        "missing": [row["name"] for row in current if row["status"] == "missing"],
    }
    try:
        path = state_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")
    except OSError:
        pass
    return payload


def skill_version(path):
    doc = path / "SKILL.md"
    if not doc.is_file():
        return ""
    text = doc.read_text(encoding="utf-8", errors="replace")[:8000]
    match = re.search(r"(?m)^\\s+version:\\s*[\\"']?([^\\"'\\n]+)", text)
    return match.group(1).strip() if match else ""


def resolve(entry):
    source = entry.get("source", {}) or {}
    if entry.get("mode") == "inline" and not entry.get("vendor"):
        return None
    if entry.get("mode") == "bundle":
        rel = str((entry.get("bundle") or {}).get("dir") or "")
        return ROOT / rel if rel else None
    if entry.get("vendor"):
        rel = str((entry.get("vendor") or {}).get("dir") or "")
        return ROOT / rel if rel else None
    root = ROOTS.get(str(source.get("root") or ""))
    rel = str(source.get("rel") or entry.get("name") or "")
    return root / rel if root and rel else None


def install_command(entry):
    source = entry.get("source", {}) or {}
    if source.get("install"):
        return str(source["install"])
    if source.get("kind") == "github" and source.get("repo"):
        if source.get("subpath"):
            return f"npx --yes skills add {source['repo']} --skill {entry.get('name', '')}"
        return f"npx --yes skills add {source['repo']}"
    if source.get("url"):
        return f"打开 {source['url']} 按说明安装"
    if source.get("kind") == "plugin":
        return f"安装插件 {source.get('provider', '')}"
    if source.get("private"):
        return "私有依赖，不随工作流分发"
    return "⚠ 未登记来源，其他人无法安装"


def source_gap(entry):
    if entry.get("mode") == "bundle" or entry.get("vendor"):
        return ""
    source = entry.get("source", {}) or {}
    if source.get("private"):
        return ""
    if source.get("repo") or source.get("url") or source.get("install"):
        return ""
    if source.get("kind") == "plugin":
        return ""
    return f"{entry.get('name', '')} 只登记了本机路径，没有仓库、网址或安装命令。"


def looks_like_command(text):
    text = str(text or "").strip()
    if not text or text.startswith(("确认", "检查", "确保", "看 ", "打开", "人工", "手动", "需要")):
        return False
    first = text.split()[0].strip("\\"'")
    if first.startswith("&"):
        first = first[1:].strip("\\"'")
    if first.lower() in KNOWN:
        return True
    if shutil.which(first):
        return True
    return Path(first).is_file()


def run_command(command, timeout=15):
    if not looks_like_command(command):
        return None, ""
    lowered = command.lower()
    try:
        if "test-path" in lowered or "$env:" in lowered or lowered.endswith(".ps1"):
            shell = shutil.which("pwsh") or shutil.which("powershell") or "powershell"
            proc = subprocess.run(
                [shell, "-NoProfile", "-Command", command],
                capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=timeout,
            )
        else:
            proc = subprocess.run(
                command, shell=True, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=timeout,
            )
        return proc.returncode, (proc.stdout + proc.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, str(exc)


def version_of(text):
    match = VERSION.search(str(text or ""))
    return match.group(1) if match else ""


def rows(data, no_run=False):
    result = []
    for entry in data.get("sources", []):
        if not isinstance(entry, dict):
            continue
        path = resolve(entry)
        installed = bool(path and path.exists())
        gap = source_gap(entry)
        status = "ok"
        if entry.get("mode") == "inline" and not entry.get("vendor"):
            status = "source-missing" if gap else "manual"
        elif entry.get("mode") == "inline" and (entry.get("source") or {}).get("kind") == "plugin":
            status = "manual"
        elif not installed:
            status = "missing"
        elif gap:
            status = "source-missing"
        result.append({
            "kind": "skill",
            "name": entry.get("name", ""),
            "status": status,
            "installed": installed,
            "version": skill_version(path) if installed and path.is_dir() else "",
            "source": source_label(entry),
            "install": install_command(entry),
            "auto": looks_like_command(install_command(entry)),
        })
    for item in data.get("system") or []:
        if not isinstance(item, dict) or not item.get("name"):
            continue
        check = str(item.get("check") or "")
        code, output = (None, "") if no_run else run_command(check)
        present = None if code is None else code == 0
        status = "missing" if present is False else ("manual" if present is None else "ok")
        if not item.get("install") and not item.get("url") and not item.get("repo"):
            if status == "ok":
                status = "source-missing"
        result.append({
            "kind": "system",
            "name": item.get("name", ""),
            "status": status,
            "installed": present,
            "version": version_of(output) or str(item.get("version") or ""),
            "source": str(item.get("url") or item.get("repo") or ""),
            "install": str(item.get("install") or "⚠ 未登记安装方式"),
            "auto": looks_like_command(str(item.get("install") or "")),
        })
    return result


def ask(command):
    if not sys.stdin.isatty():
        print(f"跳过（非交互，加 --yes 才会执行）：{command}")
        return False
    try:
        answer = input(f"执行？{command} [y/N] ").strip().lower()
    except EOFError:
        return False
    return answer in {"y", "yes"}


def main():
    parser = argparse.ArgumentParser(description="工作流依赖自检")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--fix", action="store_true")
    parser.add_argument("--yes", action="store_true")
    parser.add_argument("--bootstrap", action="store_true", help="首次使用：全量探测并记下状态")
    parser.add_argument("--force", action="store_true", help="忽略已初始化状态，强制全量检查")
    parser.add_argument("--need", action="append", metavar="NAME", help="按需检查/补装，可重复")
    parser.add_argument("--portable", action="store_true", help="来源缺失也算失败")
    parser.add_argument("--no-run", action="store_true", help="只查路径，不执行 check 命令")
    parser.add_argument("--verbose", action="store_true", help="齐全时也展开明细")
    parser.add_argument("--quiet", action="store_true", help="齐全时不输出")
    args = parser.parse_args()
    try:
        data = load()
        smart = not args.need and not args.force and not args.portable and not args.verbose
        if smart:
            saved = read_state()
            if (
                saved
                and saved.get("manifest_digest") == manifest_digest(data)
                and saved.get("status") == "ready"
            ):
                if args.json:
                    print(json.dumps({
                        "workflow": data.get("workflow"),
                        "bootstrap": "skipped",
                        "state": saved,
                    }, ensure_ascii=False, indent=2))
                elif args.verbose and not args.quiet:
                    print(f"环境已就绪（{saved.get('checked_at', '上次')} 检查过）；这次不重复全量扫描。")
                return 0
        current = rows(data, no_run=args.no_run)
        if args.need:
            wanted = {name.lower() for name in args.need}
            selected = [row for row in current if row["name"].lower() in wanted]
            found = {row["name"].lower() for row in selected}
            if len(found) != len(wanted):
                missing = sorted(wanted - found)
                print(f"没有找到依赖：{', '.join(missing)}", file=sys.stderr)
                print("可用依赖：" + "、".join(row["name"] for row in current), file=sys.stderr)
                return 2
            for row in selected:
                if row["status"] in {"missing", "version-mismatch"} and row["auto"]:
                    if args.yes or ask(row["install"]):
                        print(f"安装 {row['name']}：{row['install']}")
                        run_command(row["install"], timeout=300)
            current = rows(data, no_run=args.no_run)
            selected = [row for row in current if row["name"].lower() in wanted]
            problems = [row for row in selected if row["status"] in {"missing", "version-mismatch"}]
            if not problems:
                full = rows(data, no_run=args.no_run)
                full_counts = {}
                for row in full:
                    full_counts[row["status"]] = full_counts.get(row["status"], 0) + 1
                operational = full_counts.get("missing", 0) + full_counts.get("version-mismatch", 0)
                write_state(data, full, operational)
            if args.json:
                print(json.dumps({
                    "workflow": data.get("workflow"),
                    "need": args.need,
                    "dependencies": selected,
                }, ensure_ascii=False, indent=2))
                return 1 if problems else 0
            for row in selected:
                state = {
                    "ok": "正常", "missing": "缺失", "manual": "人工确认",
                    "source-missing": "来源缺失", "version-mismatch": "版本不符",
                }.get(row["status"], row["status"])
                print(f"{row['name']}：{state}；安装方式：{row['install']}")
            return 1 if problems else 0
        if args.bootstrap and not args.fix:
            args.fix = True
        if not args.fix and not args.json and not args.portable and sys.stdin.isatty():
            missing = [row for row in current if row["status"] == "missing" and row["auto"]]
            if missing:
                print(f"发现 {len(missing)} 个缺失依赖：")
                for row in missing:
                    print(f"  - {row['name']}：{row['install']}")
                try:
                    answer = input("现在安装？[y/N] ").strip().lower()
                except EOFError:
                    answer = ""
                if answer in {"y", "yes"}:
                    args.fix = True
        if args.fix:
            for row in current:
                if row["status"] != "missing" or not row["auto"]:
                    continue
                if not args.yes and not ask(row["install"]):
                    continue
                print(f"安装 {row['name']}：{row['install']}")
                run_command(row["install"], timeout=300)
            current = rows(data, no_run=args.no_run)
        counts = {}
        for row in current:
            counts[row["status"]] = counts.get(row["status"], 0) + 1
        operational = counts.get("missing", 0) + counts.get("version-mismatch", 0)
        blocking = operational
        if args.portable:
            blocking += counts.get("source-missing", 0)
        if not args.portable:
            write_state(data, current, operational)
        if args.json:
            print(json.dumps({"dependencies": current, "counts": counts, "blocking": blocking}, ensure_ascii=False, indent=2))
            return 1 if blocking else 0
        show_sources = args.portable or args.verbose
        if not args.verbose and not blocking:
            if not args.quiet:
                print(f"依赖齐全（{len(current)} 项）。")
            return 0
        for row in current:
            state = {
                "ok": "正常", "missing": "缺失", "manual": "人工确认",
                "source-missing": "来源缺失", "version-mismatch": "版本不符",
            }.get(row["status"], row["status"])
            print(f"- {row['name']}: {state} | 来源 {row['source'] or '—'} | 安装 {row['install']}")
        if counts.get("missing"):
            print(f"下一步：先补装再开工，运行 `py -3 {Path(__file__).name} --fix`；默认逐项确认。")
        if counts.get("source-missing") and not show_sources:
            print(f"另有 {counts['source-missing']} 项来源未登记；分享前用 `--portable` 检查。")
        print(f"结论：{'未通过' if blocking else '通过'}（退出码 {1 if blocking else 0}：共 {len(current)} 项，阻断 {blocking}）")
        return 1 if blocking else 0
    except Exception as exc:
        print(f"结论：跑不动（退出码 2：{exc}）", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
'''


def emit_portable_checker(wf_dir: Path, data: dict) -> Path:
    """把独立检查器写进工作流，并登记为 check_deps 脚本。"""
    target = wf_dir / "scripts" / "check_deps.py"
    if target.exists():
        existing = target.read_text(encoding="utf-8", errors="replace")
        if "由 wf-maker 生成" not in existing:
            raise SystemExit(
                f"{target} 已存在且不是 wf-maker 生成；先备份或改名，再跑 --emit。"
            )
    target.parent.mkdir(parents=True, exist_ok=True)
    source = Path(__file__).with_name('wf_ready.py').read_text(encoding='utf8') if data.get('recipe') == 1 else portable_checker_source()
    target.write_text(source, encoding="utf-8")
    try:
        os.chmod(target, 0o755)
    except OSError:
        pass
    payload = {
        "name": "check_deps",
        "purpose": "开工前检查技能路径、系统依赖和来源完整性；可随工作流分发",
        "kind": "detector",
        "lang": "python",
        "entry": "scripts/check_deps.py",
        "test": "",
        "target": "",
        "last_verified": "" if data.get("recipe")==1 else today(),
    }
    scripts = data.setdefault("scripts", [])
    existing = next((item for item in scripts if item.get("entry") == payload["entry"]), None)
    if existing is None:
        scripts.append(payload)
    else:
        existing.update(payload)
    write_sources(wf_dir, data)
    return target


def confirm_install(command: str, yes: bool) -> bool:
    if yes:
        return True
    if not sys.stdin.isatty():
        print(f"  跳过（非交互，加 --yes 才会执行）：{command}")
        return False
    try:
        answer = input(f"  执行？{command} [y/N] ").strip().lower()
    except EOFError:
        return False
    return answer in {"y", "yes"}


def print_dependency_table(rows: list[dict]) -> None:
    width = max((len(row["name"]) for row in rows), default=8)
    width = min(max(width, 8), 24)
    print(f"{'依赖':<{width}}  {'类型':<6} {'状态':<8} {'已装':<12} {'最新':<12} {'来源':<36} 安装")
    for row in rows:
        installed = row.get("installed_version") or ("已装" if row.get("installed") else "—")
        latest = row.get("latest") or ("未锁定" if row.get("latest_state") == "unpinned" else "—")
        source = str(row.get("source_label") or "—")
        install = str(row.get("install") or "—")
        kind = "技能" if row.get("kind") == "skill" else "系统"
        status = STATUS_LABELS.get(str(row.get("status")), str(row.get("status")))
        print(
            f"{row['name']:<{width}}  {kind:<6} {status:<8} "
            f"{installed[:12]:<12} {latest[:12]:<12} {source[:36]:<36} {install[:60]}"
        )
        for note in row.get("notes") or []:
            print(f"{'':<{width}}  · {note}")


def install_missing_dependencies(rows: list[dict], yes: bool, upgrade: bool = False) -> list[str]:
    fixed: list[str] = []
    for row in rows:
        target = row.get("status") == "missing" or (
            upgrade and row.get("status") in {"outdated", "version-mismatch"}
        )
        if not target or not row.get("install_auto"):
            continue
        command = str(row.get("install") or "")
        if not confirm_install(command, yes):
            continue
        print(f"安装 {row['name']}：{command}")
        code, output = run_shell_command(command, timeout=300)
        print(f"  退出码：{code if code is not None else '未知'}")
        if output:
            print("  " + output.replace("\n", "\n  ")[:1200])
        if code == 0:
            fixed.append(row["name"])
    return fixed


def oil_versions(timeout):
    try:
        with urllib.request.urlopen("https://ui.oiloil.org/api/store/versions", timeout=timeout) as response:
            payload = json.load(response)
        skills = payload.get("skills") if isinstance(payload, dict) else None
        return skills if isinstance(skills, dict) else {}
    except (OSError, ValueError):
        return {}


def update_due(obs, key, installed, days=7):
    if not key:
        return bool(obs.get("origin") or installed and installed != obs.get("installed"))
    if obs.get("origin") != list(key):
        return True
    if obs.get("failed_at"):
        return obs["failed_at"] != today()
    if not obs.get("upstream") or (installed and installed != obs.get("installed")):
        return True
    try:
        age = (date.fromisoformat(today()) - date.fromisoformat(obs["checked_at"])).days
    except (KeyError, TypeError, ValueError):
        return True
    return not 0 <= age < days


def refresh_versions(wf_dir, data, args, *, auto=False):
    """只记录观察结果。仓库提交、安装基线、最低版本和命令不随查询改写。"""
    from concurrent.futures import ThreadPoolExecutor
    from copy import deepcopy
    if data.get('recipe') == 1:
        import wf_ready
        return wf_ready.refresh(wf_dir,data,args,auto)
    original = deepcopy(data)
    timeout = max(1, min(args.timeout, 20))
    entries = [(e, False) for e in data.get("sources", [])] + [(e, True) for e in data.get("system") or []]
    def origin(e, system):
        src = e if system else e.get("source", {})
        if src.get("private") or e.get("private"):
            return None
        url = str(src.get("url") or "").rstrip("/")
        repo = src.get("repo") or github_repo_from_url(url)
        if repo and re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
            return ("release" if system else "commit", repo, src.get("subpath") or "")
        if not system and url == "https://ui.oiloil.org":
            return ("oil", "", "")
        return None

    def query(key):
        kind, repo, subpath = key
        if kind == "oil":
            return oil_versions(timeout)
        if kind == "release":
            payload = github_json(f"https://api.github.com/repos/{repo}/releases/latest", timeout)
            return payload.get("tag_name") if isinstance(payload, dict) else None
        result = github_latest_commit(repo, subpath, timeout)
        if not result and not subpath:
            result = github_json(f"https://api.github.com/repos/{repo}/commits/HEAD", timeout)
        return result.get("sha") if isinstance(result, dict) else None

    keys = [origin(e, system) for e, system in entries]
    local = ["" if system else skill_dependency_row(wf_dir, e, {}, offline=True)["installed_version"]
             for e, system in entries]
    due = [not auto or update_due(e.get("observed", {}), k, v)
           for (e, _), k, v in zip(entries, keys, local)]
    unique = list(dict.fromkeys(k for k, needed in zip(keys, due) if k and needed))
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = dict(zip(unique, pool.map(query, unique)))
    rows = []
    for (entry, system), key, installed, needed in zip(entries, keys, local, due):
        if not needed:
            continue
        name = entry["name"]
        src = entry if system else entry["source"]
        if system:
            # 不运行清单中任意的 check/latest 脚本。
            cmd = str(entry.get("check") or "").strip()
            installed = ""
            if not args.no_run and re.fullmatch(r"(?:python3?|node|git|go|java|rustc|cargo|ffmpeg) (?:--version|-version|version)", cmd):
                try:
                    proc = subprocess.run(cmd.split(), capture_output=True, text=True, errors="replace", timeout=timeout)
                    if proc.returncode == 0:
                        installed = extract_version(proc.stdout + proc.stderr)
                except (OSError, subprocess.TimeoutExpired):
                    pass
        value = results.get(key)
        if key and key[0] == "oil":
            record = value.get(name)
            value = record.get("latest") if isinstance(record, dict) else None
        pattern = r"[0-9a-f]{40}" if key and key[0] == "commit" else r"[A-Za-z0-9_.+-]{1,80}"
        latest = value if isinstance(value, str) and re.fullmatch(pattern, value) else ""
        prior = entry.get("observed", {})
        identity = list(key) if key else []
        observation = dict(prior) if prior.get("origin") == identity else {}
        if installed:
            observation.update(installed=installed, installed_at=today())
        if latest:
            observation.update(upstream=latest, checked_at=today())
            observation.pop("failed_at", None)
        elif key:
            observation["failed_at"] = today()
        if observation:
            entry["observed"] = dict(observation, origin=identity)
        else:
            entry.pop("observed", None)
        rows.append(dict(name=name, registered=src.get("version") or src.get("commit") or "", installed=installed,
                         upstream=latest, status="ok" if latest else "failed" if key else "unavailable"))
    changed = data != original
    if args.write:
        if load_sources(wf_dir) != original:
            raise SystemExit("查询期间登记已变更，未覆盖。请重新运行。")
        if changed or environment_sync_notes(wf_dir, data)[1]:
            refresh_env(wf_dir, quiet=True, data=data)
    if auto:
        failures = [r["name"] for r in rows if r["status"] == "failed"]
        if failures:
            print("上游查询失败，保留历史记录：" + ", ".join(failures), file=sys.stderr)
        return 0
    if args.json:
        print(json.dumps(dict(write=args.write, changed=changed, rows=rows), ensure_ascii=False, indent=2))
    else:
        print("已同步登记与环境清单" if args.write else "只预览，追加 --write 写入")
        for row in rows:
            latest = row["upstream"] or ("查询失败" if row["status"] == "failed" else "无可查来源")
            print(f"{row['name']}  登记 {row['registered'][:12] or '—'}  本机 {row['installed'] or '—'}  上游 {latest[:12]}")
    return int(any(r["status"] == "failed" for r in rows))


def version_cell(entry, registered, installed=""):
    obs = entry.get("observed", {})
    parts = [str(registered or "—")]
    if installed and installed != registered:
        parts.append(f"本机 {installed}")
    elif not installed and obs.get("installed"):
        parts.append(f"上次本机 {obs['installed']} ({obs['installed_at']})")
    if obs.get("upstream"):
        value = obs["upstream"]
        parts.append(f"上游 {value[:12] if len(value) == 40 else value} ({obs['checked_at']})")
    if obs.get("failed_at"):
        parts.append(f"查询失败 ({obs['failed_at']})")
    return " / ".join(parts)


def cmd_deps(args) -> int:
    wf_dir = need_wf(args.workflow)
    data = load_sources(wf_dir)
    if data.get('recipe') == 1 and (getattr(args,'status',False) or getattr(args,'record',None)) and (args.emit or getattr(args,'refresh',False)):
        raise SystemExit('状态与证据操作不能同时生成脚本或刷新来源')
    if getattr(args, "refresh", False):
        if args.offline or args.fix or args.upgrade or args.bootstrap or args.emit or args.need:
            raise SystemExit("--refresh 请单独使用，可配合 --write、--timeout、--no-run、--json。")
        return refresh_versions(wf_dir, data, args)
    if getattr(args, "write", False):
        raise SystemExit("deps --write 需配合 --refresh。")
    if args.emit:
        target = emit_portable_checker(wf_dir, data)
        refresh_env(wf_dir, quiet=True)
        data = load_sources(wf_dir)
        if not args.json:
            print(f"已生成独立检查器：{target}")
    if data.get('recipe') == 1 or getattr(args,'status',False) or getattr(args,'record',None) or getattr(args,'full',False):
        import wf_ready
        try:
            return wf_ready.run(wf_dir, data, args)
        except (ValueError, KeyError, OSError, subprocess.SubprocessError) as exc:
            print(str(exc), file=sys.stderr)
            return 2
    if args.bootstrap and not args.force:
        state = read_state(wf_dir)
        if (
            state
            and state.get("manifest_digest") == dependency_digest(data)
            and state.get("status") == "ready"
        ):
            if args.json:
                print(json.dumps({
                    "workflow": data.get("workflow"),
                    "bootstrap": "skipped",
                    "state": state,
                }, ensure_ascii=False, indent=2))
            elif not args.quiet:
                checked = state.get("checked_at") or "上次"
                print(f"环境已就绪（{checked} 检查过）；这次不重复全量扫描。")
            return 0
    offline = True if args.need else args.offline
    rows = dependency_rows(
        wf_dir,
        data,
        offline=offline,
        run_checks=not args.no_run,
        timeout=args.timeout,
    )
    if args.need:
        wanted = {name.lower() for name in args.need}
        selected = [row for row in rows if row["name"].lower() in wanted]
        found = {row["name"].lower() for row in selected}
        if len(found) != len(wanted):
            missing = sorted(wanted - found)
            print(f"没有找到依赖：{', '.join(missing)}", file=sys.stderr)
            print("可用依赖：" + "、".join(row["name"] for row in rows), file=sys.stderr)
            return 2
        fixed = install_missing_dependencies(selected, args.yes, upgrade=True)
        if fixed:
            rows = dependency_rows(
                wf_dir,
                data,
                offline=offline,
                run_checks=not args.no_run,
                timeout=args.timeout,
            )
            selected = [row for row in rows if row["name"].lower() in wanted]
        problems = [row for row in selected if row["status"] in {"missing", "version-mismatch"}]
        if not problems:
            full_rows = dependency_rows(
                wf_dir,
                data,
                offline=True,
                run_checks=not args.no_run,
                timeout=args.timeout,
            )
            full_counts: dict[str, int] = {}
            for row in full_rows:
                full_counts[row["status"]] = full_counts.get(row["status"], 0) + 1
            operational = full_counts.get("missing", 0) + full_counts.get("version-mismatch", 0)
            write_state(wf_dir, data, full_rows, operational)
        if args.json:
            print(json.dumps({
                "workflow": data.get("workflow"),
                "need": args.need,
                "dependencies": selected,
                "fixed": fixed,
            }, ensure_ascii=False, indent=2))
            return 1 if problems else 0
        for row in selected:
            state = STATUS_LABELS.get(row["status"], row["status"])
            print(f"{row['name']}：{state}；安装方式：{row['install']}")
        return 1 if problems else 0
    if args.bootstrap and not args.fix:
        args.fix = True
    if not args.fix and not args.json and not args.portable and sys.stdin.isatty():
        missing = [row for row in rows if row["status"] == "missing" and row.get("install_auto")]
        if missing:
            print(f"发现 {len(missing)} 个缺失依赖：")
            for row in missing:
                print(f"  - {row['name']}：{row['install']}")
            try:
                answer = input("现在安装？[y/N] ").strip().lower()
            except EOFError:
                answer = ""
            if answer in {"y", "yes"}:
                args.fix = True
    fixed: list[str] = []
    if args.fix:
        fixed = install_missing_dependencies(rows, args.yes, args.upgrade)
        if fixed:
            rows = dependency_rows(
                wf_dir,
                data,
                offline=args.offline,
                run_checks=not args.no_run,
                timeout=args.timeout,
            )
    counts: dict[str, int] = {}
    for row in rows:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    operational = counts.get("missing", 0) + counts.get("version-mismatch", 0)
    blocking = operational
    if args.portable:
        blocking += counts.get("source-missing", 0)
    if args.bootstrap:
        write_state(wf_dir, data, rows, operational)
    if args.json:
        print(json.dumps({
            "workflow": data.get("workflow"),
            "dependencies": rows,
            "counts": counts,
            "blocking": blocking,
            "fixed": fixed,
        }, ensure_ascii=False, indent=2))
        return 1 if blocking else 0
    show_sources = bool(args.verbose or args.portable)
    needs_table = bool(args.verbose or blocking or counts.get("outdated") or counts.get("version-mismatch"))
    if not needs_table:
        if not args.quiet:
            manual = counts.get("manual", 0)
            suffix = f"，人工确认 {manual}" if manual else ""
            print(f"依赖齐全（{len(rows)} 项{suffix}）。")
        return 0
    print(f"{data.get('workflow', wf_dir.name)} 依赖体检")
    print_dependency_table(rows)
    gaps = [row for row in rows if not row.get("source_complete")]
    if gaps and show_sources:
        print("")
        print("来源缺失：下面这些依赖没有仓库、网址或安装命令，其他人拿到无法复现。")
        for row in gaps:
            print(f"  - {row['name']}：用 `wf.py source <工作流> {row['name']} --repo owner/repo` 补来源，或标 `--private`。")
    if not args.offline:
        print("")
        print("提示：GitHub 最新提交/版本通过公开 API 查询；限流或断网时显示为「—」。加 `--offline` 可跳过联网。")
    summary = "，".join(
        f"{STATUS_LABELS.get(status, status)} {count}"
        for status, count in sorted(counts.items())
        if show_sources or status != "source-missing"
    )
    print(f"结论：{'未通过' if blocking else '通过'}（退出码 {1 if blocking else 0}：{summary or '无依赖'}）")
    if counts.get("missing") or counts.get("version-mismatch"):
        print(f"下一步：先补装再开工，运行 `wf.py deps {data.get('workflow', wf_dir.name)} --fix`。")
        print("  默认逐项确认；确认无误要批量执行时再加 `--yes`。")
    if counts.get("source-missing") and not show_sources:
        print(f"另有 {counts['source-missing']} 项来源未登记；分享前用 `--portable` 检查。")
    elif counts.get("source-missing") and not args.portable:
        print("分享前请加 `--portable` 再查一次；来源缺失在默认模式下只提示，不算阻断。")
    return 1 if blocking else 0


def bundle_guard_error(record: dict, snapshot: bool) -> str:
    """内置前拦一道：有 GitHub 上游就该引用，而不是复制成快照。"""
    if snapshot:
        return ""
    source = record.get("source", {}) or {}
    if source.get("kind") != "github":
        return ""
    repo = str(source.get("repo", "") or "").strip()
    if not repo:
        return ""
    name = record.get("name", "")
    return (
        f"{name} 有上游仓库 {repo}，不能内置。"
        "改用 `wf.py link` 登记引用；确需断网快照时加 --snapshot。"
    )


def entry_bundle_problem(entry: dict) -> str:
    """检查历史登记：有 GitHub 上游却把内容复制进工作流。"""
    source = entry.get("source", {}) or {}
    if source.get("kind") != "github":
        return ""
    repo = str(source.get("repo", "") or "").strip()
    if not repo:
        return ""
    bundled = entry.get("mode") == "bundle" or bool(entry.get("vendor"))
    if not bundled or entry.get("snapshot"):
        return ""
    return (
        f"{entry.get('name', '')}：有 GitHub 上游 {repo}，却内置了副本。"
        "改成引用；确认要快照就登记 snapshot: true。"
    )


def render_env(wf_dir: Path, data: dict) -> tuple[str, list[str]]:
    if data.get('recipe') == 1:
        import wf_ready
        return wf_ready.render(data)
    rows: list[str] = []
    plan: list[str] = []
    roots = discover_roots()
    lines: list[str] = [
        f"# {data.get('workflow', wf_dir.name)} 环境清单",
        "",
        "> 由 wf-maker 生成，请勿手改；要改就改 `sources.json` 后重跑 `wf.py env`。",
        "",
        f"更新时间：{data.get('updated', today())}",
        "",
        "## 开工前自检",
        "",
        "第一次用，先跑一次全量探测；以后不用每次扫，真正用到时再按需补：",
        "",
        "- 首次使用：`py -3 scripts/check_deps.py --bootstrap`；缺的会提醒，确认后安装（要直接自动装加 `--yes`）。",
        "- 后续使用：不主动全量检查；某个步骤真正用到某依赖却发现没有时，跑 `py -3 scripts/check_deps.py --need 依赖名`。",
        "- 只有 wf-maker 时，把上面的 `check_deps.py` 换成 `wf.py deps <工作流>`。",
        "- 分享给其他人前跑一次 `deps --portable`，确保没有「来源缺失」。",
        "- 依赖级别：`core` 缺失阻塞完整工作流，`conditional` 只在命中路径时阻塞，`optional` 允许降级，`host` 由宿主配置，`private` 不进入公共包。",
        "- 状态要分开确认：已安装、已配置、已验证。文件存在或来源已登记，都不等于真实能力已经就绪。",
        "",
        "## 技能依赖",
        "",
        "| 技能 | 级别 | 版本 | 关系 | 来源 | 安装方式 | 用途 |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    if not data["sources"]:
        lines.append("| （尚未登记） | | | | | | |")
    for entry in data["sources"]:
        source = entry.get("source", {})
        root = roots.get(source.get("root") or "")
        version = skill_version(root / source["rel"]) if root and source.get("rel") else ""
        version = version_cell(entry, source.get("version") or str(source.get("commit") or "")[:12], version)
        label = source_label(entry)
        lines.append(
            "| {name} | {dependency} | {version} | {relation} | {source} | {install} | {uses} |".format(
                name=entry.get("name", ""),
                dependency=entry.get("dependency", "optional"),
                version=version or "—",
                relation=RELATION_LABELS.get(entry.get("mode", ""), entry.get("mode", "")),
                source=label,
                install=install_command(entry),
                uses=str(entry.get("uses", "") or "—").replace("|", "/"),
            )
        )
        plan.append(f"{entry.get('name', '')}: {install_command(entry)}")
        if entry.get("mode") == "bundle":
            bundle = entry.get("bundle", {})
            rows.append(
                f"- `{bundle.get('dir', '')}`（入口 {bundle.get('entry', '')}）："
                f"排除 {len(bundle.get('excluded', []))} 个凭据文件，"
                f"改写 {bundle.get('rewrites', 0)} 处本机绝对路径"
            )
    system = data.get("system") or []
    if system:
        lines += [
            "",
            "## 系统依赖",
            "",
            "| 依赖 | 版本 | 用途 | 来源 | 安装 / 检查 |",
            "| --- | --- | --- | --- | --- |",
        ]
        for item in system:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name", "")).strip()
            if not name:
                continue
            purpose = str(item.get("purpose", "")).strip()
            install = str(item.get("install", "")).strip()
            check = str(item.get("check", "")).strip()
            version = version_cell(item, item.get("version"))
            source = str(item.get("url") or item.get("repo") or "").strip() or "⚠ 未登记来源"
            detail = "；".join(
                part
                for part in (
                    f"安装：{install}" if install else "",
                    f"检查：{check}" if check else "",
                )
                if part
            )
            lines.append(f"| {name} | {version} | {purpose} | {source} | {detail} |")
            plan.append(f"{name}: {install or check}")
    gaps = [entry for entry in data["sources"] if source_gap(entry)]
    system_gaps = [
        item
        for item in system
        if isinstance(item, dict)
        and item.get("name")
        and not item.get("install")
        and not item.get("url")
        and not item.get("repo")
    ]
    if gaps or system_gaps:
        lines += [
            "",
            "## 来源缺失",
            "",
            "下面这些依赖只登记了「我这里有」，没有写「从哪来」。其他人拿到工作流会装不上：",
            "",
        ]
        for entry in gaps:
            name = entry.get("name", "")
            lines.append(
                f"- `{name}`：补 `wf.py source <工作流> {name} --repo owner/repo --subpath 路径`，"
                "或 `--url` / `--install`；确实不对外分发就标 `--private`。"
            )
        for item in system_gaps:
            lines.append(
                f"- `{item.get('name')}`：补 `version`、`check`、`install` 或 `url`，"
                "让接收者知道装什么、怎么验。"
            )
    configured = []
    if data.get("config"):
        configured.append(
            {
                "name": "(工作流)",
                "config": data["config"],
                "config_where": data.get("config_where", "~/.oil-dev/preferences.md"),
                "config_status": data.get("config_status", "needs-setup"),
            }
        )
    configured += [item for item in data["sources"] if item.get("config")]
    lines += [
        "",
        "## 自定义配置",
        "",
        "第一次用到下面这些技能或工作流时,先问用户一次,再把结果记到对应位置;不改技能文件,不记密钥值。",
        "",
        *(
            [
                "| 技能 | 需要你定的事 | 记在哪 | 状态 |",
                "| --- | --- | --- | --- |",
                *[
                    "| {name} | {need} | {where} | {status} |".format(
                        name=item.get("name", ""),
                        need=item.get("config", ""),
                        where=item.get("config_where", "~/.oil-dev/preferences.md"),
                        status="已完成" if item.get("config_status") == "done" else "待配置",
                    )
                    for item in configured
                ],
            ]
            if configured
            else [
                "- 暂无登记。需要用户本人配置时,用 `wf.py config <工作流> --needs \"要定什么\" --where \"记在哪\"`(工作流级)或 `wf.py link ... --config ...`(技能级)登记。"
            ]
        ),
        "",
        "## 凭据与配置",
        "",
        "本清单不记录任何密钥值。需要你自行准备的项目：",
        "",
    ]
    credentials = [item for item in data["sources"] if item.get("credentials")]
    if credentials:
        for item in credentials:
            lines.append(f"- {item['name']}：{item['credentials']}")
    else:
        lines.append("- 暂无登记；如果用到了需要密钥的步骤，用 `wf.py link <工作流> <技能> --credentials \"需要什么、放在哪\"` 补上。")
    if rows:
        lines += ["", "## 内置副本", ""] + rows
    lines += [
        "",
        "## 恢复步骤",
        "",
        "1. 先跑自检：`py -3 scripts/check_deps.py`（若存在）或 `wf.py deps <工作流>`。",
        "2. 缺的按上表安装；可自动补装的用 `wf.py deps <工作流> --fix`，逐项确认后执行。",
        "3. 用 `wf.py check <工作流>` 核对每个技能的版本是否和登记时一致。",
        "4. 按「自定义配置」逐项确认；待配置的先问用户，不要替用户选。",
        "5. 凭据按「凭据与配置」一节自行准备，不要写进本目录。",
        "",
    ]
    return "\n".join(lines), plan


def cmd_roots(args) -> int:
    roots = discover_roots()
    if args.json:
        print(json.dumps({k: str(v) for k, v in roots.items()}, ensure_ascii=False, indent=2))
        return 0
    for name, path in roots.items():
        print(f"{name:<8} {path}")
    return 0


def cmd_scan(args) -> int:
    records = scan_skills()
    keywords = [word for word in (args.match or "").lower().split() if word]
    deep = bool(args.deep)
    if deep and not keywords:
        raise SystemExit("--deep 要和 --match 一起用，例如：scan --match \"改价 上架\" --deep")
    found_by_path: dict[str, list[dict]] = {}
    if keywords and not deep:
        records = [
            item
            for item in records
            if any(
                word in item["name"].lower() or word in item["description"].lower()
                for word in keywords
            )
        ]
    elif keywords:
        hits = []
        for item in records:
            found = search_skill_text(Path(item["path"]), keywords)
            if found:
                found_by_path[item["path"]] = found
                hits.append((len(found), item, found))
        hits.sort(key=lambda row: (-row[0], row[1]["name"]))
        records = [row[1] for row in hits]
    if args.json:
        payload = [
            {**item, "hits": found_by_path.get(item["path"], [])} if deep else item
            for item in records
        ]
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0
    if not records:
        print("没有匹配的技能。")
        return 0
    width = max(len(item["name"]) for item in records)
    for item in records:
        source = item["source"].get("label", "")
        print(f"{item['name']:<{width}}  {item['root']:<8} [{source}]  {item['description'][:60]}")
        if keywords and deep:
            for hit in found_by_path.get(item["path"], [])[:3]:
                print(f"{'':<{width}}    {hit['file']}: {hit['snippet']}")
    print(f"\n共 {len(records)} 个。")
    return 0


def search_skill_text(skill_dir: Path, keywords: list[str], cap_kb: int = 400) -> list[dict]:
    """按关键词搜技能文件夹里的全部文本，返回命中的文件与上下文。

    只看名字和描述会漏掉「能力写在正文里」的技能，所以深搜必须读文件。
    单个技能最多读 cap_kb，避免大技能把扫描拖成分钟级。
    """
    found: list[dict] = []
    budget = cap_kb * 1024
    used = 0
    for path, rel in iter_files(skill_dir):
        if used >= budget:
            break
        if not is_text_file(path) or is_credential(rel):
            continue
        try:
            size = path.stat().st_size
        except OSError:
            continue
        if size > budget - used:
            continue
        text = read_text(path)
        if text is None:
            continue
        used += size
        low = text.lower()
        matched = [word for word in keywords if word in low]
        if not matched:
            continue
        found.append({"file": rel.as_posix(), "matched": matched, "snippet": snippet_of(text, matched[0])})
    return found


def snippet_of(text: str, word: str, width: int = 36) -> str:
    index = text.lower().find(word)
    if index < 0:
        return ""
    start = max(0, index - width)
    end = min(len(text), index + len(word) + width)
    snippet = re.sub(r"\s+", " ", text[start:end]).strip()
    return ("…" if start > 0 else "") + snippet + ("…" if end < len(text) else "")


def slug_title(name: str) -> str:
    return name[len(WF_PREFIX) :].replace("-", " ")


def cmd_new(args) -> int:
    name = args.name
    if not NAME_RE.fullmatch(name) or len(name) > 64:
        raise SystemExit("工作流名字必须是小写 kebab-case 且以 wf- 开头，例如 wf-price-ops。")
    roots = discover_roots()
    shared = roots.get("shared") or (home() / ".agents" / "skills")
    target = shared / name
    if target.exists():
        raise SystemExit(f"{target} 已存在，先换名字或手动处理。")
    title = args.title or slug_title(name)
    (target / "references").mkdir(parents=True)
    with_sops = bool(getattr(args, "with_sops", False))
    (target / "SKILL.md").write_text(new_skill_md(name, title, with_sops), encoding="utf-8")
    (target / "references" / "playbook.md").write_text(new_playbook(title), encoding="utf-8")
    (target / "references" / "habits.md").write_text(new_habits(title), encoding="utf-8")
    (target / "references" / "constraints.md").write_text(new_constraints(title), encoding="utf-8")
    if with_sops:
        sops = target / "references" / "sops"
        sops.mkdir(parents=True)
        (sops / "index.md").write_text(new_sops_index(title), encoding="utf-8")
        (sops / "_template.md").write_text(new_sops_template(), encoding="utf-8")
    data = {
        "workflow": name,
        "title": title,
        "route": "",
        "status": "draft",
        "created": today(),
        "updated": today(),
        "schema": WF_SCHEMA,
        "recipe": 1,
        "maker": "",
        "reviewed": "",
        "sources": [],
    }
    write_sources(target, data)
    emit_portable_checker(target, data)
    refresh_env(target, quiet=True)
    if args.json:
        print(
            json.dumps(
                {"path": str(target), "status": "draft", "sops": with_sops},
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    print(f"已创建 {target}")
    print("补完 sources.json 里的 route 一行,再跑 `wf.py route --write <全局 AGENTS.md>` 更新技能路由。")
    print("下一步：先补 references/playbook.md 的 SOP 大纲，再登记技能依赖。")
    if with_sops:
        print("场景 SOP 骨架在 references/sops/；默认不加具体场景，用户点名后再补。")
    print(f"新技能会在下一个会话出现在技能列表里。")
    return 0


def new_skill_md(name: str, title: str, with_sops: bool = False) -> str:
    sops = (
        "\n## 场景 SOP\n\n"
        "主体的通用流程在本页和 [playbook.md](references/playbook.md)；"
        "只有特定场景需要细化时，才读 [sops/index.md](references/sops/index.md)。"
        "默认不加具体 SOP，用户点名场景后再补。\n"
        if with_sops
        else ""
    )
    return f"""---
name: {name}
description: "个人工作流（大纲态，待补充）：{title}。触发场景：TODO。不要用于 TODO。"
metadata:
  version: "0.1.0"
---

# {title}

这是个人工作流，当前是**大纲态**：阶段骨架已就位，细节待填充。
要改阶段、增减依赖或隐藏某个技能，交给 wf-maker。

## 什么时候用

TODO：写清哪些场景整段按这里走，以及单个细分任务直接找对应技能、不必走这里的边界。

## 本期不做

TODO：写清这期明确不做什么，防止范围膨胀。

## 开工

第一次用先做一次依赖自检（有 `scripts/check_deps.py` 就跑 `--bootstrap`）；以后按需，用到发现缺失再 `--need 依赖名`。

## 阶段

| 阶段 | 做什么 | 用哪个技能 | 产出 |
| --- | --- | --- | --- |
| 1 | TODO | | |

## 我的习惯与红线

见 [habits.md](references/habits.md)。

## 文件治理

项目文件按「源文件 / `docs/` / `work/` / `outputs/` / `_temp/`」五区放；项目 `AGENTS.md` 有约定时以它为准。版本变化写 `CHANGELOG.md`，任务摘要写 `docs/开发日志.md`，关键取舍写 `docs/决策.md`；清理只动可重建文件并保留回收路径。细则见 wf-maker 技能的 file-governance 文档。

## 重点强调与约束

- C1 停点不可跳过：用户没确认前不写入、不发布、不覆盖。
- C2 事实与证据：没跑过、没看过的写「未验证」，不把计划当结果。
- C3 密钥值不进工作流、清单、对话或日志。
- C4 依赖必须可复现：写清来源、版本、安装和检查；只写本机路径不算。
- C5 缺依赖先装再开工：首次 `--bootstrap` 全量探测；之后用到发现缺失再 `--need`。

完整字段与执行证据见 [constraints.md](references/constraints.md)。

## 维护与治理

- 版本：从 0.0.1 起，只在上传 GitHub 前 +0.0.1（补丁号满 100 进次版本）；本地修改不升版，只记 history；只是调用本工作流做事、只读检查、刷新依赖基线都不升版。
- 体检：每月 `audit`；每季度或每用 10 次跑 `usability` 并做三场试用；schema 落后或连续两次补同一处时按 wf-maker 的 `lifecycle.md` 翻新。
- 记录：改动原因写进 `sources.json` 的 `history`，不抄 diff。

## 依赖与环境

见 [environment.md](references/environment.md)，由 wf-maker 生成。第一次用先跑
`py -3 scripts/check_deps.py --bootstrap`；以后按需，用到发现缺失再 `--need 依赖名`。
{sops}
## 详细步骤

需要具体命令、参数和判据时读 [playbook.md](references/playbook.md)。
"""


def new_playbook(title: str) -> str:
    return f"""# {title} · 详细步骤

先写大纲，再逐段填细节。每段写清：目标、接手、步骤、交出、判据、停点、失败时怎么办。

接手和交出写「手上已经有什么 → 这一步交出什么」，判据写「做到什么程度算完」，
停点写「哪一步必须等用户确认」。缺了判据，AI 会自己脑补算不算做完；
缺了停点，该问的地方会直接往下跑。

## 1. TODO

TODO：这一段的目标。

- 接手：TODO（用户或上一步已经有什么）
- 步骤：
- 交出：TODO（这一段产出什么，下一步能直接用；产物进 work 还是 outputs）
- 判据：TODO（做到什么程度算完）
- 停点：TODO（要不要等用户确认；不用就写「无」）
"""


def new_constraints(title: str) -> str:
    return f"""# {title} · 重点强调与约束

只放必须执行、能验证的规则；偏好放 habits，安全底线放红线。
先保留下面五条通用约束，再补本工作流自己的约束。重复反馈先查原因和适用范围，临时例外不升级。

## C1 停点不可跳过
- 来源：安全底线
- 触发：用户没确认，或当前阶段写明必须停
- 必须：先停下说明影响，得到明确同意再继续
- 违反：停止当前动作，回到停点
- 执行：按 playbook 的停点逐步确认
- 证据：用户确认记录与未执行的动作清单

## C2 事实与证据
- 来源：用户强调
- 触发：报告完成、能力、测试或外部状态
- 必须：以真实命令、文件、截图或回读为证据；没验证就写「未验证」
- 违反：撤回结论，补证据或改成未验证
- 执行：收口时逐条核对判据
- 证据：命令退出码、产物路径或回读结果

## C3 密钥值不进入文件、对话或日志
- 来源：安全红线
- 触发：登记环境、写示例、报告错误时
- 必须：只写「需要什么、放在哪」，不写值
- 违反：立即停止，删除已写内容并说明
- 执行：明文密钥扫描 + 人工复核
- 证据：扫描结论行

## C4 依赖必须可复现
- 来源：用户强调
- 触发：登记或更新依赖时
- 必须：写清是什么、从哪来、什么版本、怎么装、怎么验
- 违反：不分享工作流，先补来源
- 执行：`wf.py deps --portable`
- 证据：`sources.json` 的 source 字段 + deps 结论

## C5 缺依赖先装再开工
- 来源：用户强调
- 触发：开工前、换机器后、依赖更新后
- 必须：首次用 `--bootstrap` 全量探测；之后只在真正用到依赖却发现没有时用 `--need`；缺的装好并复查通过再继续
- 违反：不带缺失往下跑
- 执行：`check_deps.py --bootstrap` / `--need`；`wf.py deps --fix` 逐项确认，确认无误批量执行才加 `--yes`
- 证据：deps 结论行与安装退出码
"""


def new_sops_index(title: str) -> str:
    return f"""# {title} · 场景 SOP

通用流程在 `SKILL.md` 和 `playbook.md`；这里只放特定场景的细化，不要重复主体流程。

| 场景 | 细化哪一步 | 入口 | 状态 |
| --- | --- | --- | --- |
| 还没有具体场景 | 用户明确指定场景时再补 | — | — |

要新增一份 SOP：复制 [_template.md](_template.md)，按八节填完，再在表里加一行。
"""


def new_sops_template() -> str:
    return """# SOP · <场景>

> 所属主体：<工作流或技能名> 的通用流程
> 细化范围：<细化哪一步或哪几节>
> 状态：待验证
> 入口：`references/sops/<文件名>.md`

## 1. 适用与不适用

- 适用：
- 不适用：

## 2. 输入与输出

- 输入：
- 默认输出：
- 目标位置：

## 3. 分档

| 档 | 条件 | 行为 |
| --- | --- | --- |
| L1 |  |  |
| L2 |  |  |
| L3 |  |  |

## 4. 步骤

1. 定目标：
2. 读输入：
3. 做第一版：
4. 写入：
5. 回读：

## 5. 停机点

- 

## 6. 成稿模板

```markdown
<可直接套用的模板>
```

## 7. 自检

- 

## 8. 失败与回退

- 目标找不到：
- 写入失败：
"""


def new_habits(title: str) -> str:
    return f"""# {title} · 习惯与注意事项

每踩一次坑就往这里追加一条，写清「什么情况、怎么错、正确做法」。

## 通用

- TODO
"""


def need_wf(name: str) -> Path:
    direct = Path(name).expanduser()
    if direct.is_dir() and (direct / "sources.json").is_file():
        return direct.resolve()
    path = find_wf(name)
    if path is None:
        raise SystemExit(f"没找到工作流 {name}（需要带 sources.json 的 wf- 目录）。")
    return path


def need_skill(name: str) -> dict:
    record = find_skill(name)
    if record is None:
        raise SystemExit(f"没找到技能 {name}。先跑 `wf.py scan` 看有哪些。")
    return record


def cmd_link(args) -> int:
    wf_dir = need_wf(args.workflow)
    data = load_sources(wf_dir)
    entry = source_by_name(data, args.skill)
    repo = str(getattr(args, "repo", "") or "").strip()
    url = str(getattr(args, "url", "") or "").strip()
    if not repo and (url or getattr(args,"install",None)) and not args.provider:
        mode, record = args.mode, None
        source = dict(kind="url", root="shared", rel=args.skill)
    elif args.provider:
        # 由插件提供、不在本机技能目录里的技能：只登记来源与用途，没有本地路径可对哈希。
        mode = "inline"
        source = {
            "kind": "plugin",
            "provider": args.provider,
            "label": f"插件 {args.provider}",
        }
        record = None
    elif repo:
        # 本机没装也能先登记来源；接收者可用 deps --fix 安装。
        mode = args.mode
        source = {
            "kind": "github",
            "repo": repo,
            "subpath": str(getattr(args, "subpath", "") or ""),
            "url": url or f"https://github.com/{repo}",
            "root": "shared",
            "rel": args.skill,
            "label": "GitHub",
        }
        record = None
    else:
        record = need_skill(args.skill)
        mode = args.mode
        source = record_of(record)
    if url:
        source["url"] = url
        if not repo and source.get("kind") in {"", "local", "folder", "library"}:
            source["kind"] = "url"
    if getattr(args, "install", None):
        source["install"] = args.install
    if getattr(args, "source_version", None):
        source["version"] = args.source_version
    if getattr(args, "private", False):
        source["private"] = True
    payload = {
        "name": args.skill,
        "mode": mode,
        "source": source,
        "recorded": today(),
        "uses": args.uses or (entry or {}).get('uses', ''),
    }
    config = getattr(args, "config", None)
    if config:
        payload["config"] = config
    elif entry is not None and entry.get("config"):
        payload["config"] = entry["config"]
    config_where = getattr(args, "config_where", None)
    if config_where:
        payload["config_where"] = config_where
    elif entry is not None and entry.get("config_where"):
        payload["config_where"] = entry["config_where"]
    config_status = getattr(args, "config_status", None)
    if config_status:
        payload["config_status"] = config_status
    elif entry is not None and entry.get("config_status"):
        payload["config_status"] = entry["config_status"]
    digest = ""
    if record is not None and mode != "inline":
        digest, files = skill_digest(Path(record["path"]))
        payload["digest"] = digest
        if len(files) <= MAX_STORED_FILES:
            payload["files"] = files
        else:
            payload["file_count"] = len(files)
    if data.get('recipe') == 1:
        import wf_ready
        for key in wf_ready.FIELDS:
            value = getattr(args,key,None) or (entry or {}).get(key)
            if value:
                payload[key] = value
        if payload.get('version_policy')=='pinned' and not source.get('version') and not source.get('commit') and entry and source.get('repo')==entry['source'].get('repo'):
            source['version'] = entry['source'].get('version','')
        normalized = wf_ready.normalize(payload)
        problems = wf_ready.audit(dict(workflow=data.get('workflow'), sources=[payload],
                                       core_routes=[args.skill] if args.skill in data.get('core_routes', []) else []))
        if problems:
            raise SystemExit('；'.join(problems))
        for key in ('dependency','provider_type','version_policy'):
            payload[key] = normalized[key]
        if normalized['version_policy']=='latest':
            for key in ('version','commit'):
                source.pop(key,None)
        payload.pop('config_status',None)
    dependency = str(getattr(args, "dependency", "") or "").strip()
    if dependency and data.get('recipe')!=1:
        payload["dependency"] = dependency
    elif data.get('recipe')!=1 and entry is not None and entry.get("dependency"):
        payload["dependency"] = entry["dependency"]
    route_role = str(getattr(args, "route_role", "") or "").strip()
    if route_role:
        payload["route_role"] = route_role
    elif entry is not None and entry.get("route_role"):
        payload["route_role"] = entry["route_role"]
    if args.credentials:
        payload["credentials"] = args.credentials
    if entry is not None:
        entry.clear()
    if entry is None:
        data["sources"].append(payload)
    else:
        entry.update(payload)
    data["sources"].sort(key=lambda item: item.get("name", ""))
    write_sources(wf_dir, data)
    refresh_env(wf_dir, quiet=True)
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0
    relation = RELATION_LABELS.get(mode, mode)
    print(f"已登记 {args.skill}（{relation}）到 {data['workflow']}。")
    if digest:
        print(f"当时哈希：{digest}")
    if args.provider:
        print(f"来源记为插件 {args.provider}：只登记来源与用途，不比对哈希。")
    if record is not None and source_gap(payload):
        print(f"[来源] {source_gap(payload)}")
        print("  其他人拿到工作流会装不上；补 `--repo owner/repo`、`--url` 或 `--install`，私有依赖加 `--private`。")
    return 0


def cmd_config(args) -> int:
    wf_dir = need_wf(args.workflow)
    data = load_sources(wf_dir)
    if args.clear:
        for key in ("config", "config_where", "config_status"):
            data.pop(key, None)
        write_sources(wf_dir, data)
        refresh_env(wf_dir, quiet=True)
        print(f"已清除 {data['workflow']} 的自定义配置。")
        return 0
    if args.needs is not None:
        data["config"] = args.needs
    if args.where is not None:
        data["config_where"] = args.where
    if args.status is not None:
        if data.get('recipe') == 1:
            raise SystemExit('本机配置状态通过 deps --record 登记')
        data["config_status"] = args.status
    write_sources(wf_dir, data)
    refresh_env(wf_dir, quiet=True)
    print(f"已登记 {data['workflow']} 的自定义配置。")
    print(f"需要定:{data.get('config', '')}")
    print(f"记在:{data.get('config_where', '')}({data.get('config_status', 'needs-setup')})")
    return 0


def cmd_source(args) -> int:
    wf_dir = need_wf(args.workflow)
    data = load_sources(wf_dir)
    entry = source_by_name(data, args.skill)
    if entry is None:
        raise SystemExit(f"{args.skill} 没有登记在 {data['workflow']} 里。")
    source = entry.setdefault("source", {})
    changed = False
    if args.repo:
        source["kind"] = "github"
        source["repo"] = args.repo
        if args.subpath is not None:
            source["subpath"] = args.subpath
        if args.url:
            source["url"] = args.url
        else:
            source.setdefault("url", f"https://github.com/{args.repo}")
        changed = True
    elif args.url:
        source["url"] = args.url
        if source.get("kind") in {"", "local", "folder", "library"}:
            source["kind"] = "url"
        changed = True
    if args.install:
        source["install"] = args.install
        changed = True
    if args.version:
        source["version"] = args.version
        changed = True
    if args.private:
        if data.get('recipe') == 1:
            raise SystemExit('私人依赖请移到私人增量')
        source["private"] = True
        changed = True
    if args.public:
        source.pop("private", None)
        changed = True
    if not changed:
        raise SystemExit(
            "没有要改的字段。至少给一个：--repo / --url / --install / --version / --private / --public。"
        )
    write_sources(wf_dir, data)
    refresh_env(wf_dir, quiet=True)
    if args.json:
        print(json.dumps({"workflow": data["workflow"], "skill": args.skill, "source": source}, ensure_ascii=False, indent=2))
        return 0
    print(f"已更新 {args.skill} 的来源。")
    if source_gap(entry):
        print(f"[来源] {source_gap(entry)}")
    else:
        print(f"来源：{source_label(entry)}")
    return 0


def cmd_unlink(args) -> int:
    wf_dir = need_wf(args.workflow)
    data = load_sources(wf_dir)
    entry = source_by_name(data, args.skill)
    if entry is None:
        raise SystemExit(f"{args.skill} 没有登记在 {data['workflow']} 里。")
    if entry.get("mode") == "bundle":
        raise SystemExit("这是内置副本，请用 `wf.py unbundle` 移除。")
    data["sources"].remove(entry)
    write_sources(wf_dir, data)
    refresh_env(wf_dir, quiet=True)
    if args.json:
        print(json.dumps({"removed": args.skill, "workflow": data["workflow"]}, ensure_ascii=False, indent=2))
        return 0
    print(f"已从 {data['workflow']} 移除引用 {args.skill}。")
    return 0


def rewrite_personal_paths(path: Path) -> int:
    if not is_text_file(path):
        return 0
    text = read_text(path)
    if text is None:
        return 0
    count = 0
    for pattern, replacement in PERSONAL_PATH_SUBS:
        text, hits = pattern.subn(replacement, text)
        count += hits
    if count:
        path.write_text(text, encoding="utf-8")
    return count


def bundle_skill(wf_dir: Path, record: dict) -> dict:
    source_dir = Path(record["path"])
    target = wf_dir / "vendor" / record["name"]
    if target.exists():
        shutil.rmtree(target)
    excluded: list[str] = []
    renames: dict[str, str] = {}
    rewrites = 0
    entry_name = "ENTRY.md"
    for path, rel in iter_files(source_dir):
        if is_credential(rel):
            excluded.append(rel.as_posix())
            continue
        name = rel.name
        if name == "SKILL.md":
            candidate = entry_name
            if (source_dir / rel.parent / candidate).exists() and rel.name != candidate:
                candidate = f"ENTRY-{rel.parent.name or record['name']}.md"
            renames[rel.as_posix()] = (rel.parent / candidate).as_posix()
            name = candidate
        destination = target / rel.parent / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, destination)
        rewrites += rewrite_personal_paths(destination)
    digest, files = skill_digest(target)
    entry = next(iter(renames.values()), "ENTRY.md")
    return {
        "dir": (Path("vendor") / record["name"]).as_posix(),
        "entry": entry,
        "digest": digest,
        "file_count": len(files),
        "excluded": excluded,
        "renames": renames,
        "rewrites": rewrites,
    }


def cmd_bundle(args) -> int:
    wf_dir = need_wf(args.workflow)
    record = need_skill(args.skill)
    if record["name"].startswith(WF_PREFIX):
        raise SystemExit("不能把另一个工作流内置进来，改成引用。")
    error = bundle_guard_error(record, args.snapshot)
    if error:
        raise SystemExit(error)
    existing = wf_dir / "vendor" / record["name"]
    if existing.is_dir() and not args.replace:
        raise SystemExit(
            f"{existing} 已经存在内置副本。要整个重写就加 --replace；"
            "只想看差异就跑 check。"
        )
    data = load_sources(wf_dir)
    source_digest, _ = skill_digest(Path(record["path"]))
    bundle = bundle_skill(wf_dir, record)
    payload = {
        "name": args.skill,
        "mode": "bundle",
        "source": record_of(record),
        "recorded": today(),
        "digest": source_digest,
        "uses": args.uses or "",
        "bundle": bundle,
    }
    if args.credentials:
        payload["credentials"] = args.credentials
    if args.snapshot and (record.get("source") or {}).get("kind") == "github":
        payload["snapshot"] = True
    entry = source_by_name(data, args.skill)
    if entry is None:
        data["sources"].append(payload)
    else:
        entry.update(payload)
    data["sources"].sort(key=lambda item: item.get("name", ""))
    write_sources(wf_dir, data)
    refresh_env(wf_dir, quiet=True)
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0
    print(f"已内置 {args.skill} 到 {bundle['dir']}（入口 {bundle['entry']}）。")
    if bundle["excluded"]:
        print(f"排除的凭据文件：{', '.join(bundle['excluded'])}")
    print(f"改写本机绝对路径 {bundle['rewrites']} 处；源哈希 {source_digest}")
    print("请再检查真实 IP、主机名、账号和邮箱；示例文件改占位符，真实 .env 只留本机。")
    return 0


def cmd_unbundle(args) -> int:
    wf_dir = need_wf(args.workflow)
    data = load_sources(wf_dir)
    entry = source_by_name(data, args.skill)
    if entry is None or entry.get("mode") != "bundle":
        raise SystemExit(f"{args.skill} 不是 {data['workflow']} 的内置副本。")
    target = wf_dir / entry.get("bundle", {}).get("dir", "")
    if target.is_dir():
        shutil.rmtree(target)
    data["sources"].remove(entry)
    vendor = wf_dir / "vendor"
    if vendor.is_dir() and not any(vendor.iterdir()):
        vendor.rmdir()
    write_sources(wf_dir, data)
    refresh_env(wf_dir, quiet=True)
    if args.json:
        print(json.dumps({"removed_bundle": args.skill, "workflow": data["workflow"]}, ensure_ascii=False, indent=2))
        return 0
    print(f"已移除内置副本 {args.skill}。")
    return 0


def cmd_env(args) -> int:
    wf_dir = need_wf(args.workflow)
    data = refresh_env(wf_dir, quiet=True)
    text, plan = render_env(wf_dir, data)
    if args.json:
        print(json.dumps({"path": str(wf_dir / "references" / "environment.md"), "text": text}, ensure_ascii=False, indent=2))
        return 0
    print(text)
    if args.install_plan:
        print("可执行的恢复命令：")
        for line in plan:
            print(f"  {line}")
    return 0


ROUTER_BEGIN = "<!-- wf-router:begin -->"
ROUTER_END = "<!-- wf-router:end -->"
WF_SCHEMA = 2
REVIEW_DAYS = 90


def review_age_days(value: str) -> int | None:
    """距上次审阅多少天；没有日期或格式不对时返回 None。"""
    try:
        return (date.today() - date.fromisoformat(value)).days
    except (TypeError, ValueError):
        return None
def route_summary(wf_dir: Path) -> str:
    data = load_sources(wf_dir)
    skill_text = read_text(wf_dir / "SKILL.md") or ""
    fields = parse_frontmatter(skill_text)
    summary = str(data.get("route") or fields.get("route") or "").strip()
    if not summary:
        description = fields.get("description", "")
        for marker in ("触发场景", "不要用于"):
            cut = description.find(marker)
            if cut > 0:
                description = description[:cut]
        summary = description.strip().rstrip("。;,. ")
        if len(summary) > 48:
            summary = summary[:48].rstrip() + "…"
    title = str(data.get("title") or fields.get("name") or wf_dir.name)
    label = summary or title
    return f"- {label} → `{wf_dir / 'SKILL.md'}`"


def render_router() -> str:
    workflows: dict[str, Path] = {}
    for wf_dir in list_workflows():
        workflows.setdefault(wf_dir.name, wf_dir)
    lines = [
        ROUTER_BEGIN,
        "## 技能路由",
        "",
        "命中下面场景,先读对应 `SKILL.md`,再动手;同一件事只走一条。",
        "",
    ]
    for name in sorted(workflows):
        lines.append(route_summary(workflows[name]))
    maker = find_skill("wf-maker")
    if maker is not None:
        maker_path = str(Path(maker["path"]) / "SKILL.md")
        lines.append(
            f"- 新建或维护工作流 skill、判断技能能否删 → `{maker_path}`"
        )
    if not workflows:
        lines.append("- (还没有工作流)")
    lines += ["", ROUTER_END]
    return "\n".join(lines)



CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff]+")
ASCII_WORD_RE = re.compile(r"[a-z0-9][a-z0-9._-]{1,}")
TRIGGER_STOPWORDS = {
    "工作流", "技能", "流程", "步骤", "阶段", "用法", "使用", "需要", "可以",
    "这个", "那个", "什么", "怎么", "不是", "不要", "触发", "场景", "任务",
    "产物", "判断", "标准", "维护", "更新", "检查", "支持", "负责", "适合",
    "直接", "完整", "用户", "时候", "然后", "还是", "以及", "一个", "多个",
    "每次", "先走", "这条", "用于", "不用于", "做", "走", "用",
    "工作", "不用", "当用", "时使", "户要", "作流", "走这", "发场", "展应",
    "习材", "理本", "件开", "再按", "或要", "与参", "只做", "做成", "时先", "也不", "用时",
}


def semantic_tokens(text: str) -> set[str]:
    """把中英文描述切成可比的短语集合；中文用二元字，英文用单词。"""
    low = text.lower()
    tokens = {word for word in ASCII_WORD_RE.findall(low) if len(word) > 1}
    for run in CJK_RUN_RE.findall(low):
        if len(run) == 1:
            tokens.add(run)
            continue
        for index in range(len(run) - 1):
            tokens.add(run[index : index + 2])
    return {token for token in tokens if token not in TRIGGER_STOPWORDS}


def trigger_scope_text(description: str) -> str:
    """只保留触发范围，去掉「不用于」之后的排除边界。"""
    text = description
    for marker in ("。不用于", "；不用于", ";不用于", "不用于", "不要用于", "不适用于"):
        cut = text.find(marker)
        if cut > 0:
            text = text[:cut]
            break
    return text


def workflow_profile(wf_dir: Path) -> dict:
    data = load_sources(wf_dir)
    skill = read_text(wf_dir / "SKILL.md") or ""
    fields = parse_frontmatter(skill)
    description = str(fields.get("description", "")).strip()
    text = " ".join(
        part
        for part in (
            data.get("title", ""),
            trigger_scope_text(description),
            data.get("route", ""),
        )
        if part
    )
    return {
        "name": data.get("workflow") or wf_dir.name,
        "title": data.get("title") or fields.get("name") or wf_dir.name,
        "description": description,
        "route": str(data.get("route", "")).strip(),
        "tokens": semantic_tokens(text),
    }


def overlap_rows(profiles: list[dict], limit: int = 5) -> list[dict]:
    results = []
    for index, profile in enumerate(profiles):
        rivals = []
        for other_index, other in enumerate(profiles):
            if index == other_index:
                continue
            shared = profile["tokens"] & other["tokens"]
            if not shared:
                continue
            score = len(shared) / max(1, min(len(profile["tokens"]), len(other["tokens"])))
            rivals.append(
                {
                    "name": other["name"],
                    "title": other["title"],
                    "score": round(score, 3),
                    "shared": sorted(shared)[:12],
                }
            )
        rivals.sort(key=lambda item: (-item["score"], item["name"]))
        results.append(
            {
                "name": profile["name"],
                "title": profile["title"],
                "rivals": rivals[: max(0, limit)],
            }
        )
    return results


def cmd_overlap(args) -> int:
    names = [args.workflow] if args.workflow else []
    if names:
        targets = [need_wf(names[0])]
    else:
        targets = list_workflows()
    if not targets:
        print("还没有任何工作流。先建一个再查重叠。")
        return 0
    profile_by_path = {wf_dir.resolve(): workflow_profile(wf_dir) for wf_dir in list_workflows()}
    payload = []
    for wf_dir in targets:
        profile = profile_by_path.get(wf_dir.resolve()) or workflow_profile(wf_dir)
        rivals = []
        for other in profile_by_path.values():
            if other["name"] == profile["name"]:
                continue
            shared = profile["tokens"] & other["tokens"]
            if not shared:
                continue
            score = len(shared) / max(1, min(len(profile["tokens"]), len(other["tokens"])))
            if score < args.min_score:
                continue
            rivals.append(
                {
                    "name": other["name"],
                    "title": other["title"],
                    "score": round(score, 3),
                    "shared": sorted(shared)[:12],
                }
            )
        rivals.sort(key=lambda item: (-item["score"], item["name"]))
        payload.append({"name": profile["name"], "title": profile["title"], "rivals": rivals[: args.limit]})
    if args.json:
        print(json.dumps({"reports": payload}, ensure_ascii=False, indent=2))
        return 0
    for report in payload:
        print(f"{report['name']}（{report['title']}）")
        if not report["rivals"]:
            print(f"  没有超过 {args.min_score:.2f} 的近似工作流。")
            continue
        for rival in report["rivals"]:
            shared = "、".join(rival["shared"][:8])
            print(f"  {rival['score']:.3f}  {rival['name']}  共有：{shared}")
        print("  处理：读对方 description，补一条「不用于」或收窄触发词；不要把两条流程都留给用户猜。")
    return 0


def trigger_phrases(description: str) -> list[str]:
    text = description
    if "触发场景" in text:
        text = text.split("触发场景", 1)[1]
    for marker in ("。不用于", "；不用于", ";不用于", "不用于"):
        if marker in text:
            text = text.split(marker, 1)[0]
    parts = re.split(r"[、，,；;。]", text)
    phrases: list[str] = []
    for part in parts:
        clean = part.strip(" ：:。.;；")
        if 2 <= len(clean) <= 40 and clean not in phrases:
            phrases.append(clean)
    return phrases[:8]


def trigger_digest(description: str) -> str:
    return "sha256:" + hashlib.sha256(description.encode("utf-8")).hexdigest()


def trigger_eval_notes(wf_dir: Path) -> list[str]:
    path = wf_dir / "evals" / "trigger-queries.json"
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [f"[评测] evals/trigger-queries.json 读不了：{exc}"]
    notes = []
    skill = read_text(wf_dir / "SKILL.md") or ""
    description = str(parse_frontmatter(skill).get("description", "")).strip()
    if data.get("description_digest") and data.get("description_digest") != trigger_digest(description):
        notes.append("[评测] 触发测试早于当前 description；改完描述后重跑 `wf.py trigger <工作流> --write --force` 并复验。")
    if not data.get("positive") or not data.get("negative"):
        notes.append("[评测] 触发测试的 positive / negative 还没填完；先补真实原话和近邻负例。")
    return notes


def cmd_trigger(args) -> int:
    wf_dir = need_wf(args.workflow)
    data = load_sources(wf_dir)
    skill = read_text(wf_dir / "SKILL.md") or ""
    fields = parse_frontmatter(skill)
    description = str(fields.get("description", "")).strip()
    positives = trigger_phrases(description)
    if not positives:
        positives = [str(data.get("title") or wf_dir.name)]
    target_profile = workflow_profile(wf_dir)
    candidates = []
    for other in list_workflows():
        if other.resolve() == wf_dir.resolve():
            continue
        other_profile = workflow_profile(other)
        shared = target_profile["tokens"] & other_profile["tokens"]
        score = len(shared) / max(1, min(len(target_profile["tokens"]), len(other_profile["tokens"])))
        candidates.append(
            {
                "name": other_profile["name"],
                "title": other_profile["title"],
                "description": other_profile["description"][:120],
                "overlap": round(score, 3),
            }
        )
    candidates.sort(key=lambda item: (-item["overlap"], item["name"]))
    negative_hints = candidates[:8]
    payload = {
        "workflow": data.get("workflow") or wf_dir.name,
        "description": description,
        "description_digest": trigger_digest(description),
        "runs": max(1, args.runs),
        "positive": positives,
        "negative": [],
        "negative_hints": negative_hints,
        "pass_rule": "正例至少 80% 命中；负例误触发不超过 20%；每条跑 3 次。",
        "created": today(),
    }
    target = wf_dir / "evals" / "trigger-queries.json"
    if args.write:
        if target.exists() and not args.force:
            raise SystemExit(f"{target} 已存在；确要重写加 --force，避免覆盖已有测试结果。")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        readme = target.parent / "README.md"
        if not readme.exists():
            readme.write_text(
                "# 触发测试\n\n"
                "1. 把 `negative` 补成近邻负例：兄弟工作流、具体子技能、用户会说的相似任务。\n"
                "2. 每条在新会话只给 description 和 SKILL.md，跑 3 次；记录是否触发、是否走对入口。\n"
                "3. 正例命中低于 80% 或负例误触发高于 20% 时，先改 description，不改正文堆规则。\n"
                "4. 用 `wf.py check --strict` 确认描述变化后测试没有过期。\n",
                encoding="utf-8",
            )
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"{payload['workflow']} 触发测试模板")
        print(f"正例：{len(positives)} 条；负例先留空，按 negative_hints 补 8–10 条。")
        for phrase in positives:
            print(f"  + {phrase}")
        if negative_hints:
            print("近邻候选：" + "、".join(item["name"] for item in negative_hints[:8]))
        if args.write:
            print(f"已写入 {target}；下一步补 negative，跑 3 次并记录命中率。")
        else:
            print("只预览；加 --write 生成 evals/trigger-queries.json。")
    return 0


def cmd_route(args) -> int:
    block = render_router()
    if args.json:
        print(json.dumps({"text": block}, ensure_ascii=False, indent=2))
        return 0
    if not args.write:
        print(block)
        return 0
    target = Path(args.write).expanduser()
    text = target.read_text(encoding="utf-8") if target.exists() else ""
    if ROUTER_BEGIN in text and ROUTER_END in text:
        start = text.index(ROUTER_BEGIN)
        end = text.index(ROUTER_END) + len(ROUTER_END)
        updated = text[:start] + block + text[end:]
    else:
        separator = "\n\n" if text.strip() else ""
        updated = text.rstrip() + separator + block + "\n"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(updated, encoding="utf-8")
    print(f"已写入 {target}")
    return 0


def diff_files(old: dict[str, str], new: dict[str, str]) -> tuple[list[str], list[str], list[str]]:
    changed = sorted(k for k in old if k in new and old[k] != new[k])
    removed = sorted(k for k in old if k not in new)
    added = sorted(k for k in new if k not in old)
    return changed, removed, added


def agent_skill_present(agent: str, name: str) -> bool:
    roots = discover_roots()
    root = roots.get(agent)
    if root is not None and (root / name).exists():
        return True
    # 共享目录里的技能每个 Agent 都读得到，不算隐藏。
    shared = roots.get("shared")
    return bool(shared is not None and (shared / name).exists())


def cmd_show(args) -> int:
    wf_dir = need_wf(args.workflow)
    data = load_sources(wf_dir)
    rows = []
    for entry in data["sources"]:
        bundle_dir = bundle_dir_of(wf_dir, entry) if entry.get("mode") == "bundle" else None
        resolved = bundle_dir or resolve_entry(entry)
        inline = entry.get("mode") == "inline"
        plugin = entry.get("source", {}).get("kind") == "plugin"
        rows.append(
            {
                "name": entry.get("name", ""),
                "mode": RELATION_LABELS.get(entry.get("mode", ""), entry.get("mode", "")),
                "path": "（由插件提供）" if plugin else (str(resolved) if resolved else ""),
                "exists": inline or bool(resolved and resolved.exists()),
                "hidden": False
                if plugin
                else not agent_skill_present(args.agent, entry.get("name", "")),
                "uses": entry.get("uses", ""),
            }
        )
    if args.json:
        print(json.dumps({"workflow": data["workflow"], "status": data.get("status"), "sources": rows}, ensure_ascii=False, indent=2))
        return 0
    print(f"{data['workflow']}（{data.get('status', '')}）")
    if not rows:
        print("  还没有登记任何技能。")
        return 0
    for row in rows:
        flag = "隐藏" if row["hidden"] else "显示"
        state = "" if row["exists"] else "  [路径不存在]"
        print(f"  {row['name']:<24} {row['mode']:<6} {flag}  {row['path']}{state}")
    return 0


GROWTH_LIMITS = (
    ("SKILL.md", 150),
    ("references/playbook.md", 300),
    ("references/habits.md", 120),
)

CONSTRAINT_BLOCK_RE = re.compile(r"^##\s+(C\d+)\s+(.+)$", re.MULTILINE)
CONSTRAINT_FIELDS = ("触发", "必须", "违反", "执行", "证据")
CONSTRAINT_VAGUE = ("注意", "提醒", "尽量", "酌情", "自行把握")
CONSTRAINT_CONCRETE = ("scripts/", "check", "停", "确认", "--apply", "退出码", "人工复核")


def check_constraints(wf_dir: Path) -> tuple[list[str], int]:
    """约束必须有执行方式和证据，否则只是一句口号。"""
    path = wf_dir / "references" / "constraints.md"
    skill_text = read_text(wf_dir / "SKILL.md") or ""
    mentions = "## 重点强调与约束" in skill_text
    if not path.is_file():
        if mentions:
            return ["[约束] SKILL.md 有「重点强调与约束」，但缺 references/constraints.md。"], 1
        return [], 0
    text = read_text(path) or ""
    notes: list[str] = []
    blocking = 0
    if "references/constraints.md" not in skill_text:
        notes.append("[约束] constraints.md 没有从 SKILL.md 链接，执行时不会被读到。")
        blocking += 1
    parts = CONSTRAINT_BLOCK_RE.split(text)
    if len(parts) < 4:
        notes.append("[约束] constraints.md 里没有 C1 这样的约束块。")
        return notes, blocking
    seen: set[str] = set()
    count = 0
    for index in range(1, len(parts), 3):
        cid = parts[index].strip()
        title = parts[index + 1].strip()
        body = parts[index + 2]
        count += 1
        if cid in seen:
            notes.append(f"[约束] {cid} 重复定义。")
            blocking += 1
        seen.add(cid)
        if not title:
            notes.append(f"[约束] {cid} 缺少标题。")
        missing = []
        values = {}
        for field in CONSTRAINT_FIELDS:
            match = re.search(rf"^-\s*{field}[：:]\s*(.+)$", body, re.MULTILINE)
            if match:
                values[field] = match.group(1).strip()
            else:
                missing.append(field)
        if missing:
            notes.append(f"[约束] {cid} 缺少：{' / '.join(missing)}。")
            blocking += 1
            continue
        enforcement = values["执行"]
        if any(word in enforcement for word in CONSTRAINT_VAGUE) and not any(
            token in enforcement for token in CONSTRAINT_CONCRETE
        ):
            notes.append(f"[约束] {cid} 的执行方式不可验证：{enforcement}")
            blocking += 1
    if count > 7:
        notes.append(f"[约束] 共 {count} 条，超过 7 条会稀释重点；合并或下沉到 habits。")
    return notes, blocking


def check_sources(data: dict) -> tuple[list[str], int]:
    """检查依赖是否写清「是什么、从哪来、什么版本、怎么装、怎么验」。"""
    notes: list[str] = []
    blocking = 0
    for entry in data.get("sources", []) or []:
        if not isinstance(entry, dict):
            continue
        gap = source_gap(entry)
        if gap:
            notes.append(f"[来源] {gap}")
            blocking += 1
        source = entry.get("source", {}) or {}
        if source.get("repo") and not source.get("commit") and not source.get("version"):
            notes.append(
                f"[来源] {entry.get('name', '')}：有仓库但没记提交或版本，"
                "deps 无法判断是否最新。"
            )
    for item in data.get("system") or []:
        if not isinstance(item, dict) or not item.get("name"):
            continue
        name = str(item.get("name"))
        if not item.get("install") and not item.get("url") and not item.get("repo"):
            notes.append(f"[来源] 系统依赖 {name}：缺安装方式或来源网址，其他人无法复现。")
            blocking += 1
        if not item.get("check"):
            notes.append(f"[来源] 系统依赖 {name}：缺检查命令，deps 只能人工确认。")
        if not item.get("version"):
            notes.append(f"[来源] 系统依赖 {name}：缺版本（version），无法判断是否过旧。")
    return notes, blocking


def environment_sync_notes(
    wf_dir: Path, data: dict | None = None
) -> tuple[list[str], int]:
    """核对派生环境清单与登记/已装版本是否一致；只读，不改任何登记摘要。"""
    data = load_sources(wf_dir) if data is None else data
    target = wf_dir / "references" / "environment.md"
    name = data.get("workflow") or wf_dir.name
    if not target.is_file():
        return [f"[同步] 缺 references/environment.md；跑 `wf.py env {name}` 生成。"], 1
    actual = read_text(target) or ""
    probe = dict(data)
    if not probe.get("updated"):
        match = re.search(r"(?m)^更新时间：(\d{4}-\d{2}-\d{2})$", actual)
        if match:
            probe["updated"] = match.group(1)
    rendered, _ = render_env(wf_dir, probe)
    notes: list[str] = []
    blocking = 0
    if actual != rendered:
        notes.append(
            f"[同步] references/environment.md 与当前登记/已装版本不一致；跑 `wf.py env {name}` 重新生成，不要手改。"
        )
        blocking += 1
    expected = str(data.get("env_digest") or "").strip()
    if expected and expected != hashlib.sha256(actual.encode("utf-8")).hexdigest():
        notes.append(
            "[同步] environment.md 与 sources.json 的 env_digest 不符；跑 `wf.py env` 重新生成并核对，不自动改登记摘要。"
        )
        blocking += 1
    return notes, blocking


def dependency_sync_audit(
    wf_dir: Path, data: dict | None = None
) -> tuple[list[str], int]:
    """严格核对依赖登记、证据、已装文件、内置副本与派生环境清单是否同步。

    只读检查：不改 sources.json、不重算也不信任当前文件摘要。旧版缺字段的
    记录会报缺证据，但不会让加载或默认 check 崩溃。
    """
    data = load_sources(wf_dir) if data is None else data
    notes: list[str] = []
    blocking = 0

    def flag(note: str, block: bool = True) -> None:
        nonlocal blocking
        notes.append(note)
        if block:
            blocking += 1

    for entry in data.get("sources", []) or []:
        if not isinstance(entry, dict) or not entry.get("name"):
            continue
        name = str(entry.get("name") or "")
        mode = str(entry.get("mode") or "")
        source = entry.get("source", {}) or {}
        bundle = entry.get("bundle", {}) or {}
        vendor = entry.get("vendor", {}) or {}
        bundled = mode == "bundle" or bool(vendor)
        gap = source_gap(entry)
        if gap:
            flag(f"[同步] 来源缺失：{gap}")
        commit = str(source.get("commit") or "").strip()
        version = str(source.get("version") or "").strip()
        if data.get('recipe') == 1 and not bundled:
            if entry.get('version_policy')=='pinned' and not entry.get('pin_reason'):
                flag(f'[同步] {name} 缺锁定原因')
            continue
        if source.get("repo") and not commit and not version:
            flag(f"[同步] {name}：有 GitHub 仓库但缺 commit / version 证据，无法锁定上游。")
        problem = entry_bundle_problem(entry)
        if problem:
            flag(f"[同步] {problem}")
        digest = str(entry.get("digest") or "").strip()
        files = entry.get("files")
        if digest and isinstance(files, dict) and files and digest_of(files) != digest:
            flag(
                f"[同步] {name}：登记的 files 与 digest 不一致；疑似手改或摘要过时，人工核对后重新 link。"
            )
        if bundled:
            rel = str(bundle.get("dir") or vendor.get("dir") or "").strip()
            path = wf_dir / rel if rel else None
            if path is None or not path.is_dir():
                flag(f"[同步] {name}：内置副本目录丢失（{rel or '未登记目录'}）。")
                continue
            expected = str(bundle.get("digest") or "").strip()
            if not expected and mode != "bundle":
                expected = digest
            if not expected:
                flag(f"[同步] {name}：内置登记缺 bundle.digest，无法确认副本未被改动。")
            else:
                actual, _ = skill_digest(path)
                if actual != expected:
                    flag(
                        f"[同步] {name}：内置副本文件与登记摘要不一致；核对后重新 bundle，不能自动信任当前内容。"
                    )
            continue
        if mode == "inline" or source.get("kind") == "plugin":
            continue
        path = resolve_entry(entry)
        installed = bool(path and path.is_dir())
        installed_version = skill_version(path) if installed else ""
        if version and installed_version and not version_matches(version, installed_version):
            flag(f"[同步] {name}：登记版本 {version} 与已装版本 {installed_version} 不符。")
        if not installed:
            if not gap:
                flag(f"[同步提示] {name}：本机未安装，未核对已装文件；安装后跑 deps 核对。", block=False)
            continue
        if not digest:
            flag(f"[同步] {name}：缺摘要证据（digest），无法发现已装文件漂移；维护时重新 link 补齐。")
            continue
        current, files_now = skill_digest(path)
        if current != digest:
            changed, removed, added = diff_files(entry.get("files") or {}, files_now)
            detail = describe_diff(changed, removed, added)
            flag(
                f"[同步] {name}：已装文件已漂移，与登记摘要不一致（{detail}）；读变更后重新 link，不能自动信任新摘要。"
            )
    for item in data.get("system") or []:
        if not isinstance(item, dict) or not item.get("name"):
            continue
        name = str(item.get("name"))
        if not item.get("install") and not item.get("url") and not item.get("repo"):
            flag(f"[同步] 系统依赖 {name}：缺安装方式或来源网址，其他人无法复现。")
        if not str(item.get("check") or "").strip():
            flag(f"[同步] 系统依赖 {name}：缺检查命令，无法验证是否装好。")
        if data.get('recipe') != 1 and not str(item.get("version") or "").strip():
            flag(f"[同步] 系统依赖 {name}：缺版本（version），无法判断是否过旧。")
    env_notes, env_blocking = environment_sync_notes(wf_dir, data)
    notes.extend(env_notes)
    blocking += env_blocking
    return notes, blocking


def check_growth(wf_dir: Path) -> list[str]:
    """按体量预算报出膨胀点，只提示，不阻断。"""
    notes: list[str] = []
    for relative, limit in GROWTH_LIMITS:
        text = read_text(wf_dir / relative)
        if text is None:
            continue
        count = len(text.splitlines())
        if count > limit:
            notes.append(f"[体量] {relative} 共 {count} 行，超过 {limit}；按维护规则拆分或归档。")
    references = wf_dir / "references"
    if references.is_dir():
        for path in sorted(references.glob("*.md")):
            if path.name in {"playbook.md", "habits.md", "environment.md"}:
                continue
            text = read_text(path) or ""
            count = len(text.splitlines())
            if count > 300:
                notes.append(f"[体量] references/{path.name} 共 {count} 行，超过 300；拆分或移到 SOP。")
            elif count > 200 and "## 目录" not in text:
                notes.append(f"[体量] references/{path.name} 超过 200 行，补一节「目录」或拆分。")
        stages = references / "stages"
        if stages.is_dir():
            for path in sorted(stages.glob("*.md")):
                text = read_text(path) or ""
                count = len(text.splitlines())
                if count > 300:
                    notes.append(f"[体量] references/stages/{path.name} 共 {count} 行，超过 300；再拆一个阶段文件。")
                elif count > 200 and "## 目录" not in text:
                    notes.append(f"[体量] references/stages/{path.name} 超过 200 行，补一节「目录」或再拆。")
    return notes


def cmd_review(args) -> int:
    from wf_review import impact, case_errors
    if args.review == 'impact':
        result = impact(args.target, map(load_sources, list_workflows()))
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    root = need_wf(args.target)
    try:
        cases = json.loads((root / 'evals' / 'behavior.json').read_text(encoding='utf-8'))
        errors = case_errors(cases, root)
    except (OSError, ValueError) as exc:
        errors = [str(exc)]
    print(json.dumps({'errors': errors, 'scope': '仅核对记录和证据文件，结果需人工或独立评审。'}, ensure_ascii=False))
    return int(bool(errors))


def cmd_check(args) -> int:
    if args.workflow and (args.workflow == 'wf-maker' or Path(args.workflow).resolve() == MAKER_ROOT):
        from wf_review import check_library
        notes = check_library(MAKER_ROOT)
        if args.json:
            print(json.dumps({'reports': [{'workflow': 'wf-maker', 'notes': notes}], 'blocking': len(notes)}, ensure_ascii=False))
        else:
            print('\n'.join(notes) or 'wf-maker：Pathfinder 原件与清单一致。另跑 validate 和单测。')
        return int(bool(notes))
    if args.workflow:
        targets = [need_wf(args.workflow)]
    else:
        targets = list_workflows()
    if not targets:
        print("还没有任何工作流。用 `wf.py new wf-名字` 建一个。")
        return 0
    reports = []
    blocking = 0
    for wf_dir in targets:
        data = load_sources(wf_dir)
        notes: list[str] = []
        if data.get('recipe') == 1:
            import wf_ready
            try:
                issues = wf_ready.audit(data)
            except ValueError as exc:
                issues = [str(exc)]
            notes.extend(issues)
            blocking += len(issues)
        for entry in ([] if getattr(args, "sync", False) else data["sources"]):
            name = entry.get("name", "")
            problem = entry_bundle_problem(entry)
            if problem:
                notes.append(f"[问题] {problem}")
                blocking += 1
            mode = entry.get("mode")
            if mode == "inline":
                continue
            if mode == "bundle":
                bundle_dir = bundle_dir_of(wf_dir, entry)
                if bundle_dir is None:
                    notes.append(f"[问题] {name}：内置副本目录丢失。")
                    blocking += 1
                    continue
                bundle_digest, _ = skill_digest(bundle_dir)
                if bundle_digest != entry.get("bundle", {}).get("digest"):
                    notes.append(f"[注意] {name}：内置副本被改过。")
                resolved = resolve_entry(entry)
                if resolved is None or not resolved.exists():
                    notes.append(f"[提示] {name}：原技能不在了，仍使用内置副本。")
                    continue
                source_digest, files = skill_digest(resolved)
                if source_digest != entry.get("digest"):
                    changed, removed, added = diff_files(entry.get("files", {}), files)
                    detail = describe_diff(changed, removed, added)
                    notes.append(f"[更新] {name}：原技能已改动（{detail}），看看要不要刷新内置副本。")
                continue
            resolved = resolve_entry(entry)
            if resolved is None or not resolved.exists():
                if source_gap(entry):
                    notes.append(f"[问题] {name}：登记的位置找不到了，也没有可复现的来源。")
                    blocking += 1
                else:
                    notes.append(f"[提示] {name}：本机未安装，但已登记来源；用 `deps --fix` 安装。")
                continue
            current, files = skill_digest(resolved)
            if current != entry.get("digest") and (entry.get('digest') or data.get('recipe') != 1):
                changed, removed, added = diff_files(entry.get("files", {}), files)
                detail = describe_diff(changed, removed, added)
                notes.append(f"[更新] {name}：原技能已改动（{detail}），读一遍变更再决定工作流里哪几条要改。")
            if not agent_skill_present(args.agent, name) and entry["source"]["root"] == "library":
                notes.append(f"[提示] {name}：已对 {args.agent} 隐藏，工作流仍能按登记路径读到。")
        try:
            from wf_script import script_errors

            script_problems, script_warnings = script_errors(wf_dir, data)
            for item in script_problems:
                notes.append(f"[脚本] {item}")
                blocking += 1
            for item in script_warnings:
                notes.append(f"[脚本注意] {item}")
        except Exception as exc:
            notes.append(f"[脚本] 检查器跑不动：{exc}")
            blocking += 1
        if data.get("status") == "draft":
            playbook = wf_dir / "references" / "playbook.md"
            text = read_text(playbook) or ""
            todos = text.count("TODO")
            if todos:
                notes.append(f"[大纲] playbook.md 还有 {todos} 处 TODO 未填。")
            skill_md = read_text(wf_dir / "SKILL.md") or ""
            if "TODO" in skill_md:
                notes.append("[大纲] SKILL.md 里还没写清触发场景与边界。")
            if not (wf_dir / "references" / "environment.md").is_file():
                notes.append("[大纲] 还没有环境清单，跑 `wf.py env`。")
        meta = parse_frontmatter(read_text(wf_dir / 'SKILL.md') or '')
        if 'route' in data and not str(data.get('route') or meta.get('route') or '').strip():
            notes.append('[路由] 缺显式 route，预览会回退到描述；正式发行前补齐。')
            if args.strict and data.get('schema') == WF_SCHEMA:
                blocking += 1
        stage_notes, stage_gaps = check_stages(wf_dir)
        if args.strict:
            notes.extend(stage_notes)
            blocking += stage_gaps
        constraint_notes, constraint_blocking = check_constraints(wf_dir)
        notes.extend(constraint_notes)
        blocking += constraint_blocking
        if args.portable or args.sources:
            if not getattr(args, "sync", False):
                source_notes, source_gaps = check_sources(data)
                notes.extend(source_notes)
                if args.portable:
                    blocking += source_gaps
        if getattr(args, "sync", False):
            sync_notes, sync_blocking = dependency_sync_audit(wf_dir, data)
            notes.extend(sync_notes)
            blocking += sync_blocking
        notes.extend(check_sops(wf_dir))
        notes.extend(check_growth(wf_dir))
        notes.extend(trigger_eval_notes(wf_dir))
        reports.append((data["workflow"], notes))
    if args.json:
        print(json.dumps({"reports": [{"workflow": n, "notes": x} for n, x in reports], "blocking": blocking}, ensure_ascii=False, indent=2))
        return 1 if blocking else 0
    for name, notes in reports:
        print(f"{name}")
        if not notes:
            print("  一切正常。")
            continue
        for note in notes:
            print(f"  {note}")
    return 1 if blocking else 0


def maker_version() -> str:
    return skill_version(MAKER_ROOT)


def check_payload(
    wf_dir: Path,
    strict: bool = False,
    agent: str = "codex",
    sources: bool = False,
) -> dict:
    command = [
        sys.executable,
        str(Path(__file__).resolve()),
        "--json",
        "check",
        str(wf_dir),
        "--agent",
        agent,
    ]
    if strict:
        command.append("--strict")
    if sources:
        command.append("--sources")
    proc = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace")
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError:
        detail = (proc.stderr or proc.stdout).strip().splitlines()
        message = detail[-1] if detail else "没有输出"
        return {
            "reports": [{"workflow": wf_dir.name, "notes": [f"[问题] 检查器跑不动：{message}"]}],
            "blocking": 1,
        }


def audit_workflow(wf_dir: Path, strict: bool = False, agent: str = "codex") -> dict:
    data = load_sources(wf_dir)
    payload = check_payload(wf_dir, strict, agent, sources=True)
    report = (payload.get("reports") or [{}])[0]
    notes = list(report.get("notes") or [])
    blocking = int(payload.get("blocking") or 0)
    try:
        schema = int(data.get("schema") or 1)
    except (TypeError, ValueError):
        schema = 1
    maker = str(data.get("maker") or "")
    reviewed = str(data.get("reviewed") or "")
    review_age = review_age_days(reviewed)
    if review_age is not None and review_age > REVIEW_DAYS:
        notes.append(
            f"[审阅] 距上次审阅 {review_age} 天，超过 {REVIEW_DAYS} 天；"
            "按 references/governance.md 做一次深审。"
        )
    counts = {
        "更新": sum(1 for note in notes if note.startswith("[更新]")),
        "体量": sum(1 for note in notes if note.startswith("[体量]")),
        "约束": sum(1 for note in notes if note.startswith("[约束]")),
        "来源": sum(1 for note in notes if note.startswith("[来源]")),
        "脚本": sum(1 for note in notes if note.startswith("[脚本")),
        "大纲": sum(1 for note in notes if note.startswith("[大纲]")),
        "审阅": sum(1 for note in notes if note.startswith("[审阅]")),
    }
    if blocking:
        state = "阻断"
    elif schema < WF_SCHEMA:
        state = "待刷新"
    elif not maker:
        state = "待盖章"
    elif notes:
        state = "有提示"
    else:
        state = "正常"
    return {
        "name": data.get("workflow") or wf_dir.name,
        "path": str(wf_dir),
        "version": skill_version(wf_dir),
        "status": data.get("status") or "",
        "schema": schema,
        "maker": maker,
        "maker_current": maker_version(),
        "reviewed": reviewed,
        "review_age_days": review_age,
        "state": state,
        "blocking": blocking,
        "notes": notes,
        "counts": {key: value for key, value in counts.items() if value},
    }


def fenced_blocks(text: str) -> int:
    """粗略统计代码/命令块数量；只用于好用检测的自动信号。"""
    return len(re.findall(r"(?m)^```", text)) // 2


def usability_report(wf_dir: Path, agent: str = "codex") -> dict:
    """收集好用检测的自动信号；判断仍要由真实试用证据完成。"""
    data = load_sources(wf_dir)
    skill = read_text(wf_dir / "SKILL.md") or ""
    stage_content = stage_text(wf_dir)
    fields = parse_frontmatter(skill)
    description = str(fields.get("description") or "")
    references_dir = wf_dir / "references"
    refs = (
        sorted(references_dir.glob("*.md")) + sorted((references_dir / "stages").glob("*.md"))
        if references_dir.is_dir()
        else []
    )
    non_env = [path for path in refs if path.name != "environment.md"]
    ref_lines = [len((read_text(path) or "").splitlines()) for path in non_env]
    stages = list(iter_stages(stage_content))
    _, stage_gaps = check_stages(wf_dir)
    growth = [note for note in check_growth(wf_dir) if note.startswith("[体量]")]
    scripts = data.get("scripts") or []
    tests_dir = wf_dir / "tests"
    tests = list(tests_dir.glob("test_*.py")) if tests_dir.is_dir() else []
    payload = check_payload(wf_dir, strict=False, agent=agent)
    report = (payload.get("reports") or [{}])[0]
    notes = list(report.get("notes") or [])
    blocking = int(payload.get("blocking") or 0)
    skill_lines = len(skill.splitlines())
    todo = skill.count("TODO") + stage_content.count("TODO")
    has_exclude = any(token in description for token in ("不用于", "不要用于", "不走"))
    has_route = bool(str(data.get("route") or "").strip())
    has_stage_table = "| 阶段" in skill or "| 步骤" in skill
    has_entry = any(token in skill for token in ("主线", "开工", "快速开始", "阶段"))
    max_reference = max(ref_lines) if ref_lines else 0
    warnings: list[str] = []
    if not has_exclude:
        warnings.append("description 没写排除边界，容易误触发")
    if not has_route:
        warnings.append("sources.json 没有 route，全局路由接不上")
    if stage_gaps:
        warnings.append(f"{stage_gaps} 个阶段缺判据或停点")
    if blocking:
        warnings.append(f"check 有 {blocking} 个阻断")
    if todo:
        warnings.append(f"还有 {todo} 处 TODO")
    if skill_lines > 150:
        warnings.append(f"SKILL.md {skill_lines} 行，超过 150")
    if max_reference > 300:
        warnings.append(f"references 最长 {max_reference} 行，超过 300")
    if len(description) > 600:
        warnings.append(f"description {len(description)} 字，触发描述偏长")
    warnings.extend(growth)
    return {
        "workflow": data.get("workflow") or wf_dir.name,
        "version": skill_version(wf_dir),
        "description_chars": len(description),
        "has_exclude": has_exclude,
        "has_route": has_route,
        "skill_lines": skill_lines,
        "has_stage_table": has_stage_table,
        "has_entry": has_entry,
        "stages": len(stages),
        "stage_gaps": stage_gaps,
        "references": len(refs),
        "max_reference_lines": max_reference,
        "commands": fenced_blocks(skill) + fenced_blocks(stage_content),
        "stops": stage_content.count("停点") + stage_content.count("停下"),
        "judges": stage_content.count("判据") + stage_content.count("验收"),
        "scripts": len(scripts),
        "tests": len(tests),
        "dependencies": len(data.get("sources") or []),
        "todo": todo,
        "blocking": blocking,
        "check_notes": notes,
        "review_age_days": review_age_days(str(data.get("reviewed") or "")),
        "warnings": warnings,
        "trials": [
            "冷启动：新会话只读 description + SKILL，能否在 3 步内开始？",
            "典型任务：拿最近一个真实任务走一遍；比不用省了什么？",
            "维护任务：改一条依赖或规则，能否在 10 分钟内找到唯一位置？",
        ],
        "verdict_options": ["实用", "有条件实用", "不实用：合并 / 重做 / 退役"],
    }


def cmd_audit(args) -> int:
    targets = [need_wf(args.workflow)] if args.workflow else list_workflows()
    if not targets:
        print("还没有任何工作流。用 `wf.py new wf-名字` 建一个。")
        return 0
    rows = [audit_workflow(wf_dir, args.strict, args.agent) for wf_dir in targets]
    states = ("正常", "有提示", "待盖章", "待刷新", "阻断")
    summary = {state: sum(1 for row in rows if row["state"] == state) for state in states}
    if args.json:
        print(
            json.dumps(
                {"maker": maker_version(), "schema": WF_SCHEMA, "workflows": rows, "summary": summary},
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print(f"wf-maker {maker_version()} · schema {WF_SCHEMA}")
        for row in rows:
            flags = " ".join(f"{key}{value}" for key, value in row["counts"].items())
            print(
                f"- {row['name']}  {row['version'] or '-'}  {row['status'] or '-'}  "
                f"schema {row['schema']}/{WF_SCHEMA}  maker {row['maker'] or '-'}  "
                f"审阅 {row['reviewed'] or '-'}  {row['state']}  {flags}".rstrip()
            )
        print(
            f"共 {len(rows)} 个："
            + "，".join(f"{summary[state]} {state}" for state in states if summary[state])
            + "。"
        )
    failed = any(row["state"] == "阻断" for row in rows)
    if args.strict:
        failed = failed or any(row["state"] in {"待刷新", "待盖章"} for row in rows)
    return 1 if failed else 0


def cmd_usability(args) -> int:
    wf_dir = need_wf(args.workflow)
    report = usability_report(wf_dir, args.agent)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    mark = lambda value: "✓" if value else "缺"
    print(f"{report['workflow']} {report['version'] or '-'} · 好用检测")
    print("自动信号（只作初筛，不代替真实试用）")
    print(
        f"  触发   description {report['description_chars']} 字 · "
        f"排除边界 {mark(report['has_exclude'])} · 路由 {mark(report['has_route'])}"
    )
    print(
        f"  上手   SKILL {report['skill_lines']} 行 · "
        f"阶段表 {mark(report['has_stage_table'])} · 主线/开工 {mark(report['has_entry'])} · "
        f"阶段/车道 {report['stages']}"
    )
    print(
        f"  执行   代码块 {report['commands']} · 停点 {report['stops']} · "
        f"判据 {report['stages'] - report['stage_gaps']}/{report['stages']} · "
        f"脚本 {report['scripts']} · 测试 {report['tests']}"
    )
    print(
        f"  维护   提示 {len(report['warnings'])} 条 · 依赖 {report['dependencies']} · "
        f"TODO {report['todo']} · check {report['blocking']} 阻断 · "
        f"审阅 {report['review_age_days'] if report['review_age_days'] is not None else '-'} 天"
    )
    if report["warnings"]:
        print("需先处理：")
        for warning in report["warnings"]:
            print(f"  - {warning}")
    print("三场试用（必须做，结论写进 stamp --note 或 history）")
    for index, trial in enumerate(report["trials"], 1):
        print(f"  {index}. {trial}")
    print("判定（人来填）")
    print("  □ 实用   □ 有条件实用   □ 不实用：合并 / 重做 / 退役")
    print("  证据：最近任务 / 省下的步骤或返工 / 最卡的一步")
    return 0


def stamp_workflow(wf_dir: Path, note: str = "", force: bool = False) -> dict:
    payload = check_payload(wf_dir, strict=True)
    report = (payload.get("reports") or [{}])[0]
    notes = list(report.get("notes") or [])
    blocking = int(payload.get("blocking") or 0)
    if blocking and not force:
        return {"stamped": False, "blocking": blocking, "notes": notes}
    data = load_sources(wf_dir)
    before = {
        "schema": data.get("schema") or 1,
        "maker": data.get("maker") or "",
        "reviewed": data.get("reviewed") or "",
    }
    data["schema"] = WF_SCHEMA
    data["maker"] = maker_version()
    data["reviewed"] = today()
    if note.strip():
        history = data.get("history")
        if not isinstance(history, list):
            history = []
            data["history"] = history
        history.append(
            {
                "date": today(),
                "version": skill_version(wf_dir),
                "reason": f"审阅盖章：{' '.join(note.split())}",
            }
        )
    refresh_env(wf_dir, quiet=True, data=data)
    return {
        "stamped": True,
        "blocking": blocking,
        "notes": notes,
        "before": before,
        "after": {"schema": WF_SCHEMA, "maker": maker_version(), "reviewed": today()},
    }


def cmd_stamp(args) -> int:
    wf_dir = need_wf(args.target)
    result = stamp_workflow(wf_dir, args.note or "", args.force)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif not result["stamped"]:
        print(f"检查未通过（{result['blocking']} 个阻断），先修完再盖章；确需跳过加 --force。")
        for note in result["notes"]:
            print(f"  {note}")
    else:
        after = result["after"]
        print(f"已盖章：schema {after['schema']} / maker {after['maker']} / 审阅 {after['reviewed']}")
        if result["blocking"]:
            print(f"注意：有 {result['blocking']} 个阻断，--force 已跳过。")
        elif result["notes"]:
            print(f"仍有 {len(result['notes'])} 条提示，已记录在案。")
    return 0 if result["stamped"] else 1


STAGE_HEADING_RE = re.compile(r"(?m)^## ")
STAGE_NUMBER_RE = re.compile(r"^(?:\d+(?:\.\d+)?[\.、\s]|阶段\s*\d+|(?:车道|支线)\s*[①-⑩0-9])")
JUDGE_RE = re.compile(
    r"判据|完成标准|验收|怎么算好|做到什么程度|算可以交付|可以交付|检查样本|检查表|"
    r"逐项检查|复核|自审|是否(?:完整|一致|正确|对得上)|通过标准"
)
OUTPUT_RE = re.compile(r"产出|交出|产物|输出|交付")
ASK_RE = re.compile(r"等用户确认|先问用户|问用户|等确认|用户点头")
STOP_RE = re.compile(r"停点|停止点|停下|等用户确认|等确认")
STAGE_SKIP_RE = re.compile(r"名词|目录|工具|进度|背景|取舍|原则|说明|实际情况|底座|下一步|开发约定")


def iter_stages(playbook_text: str):
    """按二级标题切出编号阶段；名词速查、目录这类非阶段小节跳过。"""
    for block in STAGE_HEADING_RE.split(playbook_text):
        if not STAGE_NUMBER_RE.match(block):
            continue
        title = block.splitlines()[0].strip() if block.splitlines() else ""
        if STAGE_SKIP_RE.search(title):
            continue
        yield title, block


def stage_text(wf_dir: Path) -> str:
    """playbook 加 references/stages/*.md；拆分的阶段手册也要参与统计和校验。"""
    parts: list[str] = []
    playbook = read_text(wf_dir / "references" / "playbook.md")
    if playbook:
        parts.append(playbook)
    stages_dir = wf_dir / "references" / "stages"
    if stages_dir.is_dir():
        for path in sorted(stages_dir.glob("*.md")):
            text = read_text(path)
            if text:
                parts.append(text)
    return "\n\n".join(parts)


def check_stages(wf_dir: Path) -> tuple[list[str], int]:
    """每个阶段至少要有一句判据；会等用户的地方要写停点。

    判据缺了，AI 只能自己脑补「算不算做完」；停点缺了，该问的地方会直接往下跑。
    只在 check --strict 时启用，避免给已有工作流制造日常噪音。
    """
    text = stage_text(wf_dir)
    if not text:
        return [], 0
    notes: list[str] = []
    gaps = 0
    for title, block in iter_stages(text):
        missing = []
        if not JUDGE_RE.search(block) and not OUTPUT_RE.search(block):
            missing.append("判据")
        if ASK_RE.search(block) and not STOP_RE.search(block):
            missing.append("停点")
        if not missing:
            continue
        gaps += 1
        notes.append(f"[阶段] 「{title}」缺{'、'.join(missing)}：判据写做到什么程度算完，停点写哪一步停下等确认。")
    return notes, gaps


def describe_diff(changed: list[str], removed: list[str], added: list[str]) -> str:
    parts = []
    if changed:
        parts.append("改动 " + ", ".join(changed[:6]))
    if added:
        parts.append("新增 " + ", ".join(added[:4]))
    if removed:
        parts.append("删除 " + ", ".join(removed[:4]))
    return "；".join(parts) if parts else "文件集合不同"


SOP_LINK_RE = re.compile(r"\]\(([^)]+\.md)\)")


def check_sops(wf_dir: Path) -> list[str]:
    sops = wf_dir / "references" / "sops"
    if not sops.is_dir():
        return []
    notes: list[str] = []
    index = sops / "index.md"
    if not index.is_file():
        notes.append("[注意] references/sops 存在但没有 index.md，补一个场景索引。")
    else:
        text = read_text(index) or ""
        for link in SOP_LINK_RE.findall(text):
            if link.startswith(("http:", "https:", "#")):
                continue
            if not (sops / link).resolve().exists():
                notes.append(f"[注意] SOP 索引指向不存在的文件：{link}")
        if "_template.md" not in text and "模板" not in text:
            notes.append("[提示] SOP 索引没提模板，新增场景容易各写各的。")
    if not (sops / "_template.md").is_file():
        notes.append("[提示] 没有 _template.md，新增场景 SOP 会缺统一骨架。")
    notes.extend(check_sop_folders(sops))
    skill = read_text(wf_dir / "SKILL.md") or ""
    if "sops/index.md" not in skill and "SOP" not in skill:
        notes.append("[提示] SKILL.md 没提场景 SOP，SOP 多了会找不到入口。")
    return notes


def check_sop_folders(sops: Path) -> list[str]:
    """SOP 正文只讲流程；经验放同名文件夹，按 00-index 的编号按需读。"""
    notes: list[str] = []
    for doc in sorted(sops.glob("*.md")):
        if doc.stem == "index" or doc.stem.startswith("_"):
            continue
        line_count = len((read_text(doc) or "").splitlines())
        folder = sops / doc.stem
        if not folder.is_dir():
            if line_count > 150:
                notes.append(
                    f"[体量] sops/{doc.name} 共 {line_count} 行，超过 150；"
                    f"建 sops/{doc.stem}/ 放经验，正文只留流程。"
                )
            continue
        folder_index = folder / "00-index.md"
        if not folder_index.is_file():
            notes.append(f"[提示] sops/{doc.stem}/ 缺 00-index.md，经验文件没有入口。")
        else:
            index_text = read_text(folder_index) or ""
            if len(index_text.splitlines()) > 20:
                notes.append(f"[体量] sops/{doc.stem}/00-index.md 超过 20 行；只留文件、步骤和读取时机。")
            for link in SOP_LINK_RE.findall(index_text):
                if link.startswith(("http:", "https:", "#")):
                    continue
                if not (folder / link).resolve().exists():
                    notes.append(f"[注意] sops/{doc.stem}/00-index.md 指向不存在的文件：{link}")
        for child in sorted(folder.rglob("*.md")):
            relative = child.relative_to(folder).as_posix()
            if relative == "00-index.md":
                continue
            child_lines = len((read_text(child) or "").splitlines())
            if child_lines > 120:
                notes.append(
                    f"[体量] sops/{doc.stem}/{relative} 共 {child_lines} 行，超过 120；"
                    "一个文件只讲一个主题，超了再拆。"
                )
        if line_count > 150:
            notes.append(f"[体量] sops/{doc.name} 共 {line_count} 行，超过 150；把细节移到 sops/{doc.stem}/。")
    for folder in sorted(path for path in sops.iterdir() if path.is_dir()):
        if not folder.name.startswith("_") and not (sops / f"{folder.name}.md").is_file():
            notes.append(f"[注意] sops/{folder.name}/ 没有同名 SOP 正文 {folder.name}.md。")
    return notes


def cmd_links(args) -> int:
    index: dict[str, list[str]] = {}
    for wf_dir in list_workflows():
        data = load_sources(wf_dir)
        for entry in data["sources"]:
            index.setdefault(entry.get("name", ""), []).append(data["workflow"])
    if args.skill:
        users = index.get(args.skill, [])
        if args.json:
            print(json.dumps({"skill": args.skill, "workflows": users}, ensure_ascii=False, indent=2))
            return 0
        if not users:
            print(f"{args.skill} 没有登记引用，仍需核查宿主和未登记调用。")
            return 0
        print(f"{args.skill} 被 {len(users)} 个工作流引用：")
        for name in users:
            print(f"  {name}")
        return 0
    if args.json:
        print(json.dumps(index, ensure_ascii=False, indent=2))
        return 0
    if not index:
        print("还没有登记任何引用。")
        return 0
    for name in sorted(index):
        print(f"{name}: {', '.join(index[name])}")
    return 0


def magpie_command() -> str | None:
    return shutil.which("magpie")


def library_agents(name: str) -> list[str] | None:
    for item in load_magpie_library().get("skills", []):
        if isinstance(item, dict) and item.get("name") == name:
            return list(item.get("agents", []))
    return None


def cmd_hide(args) -> int:
    return set_visibility(args, hide=True)


def cmd_unhide(args) -> int:
    return set_visibility(args, hide=False)


def set_visibility(args, hide: bool) -> int:
    name = args.skill
    agents = library_agents(name)
    if agents is None:
        raise SystemExit(
            f"{name} 不在 magpie 库里（本机自建技能），本工具不动它。"
            "要收起它只能移动目录，那属于删除操作，需要你手动确认。"
        )
    target = args.agent
    if hide:
        new_agents = [item for item in agents if item != target]
    else:
        new_agents = agents if target in agents else agents + [target]
    command = "magpie library skill agents {name} {agents}".format(
        name=name, agents=",".join(new_agents) if new_agents else "none"
    )
    workflows = [
        load_sources(wf_dir)["workflow"]
        for wf_dir in list_workflows()
        if source_by_name(load_sources(wf_dir), name)
    ]
    if args.json:
        print(
            json.dumps(
                {
                    "skill": name,
                    "agent": target,
                    "action": "hide" if hide else "unhide",
                    "before": agents,
                    "after": new_agents,
                    "command": command,
                    "workflows": workflows,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    verb = "隐藏" if hide else "恢复显示"
    print(f"{verb} {name}（对 {target}）：{','.join(agents) or '无'} -> {','.join(new_agents) or '无'}")
    if workflows:
        print(f"被这些工作流引用：{', '.join(workflows)}")
    print(f"要执行的命令：{command}")
    if not args.apply:
        print("（确认后再加 --apply 执行；本工具不会自己动 magpie 配置）")
        return 0
    binary = magpie_command()
    if binary is None:
        raise SystemExit("没找到 magpie 命令，请手动执行上面的命令。")
    result = subprocess.run(
        [binary, "library", "skill", "agents", name, ",".join(new_agents) if new_agents else "none"],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise SystemExit(f"magpie 命令失败：{result.stderr.strip() or result.stdout.strip()}")
    present = agent_skill_present(target, name)
    print(f"已执行。{target} 现在{'能看到' if present else '看不到'} {name}。")
    for wf_dir in list_workflows():
        data = load_sources(wf_dir)
        entry = source_by_name(data, name)
        if entry is not None:
            entry["hidden"] = hide
            write_sources(wf_dir, data)
    return 0


def creator_script(name: str) -> Path | None:
    """在已安装的技能里找 oil-skill-creator 的脚本。"""
    record = find_skill("oil-skill-creator")
    if record is None:
        return None
    path = Path(record["path"]) / "scripts" / name
    return path if path.is_file() else None


def resolve_target(target: str) -> Path:
    """可以用工作流名、已安装技能名，或直接给目录。"""
    wf_dir = find_wf(target)
    if wf_dir is not None:
        return wf_dir
    record = find_skill(target)
    if record is not None:
        return Path(record["path"])
    path = Path(target).expanduser()
    if path.is_dir():
        return path
    raise SystemExit(f"没找到 {target}：它不是工作流，也不是已安装的技能，也不是目录。")


def run_creator_script(args, target: str, script_name: str, extra: list[str]) -> int:
    skill_dir = resolve_target(target)
    script = creator_script(script_name)
    if script is None:
        raise SystemExit(
            f"没找到 oil-skill-creator 的 {script_name}。装回那个技能即可；"
            "暂时不方便时，先把整个工作流目录复制一份到工作区再改。"
        )
    command = [sys.executable, str(script), str(skill_dir), *extra]
    if args.json:
        command.append("--json")
    print("执行：" + " ".join(command))
    result = subprocess.run(command, capture_output=True, text=True)
    sys.stdout.write(result.stdout)
    sys.stderr.write(result.stderr)
    return result.returncode


def cmd_snapshot(args) -> int:
    extra = ["--dry-run"] if args.dry_run else []
    return run_creator_script(args, args.target, "snapshot_skill.py", extra)


def append_history(skill_dir: Path, version: str, reason: str) -> Path | None:
    path = skill_dir / "sources.json"
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    history = data.get("history")
    if not isinstance(history, list):
        history = []
        data["history"] = history
    history.append(
        {
            "date": today(),
            "version": version or "",
            "reason": " ".join(str(reason).split()),
        }
    )
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def cmd_bump(args) -> int:
    skill_dir = resolve_target(args.target)
    workflow_env = (skill_dir / "sources.json").is_file()
    if args.write and workflow_env:
        data = load_sources(skill_dir)
        notes, blocking = environment_sync_notes(skill_dir, data)
        # 已生成的文件未被手改时，允许自动刷新过期的派生内容。
        actual = read_text(skill_dir / "references" / "environment.md")
        if blocking and actual and data.get("env_digest") == hashlib.sha256(actual.encode()).hexdigest():
            refresh_env(skill_dir, quiet=True, data=data)
            blocking = 0
        if blocking:
            if args.json:
                print(json.dumps({
                    "target": str(skill_dir),
                    "written": False,
                    "blocking": blocking,
                    "notes": notes,
                }, ensure_ascii=False, indent=2))
            else:
                print(f"bump 未写入：{skill_dir.name} 的环境清单与登记不同步。")
                for note in notes:
                    print(f"  {note}")
                print("先跑 `wf.py env <目标>` 重新生成，再 bump；不会自动改登记摘要。")
            return 1
        if not getattr(args, "offline", False):
            refresh_versions(skill_dir, load_sources(skill_dir),
                             argparse.Namespace(write=True, timeout=8, no_run=False), auto=True)
    level = policy_bump_level(skill_version(skill_dir), args.level)
    if level != args.level and not args.json:
        print(f"补丁号满 100，自动进位：{args.level} → {level}")
    extra = ["--bump", level]
    if args.write:
        extra.append("--write")
    code = run_creator_script(args, args.target, "version_skill.py", extra)
    if code == 0 and args.write and args.reason:
        path = append_history(skill_dir, skill_version(skill_dir), args.reason)
        if not args.json:
            if path is None:
                print("没有 sources.json，原因请写进 commit message 或维护记录。")
            else:
                print(f"已记入 {path} 的 history")
    if code == 0 and args.write and workflow_env:
        notes, blocking = environment_sync_notes(skill_dir)
        if blocking:
            if not args.json:
                print("bump 已写入，但环境清单随后与登记不一致；请跑 `wf.py env <目标>`：")
                for note in notes:
                    print(f"  {note}")
            return 1
    return code


def _bundle_paths(wf_dir: Path) -> list[str]:
    try:
        data = load_sources(wf_dir)
    except SystemExit:
        return []
    paths: list[str] = []
    for entry in data.get("sources", []):
        if entry.get("mode") != "bundle":
            continue
        directory = str((entry.get("bundle") or {}).get("dir") or "").strip("/")
        if directory:
            paths.append(directory.replace("\\", "/"))
    return paths


def _is_bundle_diagnostic(diagnostic: dict, bundle_paths: list[str]) -> bool:
    path = str(diagnostic.get("path") or "").replace("\\", "/")
    return any(path == root or path.startswith(root + "/") for root in bundle_paths)


def _render_validation(payload: dict, skipped: list[dict], strict: bool) -> int:
    diagnostics = list(payload.get("diagnostics") or [])
    errors = sum(1 for item in diagnostics if item.get("severity") == "error")
    warnings = sum(1 for item in diagnostics if item.get("severity") == "warning")
    payload["summary"] = {"errors": errors, "warnings": warnings}
    payload["passed"] = errors == 0 and (not strict or warnings == 0)
    if skipped:
        payload["extension_diagnostics"] = skipped
        payload["extension_summary"] = {
            "errors": sum(1 for item in skipped if item.get("severity") == "error"),
            "warnings": sum(1 for item in skipped if item.get("severity") == "warning"),
        }
    return 0 if payload["passed"] else 1


def cmd_validate(args) -> int:
    validator = creator_script("validate_skill.py")
    if validator is None:
        raise SystemExit(
            "没找到 oil-skill-creator 的校验脚本。可以装回该技能，或先手动检查："
            "目录名与 frontmatter 的 name 一致、description 写清不触发场景、"
            "SKILL.md 不超过 300 行、references 能从 SKILL.md 链接到。"
        )
    path = Path(args.target)
    if not path.is_dir():
        record = find_skill(args.target)
        if record is None:
            raise SystemExit(f"没找到技能或目录：{args.target}")
        path = Path(record["path"])
    command = [sys.executable, str(validator), str(path), "--weak-model", "--json"]
    if args.public:
        command.append("--public")
    if args.universal:
        command.append("--universal")
    result = subprocess.run(command, capture_output=True, text=True)
    try:
        payload = json.loads(result.stdout)
    except (TypeError, ValueError):
        sys.stdout.write(result.stdout)
        sys.stderr.write(result.stderr)
        return result.returncode

    bundle_paths = [] if args.full or args.universal else _bundle_paths(path)
    diagnostics = list(payload.get("diagnostics") or [])
    skipped = [item for item in diagnostics if _is_bundle_diagnostic(item, bundle_paths)]
    payload["diagnostics"] = [item for item in diagnostics if item not in skipped]
    code = _render_validation(payload, skipped, args.strict)
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        for item in payload["diagnostics"]:
            location = f" {item['path']}" if item.get("path") else ""
            if item.get("line"):
                location += f":{item['line']}"
            print(f"[{str(item.get('severity', 'info')).upper()}] {item.get('code', '')}{location} - {item.get('message', '')}")
        if skipped:
            print(f"[提示] 已跳过 {len(skipped)} 条内置/扩展资源诊断；需要审查扩展资源时加 `--full`。")
        status = "PASS" if code == 0 else "FAIL"
        summary = payload["summary"]
        print(f"{status}：{summary['errors']} 个错误，{summary['warnings']} 个警告；SKILL.md 共 {payload.get('metrics', {}).get('skill_md_lines', 0)} 行")
    return code


def cmd_build(args) -> int:
    command = [
        sys.executable,
        str(Path(__file__).with_name("wf_factory.py")),
        "--spec",
        args.spec,
    ]
    for flag, value in (
        ("--root", args.root),
        ("--route-write", args.route_write),
    ):
        if value:
            command += [flag, value]
    for flag, enabled in (
        ("--dry-run", args.dry_run),
        ("--skip-checks", args.skip_checks),
        ("--json", args.json),
    ):
        if enabled:
            command.append(flag)
    result = subprocess.run(command, capture_output=True, text=True)
    sys.stdout.write(result.stdout)
    sys.stderr.write(result.stderr)
    return result.returncode


def cmd_script(args) -> int:
    root = need_wf(args.workflow)
    if args.script_command == "attach":
        command = [
            sys.executable,
            str(Path(__file__).with_name("wf_script.py")),
            "attach",
            str(root),
            "--skill",
            args.skill,
            "--entry",
            args.entry,
            "--purpose",
            args.purpose,
            "--kind",
            args.kind,
        ]
        if args.json:
            command.append("--json")
        result = subprocess.run(command, capture_output=True, text=True)
        sys.stdout.write(result.stdout)
        sys.stderr.write(result.stderr)
        return result.returncode
    command = [
        sys.executable,
        str(Path(__file__).with_name("wf_script.py")),
        "new",
        str(root),
        "--name",
        args.name,
        "--purpose",
        args.purpose,
        "--kind",
        args.kind,
        "--lang",
        args.lang,
    ]
    if args.ref:
        command += ["--ref", args.ref]
    if args.json:
        command.append("--json")
    result = subprocess.run(command, capture_output=True, text=True)
    sys.stdout.write(result.stdout)
    sys.stderr.write(result.stderr)
    return result.returncode


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="wf.py", description="工作流 Skill 的脚手架与维护工具")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser('assets', help='管理独立个人增量与锁定版本恢复，详见 assets -h')
    sub.add_parser('share', help='扫描或按白名单导出，详见 share -h')

    sub.add_parser("roots", help="列出探测到的技能根目录").set_defaults(func=cmd_roots)

    scan = sub.add_parser("scan", help="列出本机技能及其来源")
    scan.add_argument("--match", help="按名字或描述粗筛")
    scan.add_argument(
        "--deep",
        action="store_true",
        help="连技能正文和 references 一起搜，找出描述里没写的用法（较慢）",
    )
    scan.set_defaults(func=cmd_scan)

    new = sub.add_parser("new", help="新建工作流骨架（默认 draft）")
    new.add_argument("name")
    new.add_argument("--title", help="工作流标题")
    new.add_argument(
        "--with-sops",
        action="store_true",
        help="额外生成 references/sops/ 骨架；默认不加，用户点名场景后才需要",
    )
    new.set_defaults(func=cmd_new)

    build = sub.add_parser("build", help="按 JSON 规格生成完整工作流骨架并跑检查")
    build.add_argument("--spec", required=True, help="规格 JSON 路径")
    build.add_argument("--root", help="技能根目录；默认使用本机 shared 技能目录")
    build.add_argument("--dry-run", action="store_true")
    build.add_argument("--skip-checks", action="store_true")
    build.add_argument("--route-write", help="生成后写入指定 AGENTS.md 的路由段")
    build.add_argument("--json", action="store_true")
    build.set_defaults(func=cmd_build)

    script = sub.add_parser("script", help="给工作流生成或复用脚本")
    script_sub = script.add_subparsers(dest="script_command", required=True)
    script_new = script_sub.add_parser("new")
    script_new.add_argument("workflow")
    script_new.add_argument("--name", required=True, help="snake_case 脚本名")
    script_new.add_argument("--purpose", required=True, help="脚本要解决的问题")
    script_new.add_argument("--kind", choices=["detector", "helper", "adapter"], default="helper")
    script_new.add_argument("--lang", choices=["python", "powershell", "node"], default="python")
    script_new.add_argument("--ref", help="引用的技能名；adapter 建议填写")
    script_new.add_argument("--json", action="store_true")
    script_new.set_defaults(func=cmd_script)

    script_attach = script_sub.add_parser("attach")
    script_attach.add_argument("workflow")
    script_attach.add_argument("--skill", required=True, help="已登记的引用技能名")
    script_attach.add_argument("--entry", required=True, help="相对该技能目录的脚本路径")
    script_attach.add_argument("--purpose", required=True)
    script_attach.add_argument("--kind", choices=["detector", "helper", "adapter"], default="helper")
    script_attach.add_argument("--json", action="store_true")
    script_attach.set_defaults(func=cmd_script)

    link = sub.add_parser("link", help="登记一个引用")
    link.add_argument("workflow")
    link.add_argument("skill")
    link.add_argument("--mode", default="reference", choices=["reference", "inline"])
    link.add_argument(
        "--provider",
        help="技能由插件提供、不在本机技能目录时填插件名（记为 inline，只进环境清单）",
    )
    link.add_argument("--uses", help="在哪一步用它")
    link.add_argument("--credentials", help="需要什么凭据、放在哪（不写值）")
    link.add_argument("--config", help="需要用户本人定什么(只写事项,不写值)")
    link.add_argument("--config-where", help="配置结果记在哪,例如 ~/.oil-dev/preferences.md 或项目 AGENTS.md")
    link.add_argument("--config-status", choices=["needs-setup", "done"], help="这项自定义配置的状态")
    link.add_argument("--repo", help="GitHub 仓库 owner/repo；本机没装也能先登记来源")
    link.add_argument("--subpath", help="技能在仓库里的子路径，例如 skills/oil-plan")
    link.add_argument("--url", help="来源网址（技能页、发布页或文档页）")
    link.add_argument("--install", help="自定义安装命令；deps --fix 会用")
    link.add_argument("--version", "--source-version", dest="source_version", help="上游版本、tag 或提交")
    link.add_argument("--dependency", choices=["core", "conditional", "optional", "host", "private"], default="", help="依赖级别")
    for field in ('version-policy','pin-reason','provider-type','when','verify','missing','permissions','handoff','return-to'):
        link.add_argument('--'+field)
    link.add_argument("--route-role", help="路由或阶段职责，例如阶段分流、任务交接")
    link.add_argument("--private", action="store_true", help="私有依赖，不随工作流分发")
    link.set_defaults(func=cmd_link)

    config = sub.add_parser("config", help="登记工作流级自定义配置")
    config.add_argument("workflow")
    config.add_argument("--needs", help="需要用户本人定什么")
    config.add_argument("--where", help="记在哪")
    config.add_argument("--status", choices=["needs-setup", "done"])
    config.add_argument("--clear", action="store_true", help="清除工作流级自定义配置")
    config.set_defaults(func=cmd_config)

    source = sub.add_parser("source", help="补或改依赖的来源、版本与安装命令")
    source.add_argument("workflow")
    source.add_argument("skill")
    source.add_argument("--repo", help="GitHub 仓库 owner/repo")
    source.add_argument("--subpath", help="技能在仓库里的子路径")
    source.add_argument("--url", help="来源网址")
    source.add_argument("--install", help="自定义安装命令")
    source.add_argument("--version", help="上游版本、tag 或提交")
    source.add_argument("--private", action="store_true", help="标为私有依赖，不随工作流分发")
    source.add_argument("--public", action="store_true", help="取消私有标记")
    source.set_defaults(func=cmd_source)

    unlink = sub.add_parser("unlink", help="移除一个引用")
    unlink.add_argument("workflow")
    unlink.add_argument("skill")
    unlink.set_defaults(func=cmd_unlink)

    bundle = sub.add_parser("bundle", help="把没有上游来源的技能内置进来")
    bundle.add_argument("workflow")
    bundle.add_argument("skill")
    bundle.add_argument("--uses", help="在哪一步用它")
    bundle.add_argument("--credentials", help="需要什么凭据、放在哪（不写值）")
    bundle.add_argument("--replace", action="store_true", help="副本已存在时整个重写")
    bundle.add_argument(
        "--snapshot",
        action="store_true",
        help="明知有 GitHub 上游仍做快照（不跟上游自动同步）",
    )
    bundle.set_defaults(func=cmd_bundle)

    unbundle = sub.add_parser("unbundle", help="移除内置副本")
    unbundle.add_argument("workflow")
    unbundle.add_argument("skill")
    unbundle.set_defaults(func=cmd_unbundle)

    env = sub.add_parser("env", help="刷新环境清单")
    env.add_argument("workflow")
    env.add_argument("--install-plan", action="store_true", help="附带恢复命令")
    env.set_defaults(func=cmd_env)

    deps = sub.add_parser("deps", help="依赖体检：缺失、版本、来源与最新版")
    deps.add_argument("workflow")
    import wf_ready
    wf_ready.options(deps)
    deps.add_argument("--offline", action="store_true", help="不联网查 GitHub 最新版")
    deps.add_argument("--fix", action="store_true", help="逐项确认后安装缺失依赖")
    deps.add_argument("--upgrade", action="store_true", help="配合 --fix，把可更新项也升级")
    deps.add_argument("--yes", action="store_true", help="不再逐项确认，直接执行安装命令")
    deps.add_argument("--bootstrap", action="store_true", help="首次使用：全量探测并记下已初始化状态")
    deps.add_argument("--force", action="store_true", help="配合 --bootstrap，忽略已初始化状态")
    deps.add_argument(
        "--need",
        action="append",
        metavar="NAME",
        help="按需检查/补装某个依赖，可重复；实际用到时再触发",
    )
    deps.add_argument("--portable", action="store_true", help="来源缺失也算失败")
    deps.add_argument("--no-run", action="store_true", help="不执行 sources.json 里的 check 命令")
    deps.add_argument("--quiet", action="store_true", help="齐全时不输出")
    deps.add_argument("--verbose", action="store_true", help="齐全时也展开完整表格")
    deps.add_argument("--timeout", type=int, default=15, help="单条检查命令超时秒数")
    deps.add_argument("--emit", action="store_true", help="生成可随工作流分发的 scripts/check_deps.py")
    deps.add_argument("--json", action="store_true")
    deps.add_argument("--refresh", action="store_true", help="查询本机与上游版本，默认预览")
    deps.add_argument("--write", action="store_true", help="登记查询结果并刷新清单，不安装或改变基线")
    deps.set_defaults(func=cmd_deps)

    route = sub.add_parser("route", help="生成或更新全局 AGENTS.md 的技能路由段")
    route.add_argument("--write", help="写入指定的 AGENTS.md;省略则只打印")
    route.set_defaults(func=cmd_route)


    overlap = sub.add_parser("overlap", help="检查工作流描述的触发词重叠")
    overlap.add_argument("workflow", nargs="?")
    overlap.add_argument("--limit", type=int, default=5)
    overlap.add_argument("--min-score", type=float, default=0.12)
    overlap.set_defaults(func=cmd_overlap)

    for action, help_text in [('impact', '查直接与传递引用'), ('evidence', '核对行为回归记录和证据文件')]:
        review = sub.add_parser(action, help=help_text)
        review.add_argument('target')
        review.set_defaults(func=cmd_review, review=action)

    trigger = sub.add_parser("trigger", help="为工作流生成触发测试模板")
    trigger.add_argument("workflow")
    trigger.add_argument("--write", action="store_true")
    trigger.add_argument("--force", action="store_true")
    trigger.add_argument("--runs", type=int, default=3)
    trigger.set_defaults(func=cmd_trigger)

    show = sub.add_parser("show", help="列出工作流的依赖与解析后的路径")
    show.add_argument("workflow")
    show.add_argument("--agent", default="codex", help="用哪个宿主的目录判断是否被隐藏")
    show.set_defaults(func=cmd_show)

    check = sub.add_parser("check", help="漂移、大纲与脚本契约检查")
    check.add_argument("workflow", nargs="?", help="不填则检查全部工作流")
    check.add_argument("--agent", default="codex")
    check.add_argument(
        "--strict",
        action="store_true",
        help="把阶段缺判据/停点也列为阻断项",
    )
    check.add_argument(
        "--portable",
        action="store_true",
        help="把依赖来源缺失也列为阻断项",
    )
    check.add_argument(
        "--sources",
        action="store_true",
        help="显示依赖来源缺失，但不阻断",
    )
    check.add_argument(
        "--sync",
        action="store_true",
        help="严格核对依赖证据、已装文件、内置副本与环境清单同步（只读）",
    )
    check.set_defaults(func=cmd_check)

    audit = sub.add_parser("audit", help="盘点工作流：版本、schema、提示与盖章状态")
    audit.add_argument("workflow", nargs="?", help="不填则盘点全部")
    audit.add_argument("--agent", default="codex")
    audit.add_argument("--strict", action="store_true", help="待刷新/待盖章也算失败")
    audit.set_defaults(func=cmd_audit)

    usability = sub.add_parser("usability", help="好用检测：自动信号 + 三场试用卡")
    usability.add_argument("workflow")
    usability.add_argument("--agent", default="codex")
    usability.set_defaults(func=cmd_usability)

    stamp = sub.add_parser("stamp", help="审阅通过后记录 maker 版本与 schema")
    stamp.add_argument("target")
    stamp.add_argument("--note", help="这次审阅确认了什么")
    stamp.add_argument("--force", action="store_true", help="阻断项未清也盖章（不建议）")
    stamp.set_defaults(func=cmd_stamp)

    links = sub.add_parser("links", help="反查某个技能被哪些工作流引用")
    links.add_argument("skill", nargs="?")
    links.set_defaults(func=cmd_links)

    hide = sub.add_parser("hide", help="对某个宿主隐藏技能（默认只打印命令）")
    hide.add_argument("skill")
    hide.add_argument("--agent", default="codex")
    hide.add_argument("--apply", action="store_true", help="执行 magpie 命令")
    hide.set_defaults(func=cmd_hide)

    unhide = sub.add_parser("unhide", help="恢复显示")
    unhide.add_argument("skill")
    unhide.add_argument("--agent", default="codex")
    unhide.add_argument("--apply", action="store_true")
    unhide.set_defaults(func=cmd_unhide)

    validate = sub.add_parser("validate", help="用 oil-skill-creator 的校验器检查核心结构")
    validate.add_argument("target", help="工作流名或路径")
    validate.add_argument("--strict", action="store_true", help="把核心内容中的警告也视为失败")
    validate.add_argument("--universal", action="store_true", help="额外检查宿主品牌与宿主耦合，并包含扩展资源")
    validate.add_argument("--full", action="store_true", help="检查内置副本和扩展资源的全部诊断")
    validate.add_argument("--public", action="store_true", help="检查公开 README")
    validate.add_argument("--json", action="store_true", help="输出 JSON")
    validate.set_defaults(func=cmd_validate)

    snapshot = sub.add_parser("snapshot", help="改工作流或技能前留一份不再修改的旧版快照")
    snapshot.add_argument("target", help="工作流名、技能名或目录")
    snapshot.add_argument("--dry-run", action="store_true", help="只看计划，不写入")
    snapshot.set_defaults(func=cmd_snapshot)

    bump = sub.add_parser("bump", help="升工作流或技能的版本号（默认 patch，且只预览）")
    bump.add_argument("target", help="工作流名、技能名或目录")
    bump.add_argument(
        "level",
        nargs="?",
        default="patch",
        choices=["major", "minor", "patch"],
        help="默认 patch：每次 +0.0.1",
    )
    bump.add_argument("--write", action="store_true", help="写入 SKILL.md")
    bump.add_argument("--reason", help="这次改了什么；--write 时追加到 sources.json 的 history")
    bump.add_argument("--offline", action="store_true", help="升版时跳过上游自动查新")
    bump.set_defaults(func=cmd_bump)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    raw = list(sys.argv[1:] if argv is None else argv)
    if raw[:1] == ['--json'] and raw[1:2] in (['assets'], ['share']):
        raw = raw[1:] + (['--json'] if raw[1]=='share' else [])
    if raw[:1] == ['assets']:
        import wf_assets
        return wf_assets.main(raw[1:])
    if raw[:1] == ['share']:
        import wf_share
        return wf_share.main(raw[1:])
    if "--json" in raw[1:]:
        raw = ["--json"] + [arg for arg in raw if arg != "--json"]
    args = parser.parse_args(raw)
    if '--json' in raw:
        args.json = True
    try:
        return args.func(args)
    except SystemExit:
        raise
    except (ValueError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
