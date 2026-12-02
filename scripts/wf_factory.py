#!/usr/bin/env python3
"""按 JSON 规格生成工作流 Skill，并自动跑结构检查。"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import date
from pathlib import Path


NAME_RE = re.compile(r"^wf-[a-z0-9][a-z0-9-]{1,62}$")
REQUIRED_STAGE_KEYS = ("name", "what", "skill", "output", "receive", "steps", "deliver", "criteria", "stop")


class FactoryError(RuntimeError):
    pass


def today() -> str:
    return date.today().isoformat()


def as_list(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    return [str(item) for item in value]


def render_description(spec: dict) -> str:
    explicit = str(spec.get("description") or "").strip()
    if explicit:
        return explicit
    triggers = "、".join(as_list(spec.get("triggers")))
    exclusions = "、".join(as_list(spec.get("exclusions")))
    summary = str(spec.get("summary") or spec.get("title") or "").strip().rstrip("。！？.!?")
    return f"当用户要{triggers}时使用：{summary}；不用于{exclusions}。"


def validate_spec(spec: dict) -> list[str]:
    errors: list[str] = []
    name = str(spec.get("name") or "")
    if not NAME_RE.fullmatch(name):
        errors.append("name 必须是小写 kebab-case 的 wf- 名称")
    if not str(spec.get("title") or "").strip():
        errors.append("缺少 title")
    stages = spec.get("stages") or []
    if not 5 <= len(stages) <= 9:
        errors.append("stages 需要 5–9 个阶段")
    for index, stage in enumerate(stages, 1):
        missing = [key for key in REQUIRED_STAGE_KEYS if not stage.get(key)]
        if missing:
            errors.append(f"阶段 {index} 缺少：{', '.join(missing)}")
    for index, script in enumerate(spec.get("scripts") or [], 1):
        if not script.get("name"):
            errors.append(f"脚本 {index} 缺少 name")
        if not script.get("purpose"):
            errors.append(f"脚本 {index} 缺少 purpose")
    description = render_description(spec)
    if "使用" not in description and "触发" not in description:
        errors.append("description 需要说明何时触发（含「使用」或「触发」）")
    if "不用于" not in description and "不要" not in description:
        errors.append("description 需要说明何时不要触发（含「不用于」或「不要」）")
    blob = "\n".join(
        [
            description,
            str(spec.get("summary") or ""),
            "\n".join(as_list(spec.get("redlines"))),
            "\n".join(as_list(spec.get("glossary"))),
            json.dumps(spec.get("extra_files") or {}, ensure_ascii=False),
        ]
    )
    if "TODO" in blob:
        errors.append("规格里仍有 TODO 占位符")
    if re.search(r"[~$]/?\.(?:codex|claude|cursor)/", blob, re.I):
        errors.append("通用文档不要写宿主专用路径（如 ~/.codex/）")
    return errors


def render_skill_md(spec: dict) -> str:
    name = spec["name"]
    title = spec["title"]
    description = render_description(spec).replace('"', '\\"')
    triggers = as_list(spec.get("triggers"))
    exclusions = as_list(spec.get("exclusions"))
    stages = spec["stages"]
    redlines = as_list(spec.get("redlines"))
    references = dict(spec.get("references") or {})
    for relative in (spec.get("extra_files") or {}):
        normalized = relative.replace("\\", "/")
        if normalized.startswith("references/") and normalized.endswith(".md"):
            ref_name = normalized[len("references/") :]
            if ref_name not in {"playbook.md", "habits.md", "environment.md"}:
                references.setdefault(ref_name, Path(ref_name).stem)
    lines = [
        "---",
        f"name: {name}",
        f'description: "{description}"',
        "metadata:",
        '  version: "0.1.0"',
        "---",
        "",
        f"# {title}",
        "",
        str(spec.get("summary") or "").strip(),
        "",
        "## 什么时候用",
        "",
    ]
    lines.extend(f"- {item}" for item in triggers)
    lines.extend(["", "不整段走这里：", ""])
    lines.extend(f"- {item}" for item in exclusions)
    lines.extend(
        [
            "",
            "## 阶段",
            "",
            "| 阶段 | 做什么 | 用哪个技能 | 产出 |",
            "| --- | --- | --- | --- |",
        ]
    )
    for stage in stages:
        lines.append(f"| {stage['name']} | {stage['what']} | {stage['skill']} | {stage['output']} |")
    lines.extend(["", "## 停点", ""])
    stop_lines = [f"- {stage['name']}：{stage['stop']}" for stage in stages if stage["stop"] != "无"]
    lines.extend(stop_lines or ["- 无额外停点。"])
    lines.extend(["", "## 习惯与红线", ""])
    lines.extend(f"- {item}" for item in redlines)
    lines.extend(
        [
            "",
            "## 我的习惯与边界",
            "",
            "见 [habits.md](references/habits.md)。",
            "",
            "## 依赖与环境",
            "",
            "见 [environment.md](references/environment.md)，由 wf-maker 生成。",
            "",
            "## 详细步骤",
            "",
            "具体命令、判据、失败处理和停点见 [playbook.md](references/playbook.md)。",
        ]
    )
    if references:
        lines.extend(["", "## 资源导航", ""])
        for filename, label in references.items():
            lines.append(f"- [{label}](references/{filename})")
    lines.append("")
    return "\n".join(lines)


def render_playbook(spec: dict) -> str:
    lines = [f"# {spec['title']} · 详细步骤", ""]
    glossary = as_list(spec.get("glossary"))
    if glossary:
        lines.extend(["## 名词速查", ""])
        lines.extend(f"- {item}" for item in glossary)
        lines.append("")
    for stage in spec["stages"]:
        lines.extend([f"## {stage['name']}", "", f"目标是{stage['what']}", ""])
        lines.append(f"- 接手：{stage['receive']}")
        lines.append("- 步骤：")
        steps = as_list(stage["steps"])
        for index, step in enumerate(steps, 1):
            lines.append(f"  {index}. {step}")
        lines.extend(
            [
                f"- 交出：{stage['deliver']}",
                f"- 判据：{stage['criteria']}",
                f"- 停点：{stage['stop']}",
                "",
            ]
        )
    return "\n".join(lines).rstrip() + "\n"


def render_habits(spec: dict) -> str:
    lines = [f"# {spec['title']} · 习惯与注意事项", ""]
    defaults = as_list(spec.get("defaults"))
    if defaults:
        lines.extend(["## 默认值", ""])
        lines.extend(f"- {item}" for item in defaults)
        lines.append("")
    lines.extend(["## 红线", ""])
    lines.extend(f"- {item}" for item in as_list(spec.get("redlines")))
    lines.append("")
    return "\n".join(lines)


def render_readme(spec: dict) -> str:
    lines = [
        f"# {spec['name']}",
        "",
        str(spec.get("summary") or spec["title"]).strip(),
        "",
        "## 阶段",
        "",
    ]
    for stage in spec["stages"]:
        lines.append(f"- {stage['name']}：{stage['deliver']}")
    lines.extend(
        [
            "",
            "## 文件",
            "",
            "- `SKILL.md`：触发、阶段和停点。",
            "- `references/playbook.md`：每阶段的接手、步骤、交出、判据、停点。",
            "- `references/habits.md`：默认值与红线。",
            "- `sources.json`：依赖登记。",
            "",
        ]
    )
    return "\n".join(lines)


def write_spec(spec: dict, root: Path) -> Path:
    target = root / spec["name"]
    if target.exists():
        raise FactoryError(f"{target} 已存在，先换名字或手动处理。")
    (target / "references").mkdir(parents=True)
    (target / "SKILL.md").write_text(render_skill_md(spec), encoding="utf-8")
    (target / "references" / "playbook.md").write_text(render_playbook(spec), encoding="utf-8")
    (target / "references" / "habits.md").write_text(render_habits(spec), encoding="utf-8")
    (target / "references" / "environment.md").write_text(
        f"# {spec['title']} 环境清单\n\n由 wf-maker 生成或刷新。\n",
        encoding="utf-8",
    )
    (target / "README.md").write_text(render_readme(spec), encoding="utf-8")
    sources = {
        "workflow": spec["name"],
        "title": spec["title"],
        "route": spec.get("route", ""),
        "status": "draft",
        "created": today(),
        "updated": today(),
        "sources": [],
    }
    (target / "sources.json").write_text(json.dumps(sources, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for relative, content in (spec.get("extra_files") or {}).items():
        path = target / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(str(content).rstrip() + "\n", encoding="utf-8")
    return target


def run_cmd(cmd: list[str]) -> tuple[int, str, str]:
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return proc.returncode, proc.stdout.strip(), proc.stderr.strip()


def main() -> int:
    parser = argparse.ArgumentParser(description="按 JSON 规格生成工作流 Skill")
    parser.add_argument("--spec", required=True, help="规格 JSON 路径")
    parser.add_argument("--root", help="技能根目录；默认使用本机 shared 技能目录")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--skip-checks", action="store_true")
    parser.add_argument("--route-write", help="生成后写入指定 AGENTS.md 的路由段")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    spec_path = Path(args.spec).resolve()
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    errors = validate_spec(spec)
    if errors:
        print("规格不通过：", file=sys.stderr)
        for error in errors:
            print(f"- {error}", file=sys.stderr)
        return 1
    root = Path(args.root) if args.root else Path.home() / ".agents" / "skills"
    if args.dry_run:
        result = {
            "dry_run": True,
            "target": str(root / spec["name"]),
            "stages": len(spec["stages"]),
            "extra_files": sorted((spec.get("extra_files") or {}).keys()),
        }
        print(json.dumps(result, ensure_ascii=False, indent=2) if args.json else result)
        return 0
    target = write_spec(spec, root)
    wf = Path(__file__).with_name("wf.py")
    from wf_script import create_script

    created_scripts = []
    for script in spec.get("scripts") or []:
        created_scripts.append(
            create_script(
                target,
                script["name"],
                script["purpose"],
                script.get("kind", "helper"),
                script.get("lang", "python"),
                script.get("ref"),
            )
        )
    checks = []
    if not args.skip_checks:
        checks.append(("env", run_cmd([sys.executable, str(wf), "env", spec["name"]])))
        for dependency in spec.get("dependencies") or []:
            cmd = [sys.executable, str(wf), "link", spec["name"], dependency["name"], "--uses", dependency["uses"]]
            if dependency.get("provider"):
                cmd += ["--provider", dependency["provider"]]
            checks.append((f"link:{dependency['name']}", run_cmd(cmd)))
        checks.append(("check", run_cmd([sys.executable, str(wf), "check", spec["name"], "--strict"])))
        checks.append(("validate", run_cmd([sys.executable, str(wf), "validate", spec["name"]])))
    if args.route_write:
        checks.append(("route", run_cmd([sys.executable, str(wf), "route", "--write", args.route_write])))
    failed = [name for name, (code, _, _) in checks if code != 0]
    payload = {
        "target": str(target),
        "files": sorted(str(path.relative_to(target)) for path in target.rglob("*") if path.is_file()),
        "scripts": created_scripts,
        "checks": {name: {"code": code, "stdout": out, "stderr": err} for name, (code, out, err) in checks},
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"已生成：{target}")
        for path in payload["files"]:
            print(f"- {path}")
        for name, (code, out, err) in checks:
            state = "通过" if code == 0 else "未通过"
            print(f"{name}: {state}")
            if code != 0 and (out or err):
                print((out or err)[:500])
    if not args.json:
        print(f"结论：{'通过' if not failed else '未通过'}（退出码 {0 if not failed else 1}：检查 {len(checks)} 项，失败 {len(failed)} 项）")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
