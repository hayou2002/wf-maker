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


STAGE_NOTES = {
    'tools': '专业工具', 'references': '参考资料', 'acceptance': '交接验收',
    'fallback': '缺依赖时', 'revalidate': '失效后重验',
}
EXITS = {'END': '结束', 'STOP': '停止并报告'}


def route_errors(stages, spec):
    errors, required = [], set()
    names = [s['name'] for s in stages]
    explicit = any(s.get('routes') for s in stages)
    if explicit and (len(set(names)) != len(names) or set(names) & EXITS.keys()):
        errors.append('显式路由的阶段名须唯一，且不能用 END 或 STOP')
    # 反向遍历，只有能抵达出口的环才允许重试。
    parents = {name: [] for name in [*names, *EXITS]}
    for i, stage in enumerate(stages):
        name = names[i]
        for key in STAGE_NOTES:
            if key in stage:
                required.add('failure' if key in ('fallback', 'revalidate') else 'handoff')
                value = stage[key]
                items = value if isinstance(value, list) else [value]
                if not items or not all(isinstance(v, str) and v.strip() for v in items):
                    errors.append(f'{name} 的 {key} 需要非空文本或文本数组')
        routes = stage.get('routes', [])
        if not isinstance(routes, list):
            errors.append(f'{name} 的 routes 需要数组')
            continue
        if not routes:
            parents[names[i + 1] if i + 1 < len(names) else 'END'].append(name)
        for j, route in enumerate(routes):
            label = f'{name} routes[{j}]'
            if not isinstance(route, dict) or not isinstance(route.get('when'), str) or not route['when'].strip():
                errors.append(f'{label} 缺少条件 when')
                continue
            keys = route.keys() & {'to', 'return_to'}
            if len(keys) != 1:
                errors.append(f'{label} 只可指定 to 或 return_to 之一')
                continue
            target = route[keys.pop()]
            if not isinstance(target, str) or target not in parents or ('return_to' in route and target in EXITS):
                errors.append(f'{label} 目标无效：{target}')
                continue
            parents[target].append(name)
            if target not in EXITS:
                required.add('handoff')
            if target == 'STOP':
                required.add('failure')
    if explicit and not errors:
        pending = list(EXITS)
        while pending:
            node = pending.pop()
            pending.extend(parents.pop(node, []))
        if parents:
            errors.append('无出口循环或通往该循环的阶段：' + '、'.join(parents))
    if required or 'cases' in spec:
        from wf_review import case_errors
        errors.extend(case_errors(spec.get('cases'), required=required))
    return errors


def recipe(spec):
    """Dry run and real builds use the same public manifest."""
    import wf_ready
    data = dict(workflow=spec.get('name'), recipe=1, core_routes=spec.get('core_routes', []),
                system=spec.get('system') or [], sources=[])
    for d in spec.get('dependencies') or []:
        name = str(d.get('name') or '').strip()
        if not name or d.get('dependency') not in wf_ready.LEVELS or d.get('private'):
            raise ValueError('请明确公共依赖名称和等级 core / conditional / optional '+name)
        source = {k:d[k] for k in ('repo','subpath','url','install','version','provider') if d.get(k)}
        source.update(kind='plugin' if d.get('provider') else 'github' if d.get('repo') else 'url', root='shared', rel=name)
        item = dict(name=name, mode='inline' if d.get('provider') else 'reference', source=source,
                    recorded=today(), uses=d.get('uses',''))
        for key in (*wf_ready.FIELDS,'config'):
            if d.get(key):
                item[key] = d[key]
        normalized = wf_ready.normalize(item)
        item.update(provider_type=normalized['provider_type'],version_policy=normalized['version_policy'])
        if item['version_policy']=='latest':
            source.pop('version',None)
        data['sources'].append(item)
    return data


def validate_spec(spec: dict) -> list[str]:
    errors: list[str] = []
    name = str(spec.get("name") or "")
    if not NAME_RE.fullmatch(name):
        errors.append("name 必须是小写 kebab-case 的 wf- 名称")
    if not str(spec.get("title") or "").strip():
        errors.append("缺少 title")
    stages = spec.get("stages") or []
    if not isinstance(stages, list) or not stages:
        return errors + ['stages 需要至少一个阶段']
    for index, stage in enumerate(stages, 1):
        if not isinstance(stage, dict) or not isinstance(stage.get('name'), str) or not stage['name'].strip():
            return errors + [f'阶段 {index} 缺少有效 name']
        missing = [key for key in REQUIRED_STAGE_KEYS if not stage.get(key)]
        if missing:
            errors.append(f"阶段 {index} 缺少：{', '.join(missing)}")
    errors.extend(route_errors(stages, spec))
    for index, script in enumerate(spec.get("scripts") or [], 1):
        if not script.get("name"):
            errors.append(f"脚本 {index} 缺少 name")
        if not script.get("purpose"):
            errors.append(f"脚本 {index} 缺少 purpose")
    import wf_ready
    try:
        manifest = recipe(spec)
        errors.extend(wf_ready.audit(manifest))
        for item in manifest['sources']:
            src = item['source']
            if not any(src.get(k) for k in ('repo','url','install','provider')):
                errors.append(f"依赖 {item['name']} 缺少来源，宿主能力填 provider")
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        errors.append(f'依赖登记无效 {exc}')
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
            "- 首次按 [环境配方](references/environment.md) 运行 `py -3 scripts/check_deps.py --bootstrap`。完整初始化加 `--full`。按配方实测并登记证据，核心未通过时说明可用范围。",
            "- 核心技能安装后按步骤调用。涉及关联工作流时，交接目标、证据和授权范围，按环境配方约定的位置返回。复用有效结果，避免反向重复派单。",
            "- 命中条件分支时运行 `py -3 scripts/check_deps.py --need 依赖名`。更新后用 `--status` 复查失效项。",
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
    if any(s.get('routes') for s in stages):
        lines.extend(['', '有条件交接的阶段按 [详细步骤](references/playbook.md) 首个匹配项走，无匹配则暂停核实。其余阶段按表顺序执行。'])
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
            ]
        )
        for key, label in STAGE_NOTES.items():
            if key in stage:
                lines.append(f"- {label}：{'；'.join(as_list(stage[key]))}")
        for route in stage.get('routes', []):
            target = route.get('to', route.get('return_to'))
            action = '返回' if 'return_to' in route else '交给'
            lines.append(f"- 若{route['when']} → {EXITS.get(target, action + target)}")
        lines.append('')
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
    sources = dict(recipe(spec), title=spec['title'], route=spec.get('route', ''), status='draft',
                   created=today(), updated=today(), schema=WORKFLOW_SCHEMA, maker='', reviewed='')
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
    if len(spec['stages']) > 9:
        print('建议：阶段超过 9 个，可合并相近步骤或拆分工作流。', file=sys.stderr)
    if args.dry_run:
        result = {
            "dry_run": True,
            "target": str(root / spec["name"]),
            "stages": len(spec["stages"]),
            "extra_files": sorted((spec.get("extra_files") or {}).keys()),
        }
        print(json.dumps(result, ensure_ascii=False, indent=2) if args.json else result)
        return 0
    if args.route_write and args.skip_checks:
        parser.error('写入路由前须完成校验')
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
        from wf import emit_portable_checker, load_sources, refresh_env
        emit_portable_checker(target, load_sources(target))
        refresh_env(target, quiet=True)
    except Exception as exc:
        print(f"独立检查器生成失败：{exc}", file=sys.stderr)
        return 1
    checks = []
    if not args.skip_checks:
        # write_spec 已一次登记所有来源。此处只核对生成物，不逐项重写。
        checks.append(('portable', run_cmd([sys.executable, str(wf), 'deps', str(target), '--portable', '--offline', '--quiet'])))
        checks.append(("check", run_cmd([sys.executable, str(wf), "check", str(target), "--strict"])))
        checks.append(("validate", run_cmd([sys.executable, str(wf), "validate", str(target)])))
    if args.route_write and not args.skip_checks and all(code == 0 for _, (code, _, _) in checks):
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
