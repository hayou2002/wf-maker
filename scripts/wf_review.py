"""Read-only checks for Maker assets, dependency impact and behavior evidence."""
import hashlib
import json
from pathlib import Path


def check_library(root):
    directory = root / 'assets' / 'pathfinder'
    try:
        manifest = json.loads((directory.parent / 'pathfinder.lock.json').read_text(encoding='utf-8'))
        expected = manifest['files']
        if (not isinstance(expected, dict) or not {'INDEX.md', 'LICENSE'} <= expected.keys()
                or not any(k.startswith('domains/') for k in expected) or not manifest['commit']):
            return ['Pathfinder 清单不完整']
        actual = {p.relative_to(directory).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                  for p in directory.rglob('*') if p.is_file()}
        return [f'Pathfinder 文件变化或缺失：{k}' for k in sorted(actual.keys() | expected.keys())
                if actual.get(k) != expected.get(k)]
    except (KeyError, OSError, ValueError, TypeError) as exc:
        return [f'Pathfinder 无法核对：{exc}']


def impact(target, records):
    reverse = {}
    for record in records:
        for dep in record.get('sources', []):
            reverse.setdefault(dep['name'], set()).add(record['workflow'])
    seen = {target}
    queue = [target]
    for node in queue:
        for user in sorted(reverse.get(node, set()) - seen):
            seen.add(user)
            queue.append(user)
    direct = reverse.get(target, set()) - {target}
    return {'direct': sorted(direct), 'indirect': sorted(seen - direct - {target}),
            'scope': '仅登记引用。另查模板生成物、宿主入口、AGENTS.md 和未登记调用。'}


def case_errors(cases, root=None, *, required=()):
    if not isinstance(cases, list) or not cases:
        return ['cases 需要非空数组', *(f'缺 {k} 案例' for k in sorted(required))]
    errors, kinds = [], set()
    for i, item in enumerate(cases, 1):
        if not isinstance(item, dict) or item.get('kind') not in ('direct','negative','handoff','failure'):
            errors.append(f'案例 {i} 类型无效')
            continue
        kinds.add(item['kind'])
        for key in ('query', 'expect'):
            if not isinstance(item.get(key), str) or not item[key].strip():
                errors.append(f'案例 {i} 缺 {key}')
        if root is None:
            continue
        if item.get('status') != 'PASS':
            errors.append(f"案例 {i} 未通过：{item.get('status') or '未运行'}")
        try:
            ref = item.get('evidence')
            if not isinstance(ref, str) or not ref.strip() or Path(ref).is_absolute() or Path(ref).drive:
                raise ValueError('需要相对路径')
            proof = (root / ref).resolve()
            proof.relative_to(root.resolve())
            if proof == (root / 'evals/behavior.json').resolve() or not proof.is_file() or not proof.stat().st_size:
                raise ValueError('需要独立、非空的证据文件')
        except (OSError, RuntimeError, ValueError) as exc:
            errors.append(f'案例 {i} 证据无效：{exc}')
    for kind in sorted({'direct', 'negative'}.union(required) - kinds):
        errors.append(f'缺 {kind} 案例')
    return errors
