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
WORKFLOW_SCHEMA = 2
REQUIRED_STAGE_KEYS = ("name", "what", "skill", "output", "receive", "steps", "deliver", "criteria", "stop")
REQUIRED_CONSTRAINT_KEYS = ("id", "title", "trigger", "must", "on_violation", "enforcement", "evidence")
DEFAULT_CONSTRAINTS = [
    {
        "id": "C1",
        "title": "停点不可跳过",
        "trigger": "用户没确认，或当前阶段写明必须停",
        "must": "先停下说明影响，得到明确同意再继续",
        "on_violation": "停止当前动作并回到停点",
        "enforcement": "按 playbook 的停点逐步确认",
        "evidence": "用户确认记录与未执行的动作清单",
    },
    {
        "id": "C2",
        "title": "事实与证据",
        "trigger": "报告完成、能力、测试或外部状态",
        "must": "以真实命令、文件、截图或回读为证据；没验证就写「未验证」",
        "on_violation": "撤回结论并补证据或改成未验证",
        "enforcement": "收口时逐条核对判据",
        "evidence": "命令退出码、产物路径或回读结果",
    },
]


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
    if 'cases' in spec:
        from wf_review import case_errors
        errors.extend(case_errors(spec['cases']))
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
    for index, dependency in enumerate(spec.get("dependencies") or [], 1):
        name = str(dependency.get("name") or "").strip()
        if not name:
            errors.append(f"依赖 {index} 缺少 name")
            continue
        level = str(dependency.get("dependency") or "optional")
        if level not in {"core", "conditional", "optional", "host", "private"}:
            errors.append(f"依赖 {name} 的 dependency 需要是 core / conditional / optional / host / private")
        if not any(dependency.get(key) for key in ("repo", "url", "install", "private", "provider")):
            errors.append(
                f"依赖 {name} 缺少来源：写 repo / url / install，"
                "本机私有依赖就标 private: true。"
            )
    for index, item in enumerate(spec.get("system") or [], 1):
        name = str(item.get("name") or "").strip()
        if not name:
            errors.append(f"系统依赖 {index} 缺少 name")
            continue
        if not item.get("install") and not item.get("url"):
            errors.append(f"系统依赖 {name} 缺少 install 或 url")
        if not item.get("check"):
            errors.append(f"系统依赖 {name} 缺少 check")
    for index, item in enumerate(spec.get("non_goals") or [], 1):
        if not str(item).strip():
            errors.append(f"non_goals 第 {index} 项不能为空")

    for index, constraint in enumerate(spec.get("constraints") or [], 1):
        missing = [key for key in REQUIRED_CONSTRAINT_KEYS if not constraint.get(key)]
        if missing:
            errors.append(f"约束 {index} 缺少：{', '.join(missing)}")
        cid = str(constraint.get("id") or "")
        if cid and not re.fullmatch(r"C\d+", cid):
            errors.append(f"约束 {index} 的 id 需要写成 C1、C2 这种格式")
    ids = [str(item.get("id")) for item in spec.get("constraints") or [] if item.get("id")]
    if len(ids) != len(set(ids)):
        errors.append("约束 id 不能重复")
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
            "\n".join(as_list(spec.get("non_goals"))),
            "\n".join(as_list(spec.get("glossary"))),
            json.dumps(spec.get("extra_files") or {}, ensure_ascii=False),
            json.dumps(spec.get("constraints") or [], ensure_ascii=False),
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
    non_goals = as_list(spec.get("non_goals"))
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
    if non_goals:
        lines.extend(["", "## 本期不做", ""])
        lines.extend(f"- {item}" for item in non_goals)
    lines.extend(
        [
            "",
            "## 开工",
            "",
            "直接调用按原始需求开始。收到上游交接时复用已确认的有效信息，只复查冲突与缺口，保留本流程的验收与授权要求。",
            "",
            "- 第一次用：有 `scripts/check_deps.py` 就跑 `py -3 scripts/check_deps.py --bootstrap`；缺的按提示安装。",
            "- 以后：不主动全量检查；某一步真正用到依赖却发现没有时，跑 `py -3 scripts/check_deps.py --need 依赖名`。",
            "- 没有 `scripts/check_deps.py` 时，按 [environment.md](references/environment.md) 手动安装。",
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
    constraints = spec.get("constraints") or DEFAULT_CONSTRAINTS
    lines.extend(["", "## 重点强调与约束", ""])
    for item in constraints[:5]:
        lines.append(
            f"- {item['id']} {item['title']}：{item['trigger']}；违反时{item['on_violation']}。"
        )
    if len(constraints) > 5:
        lines.append(f"- 其余 {len(constraints) - 5} 条见 [constraints.md](references/constraints.md)。")
    else:
        lines.append("- 完整字段与执行证据见 [constraints.md](references/constraints.md)。")
    lines.extend(["", "## 习惯与红线", ""])
    lines.extend(f"- {item}" for item in redlines)
    lines.extend(
        [
            "",
            "## 我的习惯与边界",
            "",
            "见 [habits.md](references/habits.md)。",
            "",
            "## 文件治理",
            "",
            "项目文件按「源文件 / `docs/` / `work/` / `outputs/` / `_temp/`」五区放；项目 `AGENTS.md` 有约定时以它为准。版本变化写 `CHANGELOG.md`，任务摘要写 `docs/开发日志.md`，关键取舍写 `docs/决策.md`；清理只动可重建文件并保留回收路径。细则见 wf-maker 技能的 file-governance 文档。",
            "",
            "## 维护与治理",
            "",
            "- 版本：每个维护批次只 +0.0.1，补丁号满 100 进次版本；用 `wf.py bump` 记录，只是调用本工作流做事、只读检查、刷新依赖基线都不升版。",
            "- 体检：每月 `audit`；每季度或每用 10 次跑 `usability` 并做三场试用；schema 落后或连续两次补同一处时按 wf-maker 的 `lifecycle.md` 翻新。",
            "- 记录：改动原因写进 `sources.json` 的 `history`，不抄 diff。",
            "",
            "## 依赖与环境",
            "",
            "见 [environment.md](references/environment.md)，由 wf-maker 生成。第一次用先跑",
            "`py -3 scripts/check_deps.py --bootstrap`；以后按需，用到发现缺失再 `--need 依赖名`。",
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
    non_goals = as_list(spec.get("non_goals"))
    if non_goals:
        lines.extend(["## 本期不做", ""])
        lines.extend(f"- {item}" for item in non_goals)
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


def render_constraints(spec: dict) -> str:
    lines = [
        f"# {spec['title']} · 重点强调与约束",
        "",
        "只放必须执行、能验证的规则；偏好放 habits，安全底线放红线。",
        "",
    ]
    for item in spec.get("constraints") or DEFAULT_CONSTRAINTS:
        lines.extend(
            [
                f"## {item['id']} {item['title']}",
                f"- 来源：{item.get('source') or '用户强调'}",
                f"- 触发：{item['trigger']}",
                f"- 必须：{item['must']}",
                f"- 违反：{item['on_violation']}",
                f"- 执行：{item['enforcement']}",
                f"- 证据：{item['evidence']}",
                "",
            ]
        )
    return "\n".join(lines).rstrip() + "\n"


def render_readme(spec: dict) -> str:
    lines = [
        f"# {spec['name']}",
        "",
        str(spec.get("summary") or spec["title"]).strip(),
        "",
    ]
    non_goals = as_list(spec.get("non_goals"))
    if non_goals:
        lines.extend(["## 本期不做", ""])
        lines.extend(f"- {item}" for item in non_goals)
        lines.append("")
    lines.extend([
        "## 阶段",
        "",
    ])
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
        ]
    )
    lines.append("- `references/constraints.md`：用户强调与不可绕过的执行约束。")
    lines.extend(["- `sources.json`：依赖登记。", ""])
    return "\n".join(lines)


def write_spec(spec: dict, root: Path) -> Path:
    target = root / spec["name"]
    if target.exists():
        raise FactoryError(f"{target} 已存在，先换名字或手动处理。")
    (target / "references").mkdir(parents=True)
    (target / "SKILL.md").write_text(render_skill_md(spec), encoding="utf-8")
    (target / "references" / "playbook.md").write_text(render_playbook(spec), encoding="utf-8")
    (target / "references" / "habits.md").write_text(render_habits(spec), encoding="utf-8")
    (target / "references" / "constraints.md").write_text(
        render_constraints(spec), encoding="utf-8"
    )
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
        "schema": WORKFLOW_SCHEMA,
        "maker": "",
        "reviewed": "",
        "system": spec.get("system") or [],
        "sources": [],
    }
    for dependency in spec.get("dependencies") or []:
        item = {
            "name": dependency["name"],
            "mode": "inline" if dependency.get("provider") else "reference",
            "source": {
                key: dependency[key]
                for key in ("repo", "subpath", "url", "install", "version", "provider", "private")
                if dependency.get(key)
            },
            "recorded": today(),
            "uses": dependency.get("uses", ""),
            "dependency": dependency.get("dependency", "optional"),
        }
        if dependency.get("route_role"):
            item["route_role"] = dependency["route_role"]
        sources["sources"].append(item)
    (target / "sources.json").write_text(json.dumps(sources, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if 'cases' in spec:
        cases = [dict(kind=c['kind'], query=c['query'], expect=c['expect'], status='BLOCKED', evidence='') for c in spec['cases']]
        (target / 'evals').mkdir(exist_ok=True)
        (target / 'evals' / 'behavior.json').write_text(json.dumps(cases, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    for relative, content in (spec.get("extra_files") or {}).items():
        path = target / relative
        if not relative or Path(relative).drive or path.resolve() == target.resolve() or target.resolve() not in path.resolve().parents or path.exists():
            raise FactoryError(f'附加文件越界或与生成文件冲突：{relative}')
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
    try:
        from wf import emit_portable_checker, load_sources

        emit_portable_checker(target, load_sources(target))
    except Exception as exc:
        print(f"[注意] 独立检查器没生成：{exc}", file=sys.stderr)
    checks = []
    if not args.skip_checks:
        checks.append(("env", run_cmd([sys.executable, str(wf), "env", str(target)])))
        for dependency in spec.get("dependencies") or []:
            cmd = [sys.executable, str(wf), "link", str(target), dependency["name"], "--uses", dependency["uses"]]
            if dependency.get("provider"):
                cmd += ["--provider", dependency["provider"]]
            for flag, key in (
                ("--repo", "repo"),
                ("--subpath", "subpath"),
                ("--url", "url"),
                ("--install", "install"),
                ("--version", "version"),
            ):
                if dependency.get(key):
                    cmd += [flag, str(dependency[key])]
            if dependency.get("private"):
                cmd.append("--private")
            checks.append((f"link:{dependency['name']}", run_cmd(cmd)))
        checks.append(("check", run_cmd([sys.executable, str(wf), "check", str(target), "--strict"])))
        checks.append(("validate", run_cmd([sys.executable, str(wf), "validate", str(target)])))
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
