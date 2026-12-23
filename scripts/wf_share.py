#!/usr/bin/env python3
"""分享前的只读扫描与按白名单导出（只用标准库，不联网、不动历史）。

scan：只读遍历源目录当前文件，只报告类别、规则与位置，绝不输出命中的原文。
export：只把显式白名单里的普通文件复制到新的空目录；越界、敏感内容、链接、覆盖一律拒绝。

退出码：0 通过；1 命中或拒绝；2 跑不动。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import stat
import sys
from pathlib import Path


EXIT_OK = 0
EXIT_HIT = 1
EXIT_BROKEN = 2

CATEGORY_LABELS = {
    "private_path": "私人路径",
    "credential": "凭据",
    "private_repo": "需确认的仓库引用",
    "personal_config": "个人配置",
    "symlink": "符号链接",
    "env_binding": "环境绑定",
}
CATEGORY_ORDER = tuple(CATEGORY_LABELS)

SKIP_DIRS = {".git"}
MAX_LINE_CHARS = 65536

PLACEHOLDER_WORDS = (
    "example",
    "placeholder",
    "changeme",
    "your",
    "dummy",
    "redacted",
    "sample",
    "xxxx",
    "****",
)

# (类别, 规则名, 正则, 占位符过滤的捕获组)
CONTENT_RULES = (
    ("credential", "openai_style_key", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}"), None),
    ("credential", "aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b"), None),
    (
        "credential",
        "github_token",
        re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})"),
        None,
    ),
    ("credential", "slack_token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}"), None),
    ("credential", "google_api_key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"), None),
    ("credential", "private_key_block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), None),
    ("credential", "bearer_token", re.compile(r"\bBearer\s+([A-Za-z0-9._~+/=-]{20,})"), 1),
    (
        "credential",
        "url_userinfo",
        re.compile(r"[a-zA-Z][a-zA-Z0-9+.-]*://[^\s/:@\"']+:([^\s/@\"']+)@[^\s\"']+"),
        1,
    ),
    (
        "credential",
        "generic_secret_assignment",
        re.compile(
            r"\b(?:api[_-]?key|secret(?:[_-]?key)?|access[_-]?token|auth[_-]?token|token|password|passwd|pwd|access[_-]?key)"
            r"\b\s*[:=]\s*[\"']([A-Za-z0-9_\-./+=]{16,})[\"']",
            re.IGNORECASE,
        ),
        1,
    ),
    ("private_repo", "ssh_git_remote", re.compile(r"\bgit@[A-Za-z0-9._-]+:[A-Za-z0-9._~/-]+"), None),
    ("private_repo", "ssh_git_url", re.compile(r"\bssh://git@[A-Za-z0-9._-]+[^\s\"']*"), None),
    ("private_path", "windows_user_home", re.compile(r"\b[A-Za-z]:[\\/]+Users[\\/]+[^\\/\s\"'<>|]+", re.IGNORECASE), None),
    ("private_path", "macos_user_home", re.compile(r"/Users/[^/\s\"'<>]+/"), None),
    ("private_path", "linux_user_home", re.compile(r"/home/[^/\s\"'<>]+/"), None),
    (
        "env_binding",
        "windows_drive_path",
        re.compile(r"\b[A-Za-z]:[\\/](?!(?:Users|Documents and Settings)[\\/])[A-Za-z0-9_.\-]", re.IGNORECASE),
        None,
    ),
    ("env_binding", "unc_path", re.compile(r"(?<![\w:\\])\\\\[A-Za-z0-9_.-]+\\[A-Za-z0-9_.$-]+"), None),
    (
        "env_binding",
        "env_home_ref",
        re.compile(r"%USERPROFILE%|%APPDATA%|%LOCALAPPDATA%|\$\{HOME\}|\$HOME\b|(?<![\w])~[/\\]"),
        None,
    ),
    ("env_binding", "local_endpoint", re.compile(r"\b(?:localhost|127\.0\.0\.1):\d{2,5}\b"), None),
)

PERSONAL_DIRS = {
    'personal', 'drafts', '__pycache__',
    ".ssh",
    ".aws",
    ".gnupg",
    ".hanako-cn",
    ".claude",
    ".codex",
    ".config",
    ".agents",
    ".kube",
    ".docker",
}
PERSONAL_FILES = {
    ".env",
    ".netrc",
    ".npmrc",
    ".pypirc",
    ".gitconfig",
    ".git-credentials",
    ".bash_history",
    ".zsh_history",
    ".pgpass",
    ".my.cnf",
    "credentials",
    "credentials.json",
    "secrets.json",
    "secrets.yaml",
    "secrets.yml",
    "id_rsa",
    "id_ed25519",
    "id_ecdsa",
    "id_dsa",
    "known_hosts",
    "authorized_keys",
    "settings.local.json",
    "sources.local.json",
}
DOTENV_SHAREABLE = {".env.example", ".env.sample", ".env.template"}
PERSONAL_SUFFIXES = (".pem", ".key", ".pfx", ".p12", ".kdbx", ".jks", ".ppk")


class ShareError(RuntimeError):
    """跑不动：参数或环境问题（退出码 2）。"""


class ShareRejected(ShareError):
    """策略拒绝：命中、越界、链接、覆盖、目标不合规（退出码 1）。"""


def _is_link(path: Path) -> bool:
    try:
        if path.is_symlink():
            return True
        isjunction = getattr(os.path, "isjunction", None)
        return bool(isjunction and isjunction(path))
    except OSError:
        return False


def _looks_placeholder(value: str) -> bool:
    lower = value.lower()
    if any(word in lower for word in PLACEHOLDER_WORDS):
        return True
    return len(set(lower)) <= 2


def path_findings(rel: str) -> list[tuple[str, str]]:
    """只看相对路径本身（不含内容）的类别命中。"""
    parts = rel.split("/")
    hits: list[tuple[str, str]] = []
    for part in parts[:-1]:
        if part.lower() in PERSONAL_DIRS:
            hits.append(("personal_config", "personal_dir"))
            break
    name = parts[-1]
    lower = name.lower()
    if lower == ".env" or (lower.startswith(".env.") and lower not in DOTENV_SHAREABLE):
        hits.append(("personal_config", "dotenv_file"))
    elif lower in PERSONAL_FILES:
        hits.append(("personal_config", "personal_file"))
    elif lower.endswith(PERSONAL_SUFFIXES):
        hits.append(("personal_config", "key_file"))
    elif ".local." in lower or lower.endswith(".local"):
        hits.append(("personal_config", "local_override"))
    return hits


def scan_lines(path: Path) -> list[tuple[int, str, str]]:
    """返回 (行号, 类别, 规则)；不返回任何命中原文。"""
    hits: list[tuple[int, str, str]] = []
    seen: set[tuple[str, str, int]] = set()
    with path.open("rb") as handle:
        for lineno, raw in enumerate(handle, 1):
            text = raw[: MAX_LINE_CHARS * 4].decode("utf-8", errors="replace")
            if len(text) > MAX_LINE_CHARS:
                text = text[:MAX_LINE_CHARS]
            for category, rule, regex, filter_group in CONTENT_RULES:
                for match in regex.finditer(text):
                    if filter_group is not None and _looks_placeholder(match.group(filter_group)):
                        continue
                    key = (category, rule, lineno)
                    if key not in seen:
                        seen.add(key)
                        hits.append((lineno, category, rule))
                    break
    return hits


def _finding(category: str, rule: str, rel: str, line: int) -> dict:
    return {
        "category": category,
        "label": CATEGORY_LABELS[category],
        "rule": rule,
        "path": rel,
        "line": line,
    }


def scan_file(path: Path, rel: str) -> list[dict]:
    findings = [_finding(category, rule, rel, 0) for category, rule in path_findings(rel)]
    if path.name == 'sources.json':
        try:
            data = json.loads(path.read_text(encoding='utf-8-sig'))
            for item in (data.get('sources') or []) + (data.get('system') or []):
                if item.get('private') or item.get('dependency') == 'private' or (item.get('source') or {}).get('private'):
                    findings.append(_finding('personal_config','private_dependency',rel,0))
                if item.get('config_status') == 'done' or 'installed' in (item.get('observed') or {}):
                    findings.append(_finding('env_binding','local_observation',rel,0))
        except (ValueError,AttributeError,TypeError):
            findings.append(_finding('env_binding','invalid_manifest',rel,0))
    for lineno, category, rule in scan_lines(path):
        findings.append(_finding(category, rule, rel, lineno))
    return findings


def _sort_findings(findings: list[dict]) -> list[dict]:
    order = {name: index for index, name in enumerate(CATEGORY_ORDER)}
    return sorted(findings, key=lambda item: (item["path"], item["line"], order.get(item["category"], 99), item["rule"]))


def scan_directory(source: str | os.PathLike) -> dict:
    """只读扫描源目录的当前文件；不写入、不跟随链接、不输出原文。"""
    source_path = Path(source)
    if _is_link(source_path):
        raise ShareError(f"源目录是链接：{source_path}")
    if not source_path.is_dir():
        raise ShareError(f"找不到源目录：{source_path}")

    findings: list[dict] = []
    inventory: list[dict] = []
    skipped: list[dict] = []

    def visit(directory: Path) -> None:
        try:
            with os.scandir(directory) as iterator:
                entries = sorted(iterator, key=lambda entry: entry.name)
        except OSError:
            skipped.append({"path": _rel(directory), "reason": "unreadable"})
            return
        for entry in entries:
            path = Path(entry.path)
            rel = _rel(path)
            if _is_link(path):
                findings.append(_finding("symlink", "symlink_entry", rel, 0))
                continue
            try:
                is_dir = entry.is_dir(follow_symlinks=False)
                is_file = entry.is_file(follow_symlinks=False)
            except OSError:
                skipped.append({"path": rel, "reason": "unreadable"})
                continue
            if is_dir:
                if entry.name in SKIP_DIRS:
                    skipped.append({"path": rel, "reason": "vcs_dir"})
                    continue
                visit(path)
                continue
            if not is_file:
                skipped.append({"path": rel, "reason": "non_regular"})
                continue
            file_findings = scan_file(path, rel)
            try:
                size = path.stat().st_size
            except OSError:
                size = 0
            findings.extend(file_findings)
            inventory.append({"path": rel, "bytes": size, "findings": len(file_findings)})

    def _rel(path: Path) -> str:
        try:
            return path.relative_to(source_path).as_posix()
        except ValueError:
            return path.name

    visit(source_path)
    findings = _sort_findings(findings)
    summary: dict[str, int] = {}
    for category in CATEGORY_ORDER:
        count = sum(1 for item in findings if item["category"] == category)
        if count:
            summary[category] = count
    return {
        "ok": not findings,
        "source": str(source_path),
        "files": inventory,
        "findings": findings,
        "summary": summary,
        "skipped": skipped,
    }


def normalize_entry(entry: str) -> str:
    """校验白名单条目：只接受源目录内相对 POSIX 路径。"""
    if not isinstance(entry, str) or not entry.strip():
        raise ShareRejected("白名单条目为空")
    if "\x00" in entry or "\r" in entry or "\n" in entry:
        raise ShareRejected("白名单条目含控制字符")
    if "\\" in entry:
        raise ShareRejected(f"{entry}：请使用 / 分隔的相对路径")
    if entry.startswith("/") or re.match(r"^[A-Za-z]:", entry):
        raise ShareRejected(f"{entry}：不接受绝对路径")
    parts = entry.split("/")
    for part in parts:
        if part in ("", ".", ".."):
            raise ShareRejected(f"{entry}：路径越界或写法不合规")
        if ":" in part:
            raise ShareRejected(f"{entry}：路径段含冒号")
    if ".git" in (part.lower() for part in parts):
        raise ShareRejected(f"{entry}：不接受 .git 路径")
    return "/".join(parts)


def _within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def resolve_source_file(source_root: Path, rel: str) -> Path:
    current = source_root
    for part in rel.split("/"):
        current = current / part
        if _is_link(current):
            raise ShareRejected(f"{rel}：路径包含链接")
    if not current.exists():
        raise ShareRejected(f"{rel}：文件不存在")
    resolved = current.resolve()
    if not _within(resolved, source_root):
        raise ShareRejected(f"{rel}：越出源目录")
    try:
        mode = os.lstat(resolved).st_mode
    except OSError as exc:
        raise ShareError(f"{rel}：无法读取（{exc}）") from exc
    if not stat.S_ISREG(mode):
        raise ShareRejected(f"{rel}：不是普通文件")
    return resolved


def _check_dest(dest: Path, source_root: Path) -> None:
    if _is_link(dest):
        raise ShareRejected("目标目录是链接")
    dest_resolved = dest.resolve()
    if dest_resolved == source_root or _within(dest_resolved, source_root):
        raise ShareRejected("目标目录不能位于源目录内")
    if _within(source_root, dest_resolved):
        raise ShareRejected("目标目录不能包含源目录")
    if dest.exists():
        if not dest.is_dir():
            raise ShareRejected("目标路径已存在且不是目录")
        try:
            with os.scandir(dest) as iterator:
                if any(True for _ in iterator):
                    raise ShareRejected("目标目录非空，拒绝覆盖")
        except OSError as exc:
            raise ShareError(f"无法读取目标目录（{exc}）") from exc


def export_files(source: str | os.PathLike, dest: str | os.PathLike, files: list[str]) -> dict:
    """按显式白名单把普通文件复制到新的空目录；任一校验失败则不写入任何文件。"""
    source_path = Path(source)
    dest_path = Path(dest)
    if _is_link(source_path):
        raise ShareError(f"源目录是链接：{source_path}")
    if not source_path.is_dir():
        raise ShareError(f"找不到源目录：{source_path}")
    if not files:
        raise ShareRejected("需要至少一个 --file 白名单条目")
    source_root = source_path.resolve()
    _check_dest(dest_path, source_root)
    dest_resolved = dest_path.resolve()

    entries: list[str] = []
    issues: list[str] = []
    for raw in files:
        try:
            rel = normalize_entry(raw)
        except ShareRejected as exc:
            issues.append(str(exc))
            continue
        if rel not in entries:
            entries.append(rel)
    if issues:
        raise ShareRejected("；".join(issues))

    plan: list[tuple[str, Path, int]] = []
    for rel in entries:
        try:
            resolved = resolve_source_file(source_root, rel)
        except ShareRejected as exc:
            issues.append(str(exc))
            continue
        findings = scan_file(resolved, rel)
        if findings:
            labels = "、".join(sorted({f"{item['label']}({item['rule']})" for item in findings}))
            issues.append(f"{rel}：命中敏感内容 {labels}")
            continue
        plan.append((rel, resolved, resolved.stat().st_size))
    if issues:
        raise ShareRejected("；".join(issues))

    created_dest = not dest_path.exists()
    created_files: list[Path] = []
    try:
        if created_dest:
            dest_path.mkdir(parents=True)
        exported: list[dict] = []
        for rel, resolved, size in plan:
            target = dest_path / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            if not _within(target.parent.resolve(), dest_resolved):
                raise ShareRejected(f"{rel}：目标路径越界")
            if target.exists() or _is_link(target):
                raise ShareRejected(f"{rel}：目标已存在，拒绝覆盖")
            with resolved.open("rb") as reader, target.open("xb") as writer:
                created_files.append(target)
                while True:
                    chunk = reader.read(65536)
                    if not chunk:
                        break
                    writer.write(chunk)
            exported.append({"path": rel, "bytes": size})
        return {"ok": True, "source": str(source_path), "dest": str(dest_path), "exported": exported, "count": len(exported)}
    except OSError as exc:
        _cleanup(created_files, created_dest, dest_path)
        raise ShareError(f"导出失败：{exc}") from exc
    except ShareRejected:
        _cleanup(created_files, created_dest, dest_path)
        raise


def _cleanup(created_files: list[Path], created_dest: bool, dest_path: Path) -> None:
    for path in reversed(created_files):
        try:
            path.unlink()
        except OSError:
            pass
        parent = path.parent
        while parent != dest_path and _within(parent, dest_path):
            try:
                parent.rmdir()
            except OSError:
                break
            parent = parent.parent
    if created_dest:
        try:
            dest_path.rmdir()
        except OSError:
            pass


def _format_scan_text(result: dict) -> str:
    lines: list[str] = []
    for item in result["findings"]:
        where = f"{item['path']}:{item['line']}" if item["line"] else item["path"]
        lines.append(f"[{item['label']}] {where} ({item['category']}/{item['rule']})")
    total = len(result["findings"])
    counts = "，".join(f"{CATEGORY_LABELS[key]} {value}" for key, value in result["summary"].items()) or "无"
    lines.append(f"结论：{'未通过' if total else '通过'}（退出码 {EXIT_HIT if total else EXIT_OK}：文件 {len(result['files'])}，命中 {total}：{counts}）")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="wf_share", description="分享前的只读扫描与按白名单导出")
    sub = parser.add_subparsers(dest="command", required=True)

    scan = sub.add_parser("scan", help="只读扫描源目录，报告敏感类别与位置")
    scan.add_argument("source")
    scan.add_argument("--json", action="store_true")

    export = sub.add_parser("export", help="按显式白名单导出到新的空目录")
    export.add_argument("source")
    export.add_argument("dest")
    export.add_argument("--file", dest="files", action="append", default=[], metavar="REL", help="白名单文件（相对源目录，可重复）")
    export.add_argument("--json", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    args = parser.parse_args(raw)
    want_json = bool(getattr(args, "json", False))
    try:
        if args.command == "scan":
            result = scan_directory(args.source)
            if want_json:
                print(json.dumps(result, ensure_ascii=False, indent=2))
            else:
                print(_format_scan_text(result))
            return EXIT_OK if result["ok"] else EXIT_HIT
        result = export_files(args.source, args.dest, args.files)
        if want_json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            for item in result["exported"]:
                print(f"已导出：{item['path']} ({item['bytes']} B)")
            print(f"结论：通过（退出码 {EXIT_OK}：导出 {result['count']} 个文件到 {result['dest']}）")
        return EXIT_OK
    except ShareRejected as exc:
        if want_json:
            print(json.dumps({"ok": False, "rejected": str(exc)}, ensure_ascii=False, indent=2))
        else:
            print(f"结论：拒绝（退出码 {EXIT_HIT}：{exc}）", file=sys.stderr)
        return EXIT_HIT
    except ShareError as exc:
        if want_json:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        else:
            print(f"结论：跑不动（退出码 {EXIT_BROKEN}：{exc}）", file=sys.stderr)
        return EXIT_BROKEN


if __name__ == "__main__":
    raise SystemExit(main())
