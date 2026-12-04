#!/usr/bin/env python3
"""wf.py - 工作流 Skill 的脚手架与维护工具。

只使用 Python 3 标准库，不联网。所有技能路径在运行时探测，
文件里不写入具体的用户目录。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

WF_PREFIX = "wf-"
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
    if root is None:
        return None
    rel = source.get("rel") or entry.get("rel") or entry.get("name", "")
    return root / rel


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


def refresh_env(wf_dir: Path, quiet: bool = False) -> dict:
    data = load_sources(wf_dir)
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
    source = entry.get("source", {})
    if source.get("kind") == "github":
        repo = source.get("repo", "")
        skill = entry.get("name", "")
        if not repo:
            return f"从 magpie 图库安装 {skill}"
        if source.get("subpath"):
            return f"npx skills add {repo} --skill {skill}"
        return f"npx skills add {repo}"
    if source.get("kind") == "folder":
        return f"来自本机目录 {source.get('dir', '')}"
    if source.get("kind") == "plugin":
        return f"安装插件 {source.get('provider', '')}"
    return "随本机技能目录同步（无上游仓库）"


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
        "## 技能依赖",
        "",
        "| 技能 | 版本 | 关系 | 来源 | 安装方式 |",
        "| --- | --- | --- | --- | --- |",
    ]
    if not data["sources"]:
        lines.append("| （尚未登记） | | | |")
    for entry in data["sources"]:
        source = entry.get("source", {})
        root = roots.get(source.get("root") or "")
        version = skill_version(root / source["rel"]) if root and source.get("rel") else ""
        label = source.get("kind", "")
        if source.get("kind") == "github":
            if source.get("repo"):
                label = f"GitHub {source['repo']}"
                if source.get("subpath"):
                    label += f" › {source['subpath']}"
            else:
                label = "magpie 库（未记录上游仓库）"
        elif source.get("kind") == "folder":
            label = f"本机目录 {source.get('dir', '')}"
        elif source.get("kind") == "plugin":
            label = f"插件 {source.get('provider', '')}"
        else:
            label = "本机目录"
        lines.append(
            "| {name} | {version} | {relation} | {source} | {install} |".format(
                name=entry.get("name", ""),
                version=version or "—",
                relation=RELATION_LABELS.get(entry.get("mode", ""), entry.get("mode", "")),
                source=label,
                install=install_command(entry),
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
            "| 依赖 | 用途 | 安装 / 检查 |",
            "| --- | --- | --- |",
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
            detail = "；".join(
                part
                for part in (
                    f"安装：{install}" if install else "",
                    f"检查：{check}" if check else "",
                )
                if part
            )
            lines.append(f"| {name} | {purpose} | {detail} |")
            plan.append(f"{name}: {install or check}")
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
        "1. 按上表逐项安装或确认技能已就位。",
        "2. 用 `wf.py check <工作流>` 核对每个技能的版本是否和登记时一致。",
        "3. 按「自定义配置」逐项确认；待配置的先问用户，不要替用户选。",
        "4. 凭据按「凭据与配置」一节自行准备，不要写进本目录。",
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
        "maker": "",
        "reviewed": "",
        "sources": [],
    }
    write_sources(target, data)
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

完整字段与执行证据见 [constraints.md](references/constraints.md)。

## 维护与治理

- 版本：同一维护批次收口 +0.0.1，用 `wf.py bump` 记录；只是调用本工作流做事、只读检查、刷新依赖基线都不升版。
- 体检：每月 `audit`；每季度或每用 10 次跑 `usability` 并做三场试用；schema 落后或连续两次补同一处时按 wf-maker 的 `lifecycle.md` 翻新。
- 记录：改动原因写进 `sources.json` 的 `history`，不抄 diff。

## 依赖与环境

见 [environment.md](references/environment.md)，由 wf-maker 生成。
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
先保留下面三条通用约束，再补本工作流自己的约束；同一要求被强调两次就新增一条。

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
    if args.provider:
        # 由插件提供、不在本机技能目录里的技能：只登记来源与用途，没有本地路径可对哈希。
        mode = "inline"
        source = {
            "kind": "plugin",
            "provider": args.provider,
            "label": f"插件 {args.provider}",
        }
        record = None
    else:
        record = need_skill(args.skill)
        mode = args.mode
        source = record_of(record)
    payload = {
        "name": args.skill,
        "mode": mode,
        "source": source,
        "recorded": today(),
        "uses": args.uses or "",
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
        data["config_status"] = args.status
    write_sources(wf_dir, data)
    refresh_env(wf_dir, quiet=True)
    print(f"已登记 {data['workflow']} 的自定义配置。")
    print(f"需要定:{data.get('config', '')}")
    print(f"记在:{data.get('config_where', '')}({data.get('config_status', 'needs-setup')})")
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
MAKER_ROOT = Path(__file__).resolve().parent.parent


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


def cmd_check(args) -> int:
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
        for entry in data["sources"]:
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
                notes.append(f"[问题] {name}：登记的位置找不到了，引用失效。")
                blocking += 1
                continue
            current, files = skill_digest(resolved)
            if current != entry.get("digest"):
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
        stage_notes, stage_gaps = check_stages(wf_dir)
        if args.strict:
            notes.extend(stage_notes)
            blocking += stage_gaps
        constraint_notes, constraint_blocking = check_constraints(wf_dir)
        notes.extend(constraint_notes)
        blocking += constraint_blocking
        notes.extend(check_sops(wf_dir))
        notes.extend(check_growth(wf_dir))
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


def check_payload(wf_dir: Path, strict: bool = False, agent: str = "codex") -> dict:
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
    payload = check_payload(wf_dir, strict, agent)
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
    write_sources(wf_dir, data)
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
    skill = read_text(wf_dir / "SKILL.md") or ""
    if "sops/index.md" not in skill and "SOP" not in skill:
        notes.append("[提示] SKILL.md 没提场景 SOP，SOP 多了会找不到入口。")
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
            print(f"{args.skill} 没有被任何工作流引用，可以安全地隐藏或删除。")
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
    extra = ["--bump", args.level]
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
    return code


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
    command = [sys.executable, str(validator), str(path), "--strict", "--weak-model", "--universal"]
    if args.json:
        command.append("--json")
    result = subprocess.run(command, capture_output=True, text=True)
    sys.stdout.write(result.stdout)
    sys.stderr.write(result.stderr)
    return result.returncode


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
    link.set_defaults(func=cmd_link)

    config = sub.add_parser("config", help="登记工作流级自定义配置")
    config.add_argument("workflow")
    config.add_argument("--needs", help="需要用户本人定什么")
    config.add_argument("--where", help="记在哪")
    config.add_argument("--status", choices=["needs-setup", "done"])
    config.add_argument("--clear", action="store_true", help="清除工作流级自定义配置")
    config.set_defaults(func=cmd_config)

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

    route = sub.add_parser("route", help="生成或更新全局 AGENTS.md 的技能路由段")
    route.add_argument("--write", help="写入指定的 AGENTS.md;省略则只打印")
    route.set_defaults(func=cmd_route)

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

    validate = sub.add_parser("validate", help="用 oil-skill-creator 的校验器检查")
    validate.add_argument("target", help="工作流名或路径")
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
    bump.set_defaults(func=cmd_bump)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    raw = list(sys.argv[1:] if argv is None else argv)
    if "--json" in raw[1:]:
        raw = ["--json"] + [arg for arg in raw if arg != "--json"]
    args = parser.parse_args(raw)
    try:
        return args.func(args)
    except SystemExit:
        raise
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
