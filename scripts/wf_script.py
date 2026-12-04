#!/usr/bin/env python3
"""为工作流生成脚本骨架、登记来源并检查脚本契约。"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path


NAME_RE = re.compile(r"^[a-z][a-z0-9_]{1,63}$")
KINDS = ("detector", "helper", "adapter")
LANGS = ("python", "powershell", "node")


class ScriptError(RuntimeError):
    pass


def today() -> str:
    return date.today().isoformat()


def read_sources(root: Path) -> dict:
    path = root / "sources.json"
    if not path.is_file():
        raise ScriptError(f"找不到 sources.json：{root}")
    return json.loads(path.read_text(encoding="utf-8"))


def write_sources(root: Path, data: dict) -> None:
    (root / "sources.json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def ensure_name(name: str) -> None:
    if not NAME_RE.fullmatch(name):
        raise ScriptError("脚本名必须是 snake_case，例如 quick_check")


def relative_entry(lang: str, name: str, kind: str) -> str:
    suffix = {"python": ".py", "powershell": ".ps1", "node": ".mjs"}[lang]
    folder = "adapters" if kind == "adapter" else ""
    return f"scripts/{folder + '/' if folder else ''}{name}{suffix}"


def python_template(name: str, purpose: str, kind: str, ref: str | None) -> str:
    target = f"\n目标技能：{ref}\n" if ref else ""
    return f'''#!/usr/bin/env python3
"""{purpose}

预期：{target.strip() or "填写这个脚本要解决的问题"}
通过：退出码 0；命中问题：1；跑不动：2；疑似过时：3
最后验证：{today()}；用例：待补
"""

from __future__ import annotations

import argparse
import json
import sys


EXIT_OK = 0
EXIT_HIT = 1
EXIT_BROKEN = 2
EXIT_STALE = 3


def run(args) -> dict:
    raise NotImplementedError("填写具体步骤，返回可 JSON 序列化的结果")


def main() -> int:
    parser = argparse.ArgumentParser(description="{purpose}")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        result = run(args)
    except NotImplementedError as exc:
        print(f"结论：跑不动（退出码 {{EXIT_BROKEN}}：{{exc}}）", file=sys.stderr)
        return EXIT_BROKEN
    except Exception as exc:
        print(f"结论：跑不动（退出码 {{EXIT_BROKEN}}：{{exc}}）", file=sys.stderr)
        return EXIT_BROKEN
    if args.json:
        print(json.dumps({{"ok": True, **result}}, ensure_ascii=False, indent=2))
        return EXIT_OK
    print(result.get("message", "{name} 完成"))
    print(f"结论：通过（退出码 {{EXIT_OK}}：{{result.get('summary', '{name}')}}）")
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
'''


def powershell_template(name: str, purpose: str, kind: str, ref: str | None) -> str:
    target = f"\n# 目标技能：{ref}" if ref else ""
    return f'''# {purpose}
# 预期：{target.strip() or "填写这个脚本要解决的问题"}
# 通过：退出码 0；命中问题：1；跑不动：2；疑似过时：3
# 最后验证：{today()}；用例：待补

param(
    [switch]$Json
)

$ErrorActionPreference = 'Stop'

function Invoke-Check {{
    throw '填写具体步骤，返回可 JSON 序列化的结果'
}}

try {{
    $result = Invoke-Check
    if ($Json) {{
        $result | ConvertTo-Json -Depth 8
        exit 0
    }}
    Write-Output $result.message
    Write-Output "结论：通过（退出码 0：{name}）"
    exit 0
}}
catch {{
    Write-Error "结论：跑不动（退出码 2：$($_.Exception.Message)）"
    exit 2
}}
'''


def node_template(name: str, purpose: str, kind: str, ref: str | None) -> str:
    target = f"\n * 目标技能：{ref}" if ref else ""
    return f'''#!/usr/bin/env node
/**
 * {purpose}
 *{target}
 * 预期：填写这个脚本要解决的问题
 * 通过：退出码 0；命中问题：1；跑不动：2；疑似过时：3
 * 最后验证：{today()}；用例：待补
 */

function run() {{
  throw new Error('填写具体步骤，返回对象');
}}

try {{
  const result = run();
  if (process.argv.includes('--json')) {{
    process.stdout.write(JSON.stringify({{ ok: true, ...result }}, null, 2) + '\\n');
    process.exit(0);
  }}
  console.log(result.message || '{name} 完成');
  console.log(`结论：通过（退出码 0：${{result.summary || '{name}'}}）`);
}} catch (error) {{
  console.error(`结论：跑不动（退出码 2：${{error.message}}）`);
  process.exit(2);
}}
'''


def test_template(name: str, entry: str, lang: str) -> str:
    return ""


def create_script(
    root: Path,
    name: str,
    purpose: str,
    kind: str = "helper",
    lang: str = "python",
    ref: str | None = None,
) -> dict:
    ensure_name(name)
    if kind not in KINDS:
        raise ScriptError(f"kind 只能是：{', '.join(KINDS)}")
    if lang not in LANGS:
        raise ScriptError(f"lang 只能是：{', '.join(LANGS)}")
    data = read_sources(root)
    entry = relative_entry(lang, name, kind)
    path = root / entry
    if path.exists():
        raise ScriptError(f"脚本已存在：{entry}")
    path.parent.mkdir(parents=True, exist_ok=True)
    template = {"python": python_template, "powershell": powershell_template, "node": node_template}[lang]
    path.write_text(template(name, purpose, kind, ref), encoding="utf-8")
    test = ""
    scripts = data.setdefault("scripts", [])
    scripts.append(
        {
            "name": name,
            "purpose": purpose,
            "kind": kind,
            "lang": lang,
            "entry": entry,
            "test": test,
            "target": ref or "",
            "last_verified": today(),
        }
    )
    write_sources(root, data)
    return {"name": name, "entry": entry, "test": test, "kind": kind, "ref": ref or ""}


def attach_script(
    root: Path,
    skill: str,
    entry: str,
    purpose: str,
    kind: str = "helper",
) -> dict:
    data = read_sources(root)
    match = next((item for item in data.get("sources", []) if item.get("name") == skill), None)
    if not match:
        raise ScriptError(f"工作流没有登记引用 {skill}")
    source = match.get("source", {})
    skill_root = resolve_source_root(root, source)
    if skill_root is None or not skill_root.is_dir():
        raise ScriptError(f"找不到 {skill} 的实际目录")
    path = skill_root / entry
    if not path.is_file():
        raise ScriptError(f"{skill} 里没有 {entry}")
    text = path.read_text(encoding="utf-8", errors="replace")
    contract = "ok" if "结论：" in text and "退出码" in text else "pending"
    for item in data.get("scripts", []):
        if item.get("owner") == skill and item.get("entry") == entry:
            raise ScriptError(f"已经登记过：{skill}/{entry}")
    scripts = data.setdefault("scripts", [])
    scripts.append(
        {
            "name": Path(entry).stem.replace("-", "_"),
            "purpose": purpose,
            "kind": kind,
            "lang": "python" if entry.endswith(".py") else ("powershell" if entry.endswith(".ps1") else "node"),
            "entry": entry,
            "test": "",
            "target": skill,
            "owner": skill,
            "contract": contract,
            "last_verified": today(),
        }
    )
    write_sources(root, data)
    return {"name": Path(entry).stem, "entry": entry, "owner": skill, "contract": contract}


def resolve_source_root(workflow_root: Path, source: dict) -> Path | None:
    rel = source.get("rel")
    if not rel:
        return None
    if source.get("kind") == "plugin":
        return None
    root_name = source.get("root", "shared")
    candidates = {
        "shared": Path.home() / ".agents" / "skills",
        "codex": Path.home() / ".codex" / "skills",
        "claude": Path.home() / ".claude" / "skills",
        "library": Path.home() / ".config" / "magpie" / "library" / "skills",
    }
    base = candidates.get(root_name)
    if base is None:
        return None
    candidate = base / rel
    return candidate if candidate.is_dir() else None


def script_errors(root: Path, data: dict) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    registered = set()
    referenced = {item.get("name"): item for item in data.get("sources", [])}
    for item in data.get("scripts", []):
        name = item.get("name", "")
        entry = item.get("entry", "")
        owner = item.get("owner", "")
        if owner:
            match = referenced.get(owner)
            if not match:
                errors.append(f"{name}：owner {owner} 没有登记为依赖")
                continue
            if match.get("mode") == "bundle":
                skill_root = root / match.get("bundle", {}).get("dir", "")
                if not skill_root.is_dir():
                    errors.append(f"{name}：内置副本目录丢失")
                    continue
            else:
                skill_root = resolve_source_root(root, match.get("source", {}))
                if skill_root is None:
                    errors.append(f"{name}：找不到 {owner} 的实际目录")
                    continue
            path = skill_root / entry
            label = f"{owner}/{entry}"
        else:
            registered.add(entry)
            path = root / entry
            label = entry
        if not path.is_file():
            errors.append(f"{name}：脚本文件不存在（{label}）")
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if item.get("contract") == "legacy":
            if re.search(r"(sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})", text):
                errors.append(f"{name}：疑似包含明文密钥")
            continue
        contract_issues = []
        if "结论：" not in text or "退出码" not in text:
            contract_issues.append(f"{name}：缺少「结论 + 退出码」输出契约")
        if "json" not in text.lower():
            contract_issues.append(f"{name}：缺少 --json / -Json 机器输出")
        if owner:
            warnings.extend(contract_issues)
        else:
            errors.extend(contract_issues)
        if re.search(r"(sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})", text):
            errors.append(f"{name}：疑似包含明文密钥")
        if item.get("kind") == "adapter" and not item.get("target"):
            errors.append(f"{name}：adapter 需要登记 target")
        test = item.get("test", "")
        if test and not (root / test).is_file():
            warnings.append(f"{name}：登记的测试不存在（{test}）")
    scripts_dir = root / "scripts"
    if scripts_dir.is_dir():
        for path in scripts_dir.rglob("*"):
            if path.is_file() and path.suffix.lower() in {".py", ".ps1", ".mjs"}:
                rel = path.relative_to(root).as_posix()
                if rel not in registered and not is_package_module(path, scripts_dir):
                    warnings.append(f"未登记脚本：{rel}")
    return errors, warnings


def is_package_module(path: Path, scripts_dir: Path) -> bool:
    """scripts/ 顶层是入口；带 __init__.py 的子目录视为内部包。"""
    parent = path.parent
    while parent != scripts_dir:
        if (parent / "__init__.py").is_file():
            return True
        parent = parent.parent
    return False


def main() -> int:
    parser = argparse.ArgumentParser(description="工作流脚本骨架与契约检查")
    sub = parser.add_subparsers(dest="command", required=True)

    new = sub.add_parser("new")
    new.add_argument("root")
    new.add_argument("--name", required=True)
    new.add_argument("--purpose", required=True)
    new.add_argument("--kind", choices=KINDS, default="helper")
    new.add_argument("--lang", choices=LANGS, default="python")
    new.add_argument("--ref", help="引用的技能名；adapter 建议填写")
    new.add_argument("--json", action="store_true")

    attach = sub.add_parser("attach")
    attach.add_argument("root")
    attach.add_argument("--skill", required=True, help="已登记的引用技能名")
    attach.add_argument("--entry", required=True, help="相对该技能目录的脚本路径")
    attach.add_argument("--purpose", required=True)
    attach.add_argument("--kind", choices=KINDS, default="helper")
    attach.add_argument("--json", action="store_true")

    check = sub.add_parser("check")
    check.add_argument("root")
    check.add_argument("--json", action="store_true")

    listing = sub.add_parser("list")
    listing.add_argument("root")
    listing.add_argument("--json", action="store_true")

    args = parser.parse_args()
    try:
        root = Path(args.root).resolve()
        if args.command == "new":
            result = create_script(root, args.name, args.purpose, args.kind, args.lang, args.ref)
            if args.json:
                print(json.dumps(result, ensure_ascii=False, indent=2))
            else:
                print(f"已创建：{result['entry']}")
                if result["test"]:
                    print(f"测试：{result['test']}")
            return 0
        if args.command == "attach":
            result = attach_script(root, args.skill, args.entry, args.purpose, args.kind)
            if args.json:
                print(json.dumps(result, ensure_ascii=False, indent=2))
            else:
                print(f"已登记：{result['owner']}/{result['entry']}")
            return 0
        data = read_sources(root)
        if args.command == "list":
            rows = data.get("scripts", [])
            if args.json:
                print(json.dumps(rows, ensure_ascii=False, indent=2))
            else:
                for item in rows:
                    print(f"- {item['name']} [{item['kind']}] {item['entry']}")
            return 0
        errors, warnings = script_errors(root, data)
        if args.json:
            print(json.dumps({"errors": errors, "warnings": warnings}, ensure_ascii=False, indent=2))
            return 1 if errors else 0
        for item in errors:
            print(f"[错误] {item}")
        for item in warnings:
            print(f"[注意] {item}")
        print(f"结论：{'未通过' if errors else '通过'}（退出码 {1 if errors else 0}：错误 {len(errors)}，警告 {len(warnings)}）")
        return 1 if errors else 0
    except ScriptError as exc:
        print(f"结论：跑不动（退出码 2：{exc}）", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
