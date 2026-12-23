#!/usr/bin/env python3
"""由 wf-maker 生成的独立环境检查器。只在明确授权后安装。"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import platform
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen
from urllib.error import HTTPError

LEVELS = ('core', 'conditional', 'optional')
KINDS = ('skill', 'workflow', 'host', 'tool', 'builtin')
LAYERS = {'core': '核心专业能力', 'conditional': '专项专业能力', 'workflow': '关联工作流', 'optional': '可选增强', 'unclassified': '待分类'}
FIELDS = ('handoff', 'return_to', 'dependency', 'provider_type', 'version_policy', 'pin_reason', 'route_role', 'when', 'verify', 'missing', 'permissions')


def normalize(item, system=False):
    src = item.get('source') or {}
    level = item.get('dependency') or 'unclassified'
    if level == 'private' or src.get('private') or item.get('private'):
        raise ValueError('私人依赖请移到私人增量')
    kind = item.get('provider_type') or ('tool' if system else 'builtin' if item.get('mode') == 'bundle' or item.get('vendor') else 'host' if level == 'host' or src.get('provider') else 'workflow' if item['name'].startswith('wf-') else 'skill')
    if level == 'host':
        level = 'core' if item.get('required', True) else 'optional'
    policy = item.get('version_policy', 'latest')
    if level not in (*LEVELS, 'unclassified') or kind not in KINDS or policy not in ('latest', 'pinned'):
        raise ValueError('依赖字段无效 ' + item['name'])
    version = src.get('version') or src.get('commit') or item.get('version') or ''
    if policy == 'pinned' and not (version and item.get('pin_reason')):
        raise ValueError('锁定需给出版本与 pin_reason ' + item['name'])
    # Layer describes the responsibility. Only dependency determines readiness.
    layer = 'workflow' if kind == 'workflow' and level in LEVELS else level
    return dict(item, dependency=level, provider_type=kind, layer=layer, version_policy=policy, target=version if policy == 'pinned' else 'latest')


def entries(data):
    items = [normalize(i, key == 'system') for key in ('sources', 'system') for i in data.get(key) or []]
    names = [i['name'] for i in items]
    if len(set(names)) != len(names):
        raise ValueError('重复的依赖名称')
    return items


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()


def load(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def store(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode='w', encoding='utf8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(f.name, path)


def local(root, host):
    key = digest([str(root.resolve()), platform.node(), host])[:24]
    return Path.home()/'.config'/'wf-maker'/'readiness'/(key+'.json')


def locate(root, i):
    name = i['name']
    if not re.fullmatch(r'[\w][\w.-]*', name):
        raise ValueError('依赖名需为单个目录名')
    if i['provider_type'] == 'builtin':
        directory = (i.get('bundle') or i.get('vendor') or {}).get('dir') or 'vendor/'+name
        path = (root/directory).resolve()
        if not path.is_relative_to(root.resolve()):
            raise ValueError('内置目录越界')
        return path
    home = Path.home()
    roots = [root.parent, *(home/p for p in ('.agents/skills','.codex/skills','.claude/skills','.hanako-cn/skills','.config/magpie/library/skills'))]
    return next((r/name for r in roots if (r/name/'SKILL.md').is_file()), None)


def valid_record(rec, row):
    if not rec or rec.get('fingerprint') != row['fingerprint']:
        return False
    proof = Path(rec.get('evidence', ''))
    return proof.is_file() and hashlib.sha256(proof.read_bytes()).hexdigest() == rec.get('proof')


def inspect(root, item, chain=(), host=None):
    src = item.get('source') or {}
    kind = item['provider_type']
    row = dict(name=item['name'], dependency=item['dependency'], provider_type=kind, target=item['target'],
               layer=item['layer'], when=item.get('when',''), handoff=item.get('handoff',''), return_to=item.get('return_to',''),
               install=src.get('install') or item.get('install') or src.get('repo') or src.get('provider') or src.get('url') or item.get('url') or '',
               config=item.get('config',''), verify=item.get('verify') or '执行最小任务并核对结果', missing=item.get('missing',''),
               installed=False, version='', problems=[])
    parts = [{k:v for k,v in item.items() if k not in ('observed','config_status','recorded','layer')}, os.environ.get('WF_HOST_REVISION','')]
    if kind in ('tool','host'):
        row['installed'] = None
        # 宿主能力由执行者提供本地证据。
    else:
        path = locate(root, item)
        if path and (path/'SKILL.md').is_file():
            path = path.resolve()
            row['installed'] = True
            parts.append(str(path))
            header = (path/'SKILL.md').read_text(encoding='utf-8-sig').split('---',2)
            m = re.search(r'(?m)^\s*version:\s*[\x22\x27]?([^\s\x22\x27]+)',header[1] if len(header)==3 else '')
            row['version'] = m[1] if m else ''
            for f in sorted(path.rglob('*')):
                if set(f.relative_to(path).parts) & {'.git','__pycache__','node_modules','.venv'} or f.is_symlink() or not f.is_file():
                    continue
                if f.suffix in ('.md','.py','.js','.ts','.toml','.json','.yaml','.yml','.sh','.ps1','.mjs'):
                    parts.append([str(f.relative_to(path)),hashlib.sha256(f.read_bytes()).hexdigest()])
            if path in chain or path == root.resolve():
                row['problems'].append('核心依赖循环 '+item['name'])
            elif (path/'sources.json').is_file():
                child_data = load(path/'sources.json')
                state_path = local(path, host) if kind == 'workflow' and host is not None else None
                evidence = load(state_path) if state_path and state_path.is_file() else {}
                if state_path and child_data.get('recipe') == 1:
                    row['problems'].extend(item['name']+' / '+issue for issue in audit(child_data))
                for sub in entries(child_data):
                    if sub['dependency'] == 'unclassified' and kind == 'workflow':
                        row['problems'].append('间接依赖待分类 '+sub['name'])
                    if sub['dependency'] == 'core':
                        child = inspect(path, sub, chain+(root.resolve(),),host)
                        parts.append(child['fingerprint'])
                        row['problems'].extend(child['problems'])
                        if child['installed'] is False:
                            row['problems'].append('缺少间接核心依赖 '+sub['name'])
                        elif state_path and not child['problems']:
                            record = evidence.get(sub['name'], {})
                            if record.get('stage')!='verified' or not valid_record(record,child):
                                row['problems'].append('子工作流核心未验证 '+item['name']+'/'+sub['name'])
            if item['version_policy']=='pinned' and row['version'] != item['target']:
                row['problems'].append('未确认锁定版本')
    row['fingerprint'] = digest(parts)
    return row


def stable(repo):
    if not re.fullmatch(r'[\w.-]+/[\w.-]+',repo) or set(repo.split('/')) & {'.','..'}:
        raise ValueError('无效仓库名')
    try:
        with urlopen('https://api.github.com/repos/'+repo+'/releases/latest',timeout=10) as response:
            tag = json.load(response)['tag_name']
        if not re.fullmatch(r'[\w.+/-]+',tag):
            raise ValueError('发布标签格式异常')
        return 'refs/tags/'+tag
    except HTTPError as exc:
        if exc.code != 404:
            raise
        return 'HEAD'


def install(i, yes):
    repo = i.get('source',{}).get('repo')
    if i['provider_type'] not in ('skill','workflow') or not repo or i['version_policy']=='pinned':
        return
    if not yes and (not sys.stdin.isatty() or input(f"安装 {repo} 中的 {i['name']}？[y/N] ").lower()!='y'):
        return
    ref = stable(repo)
    with tempfile.TemporaryDirectory() as tmp:
        def run(*args):
            subprocess.run(args,cwd=tmp,check=True,stdout=sys.stderr,timeout=180)
        run('git','init','-q')
        run('git','fetch','--depth=1','https://github.com/'+repo+'.git',ref)
        run('git','checkout','-q','--detach','FETCH_HEAD')
        path=(Path(tmp)/i['source'].get('subpath','')).resolve()
        if not path.is_relative_to(Path(tmp).resolve()) or not (path/'SKILL.md').is_file() or (path/'SKILL.md').is_symlink():
            raise ValueError('发布版本中缺少技能入口，请核对来源')
        import shutil
        run(shutil.which('npx') or 'npx','--yes','skills','add',str(path),'--skill',i['name'],'--global','--copy','--yes')


def options(p):
    p.add_argument('--status',action='store_true')
    p.add_argument('--full',action='store_true')
    p.add_argument('--host',default=os.environ.get('WF_HOST','default'))
    p.add_argument('--record',metavar='NAME')
    p.add_argument('--stage',choices=['installed','configured','verified','failed'])
    p.add_argument('--evidence',help='本机验证证据文件，不上传')
    p.add_argument('--fingerprint',help='验证前 status 输出的指纹')
    p.add_argument('--actual-version')


def run(root, data, args):
    items = entries(data)
    names = {i['name'] for i in items}
    wanted = set(args.need or [])
    if not wanted<=names or args.record and args.record not in names:
        raise ValueError('未登记的依赖')
    if args.record and (args.bootstrap or args.fix):
        raise ValueError('安装与记录证据需分开执行')
    if args.record and (not args.stage or not args.evidence or not args.fingerprint):
        raise ValueError('记录需提供 --stage、--fingerprint 和 --evidence')
    if (args.status or args.portable) and (args.fix or args.record or args.bootstrap):
        raise ValueError('只读检查不能与写操作混用')
    state = local(root,args.host)
    records = load(state) if not args.portable and state.exists() else {}
    rows = []
    for i in items:
        name = i['name']
        level = i['dependency']
        active = level=='core' or level=='conditional' and (name in wanted or args.full)
        row = inspect(root,i,host=None if args.portable else args.host)
        requested = level in LEVELS and (name in wanted if wanted else active or args.full)
        update = getattr(args,'upgrade',False) and args.fix and row['installed'] is True
        if (args.bootstrap or args.fix) and requested and (row['installed'] is False or update) and not getattr(args,'offline',False) and not args.no_run:
            install(i,args.yes)
            row = inspect(root,i,host=args.host)
        rec = records.get(name,{})
        if args.record and name == args.record and args.stage=='verified' and i['version_policy']=='pinned' and (row['version'] or args.actual_version)!=i['target']:
            raise ValueError('未确认锁定版本')
        if name == args.record:
            if level not in LEVELS:
                raise ValueError('请先分类 '+name)
            if args.fingerprint != row['fingerprint'] or args.stage!='failed' and (row['installed'] is False or row['problems']):
                raise ValueError('入口缺失、依赖异常或验证期间内容已变，请复查')
            proof = Path(args.evidence).resolve()
            if not proof.is_file() or not proof.stat().st_size:
                raise ValueError('需要非空证据文件')
            rec = dict(fingerprint=row['fingerprint'], stage=args.stage, evidence=str(proof),
                       proof=hashlib.sha256(proof.read_bytes()).hexdigest(), at=datetime.now(timezone.utc).isoformat(),
                       version=row['version'] or args.actual_version or '',last_good=rec.get('last_good'))
            if args.stage=='verified':
                rec['last_good'] = {k:rec[k] for k in ('fingerprint','at','version','proof')}
            records[name] = rec
        valid = valid_record(rec,row)
        stage = rec['stage'] if valid else 'stale' if rec else 'pending'
        if row['installed'] is None and valid and stage!='failed':
            row['installed']=True
            row['version']=rec['version']
        if i['version_policy']=='pinned' and row['version']!=i['target'] and not row['problems']:
            row['problems'].append('未确认锁定版本')
        ok = not row['problems'] and row['installed'] is True
        ready = ok and stage=='verified'
        gap = not row['install'] and i['provider_type']!='builtin'
        if args.portable and gap:
            row['problems'].append('缺少公开来源或提供方')
        blocked = (gap or any('循环' in issue for issue in row['problems'])) if args.portable else active and not ready
        row.update(configured=ok and stage in ('configured','verified'), verified=ready, stage=stage,
                   blocked=blocked, degraded=not ready and not blocked,last_good=rec.get('last_good'))
        rows.append(row)
    if args.record:
        store(state, records)
    issues = audit(data) if data.get('recipe') == 1 else ['待分类 '+i['name'] for i in items if i['dependency']=='unclassified']
    count = sum(r['blocked'] for r in rows) + len(issues)
    result = dict(workflow=data.get('workflow'), dependencies=rows, issues=issues, blocking=count, degraded=sum(r['degraded'] for r in rows),
                  scope='portable' if args.portable else 'full' if args.full else 'requested' if wanted else 'core')
    if args.json:
        print(json.dumps(result,ensure_ascii=False,indent=2))
    elif not args.quiet:
        for r in rows:
            print(r['name'],r['dependency'],'已安装/已配置/已验证',r['installed'],r['configured'],r['verified'],r['stage'],*r['problems'])
            if not r['verified']:
                print(' ',r['install'],r['config'],r['verify'],r['missing'])
        for issue in issues:
            print(issue)
        print('结论：','来源检查' if args.portable else '环境检查','阻塞',count,'未验证且不阻塞',result['degraded'],'退出码',int(bool(count)))
    return int(bool(count))


def audit(data):
    items = {i['name']:i for i in entries(data)}
    errors = []
    for name in data.get('core_routes',[]):
        if items.get(name,{}).get('dependency')!='core':
            errors.append('核心路由未登记为 core '+name)
    for name,i in items.items():
        if i['provider_type'] in ('workflow','skill','builtin') and not re.fullmatch(r'[\w][\w.-]*',name):
            errors.append('依赖名需为单个目录名 '+name)
        if i['dependency']=='unclassified':
            errors.append('待分类 '+name)
            continue
        if i['provider_type']=='workflow':
            if name == data.get('workflow'):
                errors.append('工作流不能引用自身 '+name)
            if not all(str(i.get(k) or '').strip() for k in ('handoff','return_to')):
                errors.append('关联工作流缺交接或返回位置 '+name)
        if i['dependency']=='conditional' and not i.get('when'):
            errors.append('缺触发条件 '+name)
        if i['dependency']!='optional' and not (i.get('verify') and i.get('missing')):
            errors.append('缺最小验证或缺失处理 '+name)
    return errors


def render(data):
    lines = ['# '+data['workflow']+' 公共环境配方','',
             '首次运行 `python scripts/check_deps.py --bootstrap`。加 `--full` 检查全部场景并尝试补齐增强项。宿主和工具通过正式入口配置。',
             '用 `--status --json` 查看已安装、已配置、已验证三项结果。用 `--need 名称` 检查对应分支。核心缺失阻塞完整主线，条件依赖只阻塞命中的路径，可选缺失允许降级。',
             '先执行下列最小验证，再用 `--record 名称 --stage verified --fingerprint 验证前指纹 --evidence 本地证据文件` 登记。验证结论由执行者负责。',
             '核心能力在初始化时准备，实际调用看当前步骤。关联工作流独立发版，按各自等级检查，复用有效成果并按约定返回。',
             'latest 优先稳定发布，无正式发布时取默认分支。个人映射、权限结果和验证记录留在本机。','']
    plan=[]
    if data.get('config'):
        lines.extend([data['config'],''])
    previous = None
    for i in sorted(entries(data), key=lambda i: list(LAYERS).index(i['layer'])):
        if i['layer'] != previous:
            previous = i['layer']
            lines.extend(['## '+LAYERS[previous],''])
        src=i.get('source',{})
        origin=src.get('repo') or src.get('provider') or src.get('url') or i.get('url') or i.get('repo') or ''
        if src.get('subpath'):
            origin += ' / '+src['subpath']
        method=src.get('install') or i.get('install') or {'host':'通过宿主配置','builtin':'随包提供','tool':'按来源说明配置'}.get(i['provider_type'],'通过宿主安装指定技能')
        plan.append(i['name']+' '+method)
        lines += [f"### {i['name']} · {i['dependency']} · {i['provider_type']} · {i['target']}",'']
        purpose = ' / '.join(dict.fromkeys(str(x) for x in (i.get('route_role'),i.get('uses') or i.get('purpose'),i.get('pin_reason')) if x))
        if purpose:
            lines.append('- 职责　'+purpose)
        if i.get('when'):
            lines.append('- 调用时机　'+i['when'])
        if i['provider_type']=='workflow':
            lines += ['- 交接　'+(i.get('handoff') or '待补充'), '- 返回　'+(i.get('return_to') or '待补充')]
        lines += [
                  '- '+i['name']+' 来源与安装　'+origin+'　'+method,
                  '- '+i['name']+' 配置与权限　'+i.get('config','确认宿主可访问入口')+'　'+i.get('permissions','按任务最小授权'),
                  '- 验证　'+(i.get('verify') or i.get('check') or '完成最小任务并检查结果'),
                  '- 缺失　'+(i.get('missing') or '跳过增强并注明缺口'),'']
    return '\n'.join(lines),plan


def refresh(root,data,args,auto=False):
    rows=[]
    cache={}
    for i in entries(data):
        repo=i.get('source',{}).get('repo') or i.get('repo')
        if not repo or i['version_policy']=='pinned' or i['provider_type'] in ('host','builtin'):
            continue
        if repo not in cache:
            try:
                ref=stable(repo)
                if ref=='HEAD':
                    with urlopen('https://api.github.com/repos/'+repo+'/commits/HEAD',timeout=10) as response:
                        ref=json.load(response)['sha']
                cache[repo]=ref
            except (ValueError,OSError,KeyError):
                cache[repo]=None
        row=inspect(root,i)
        rows.append(dict(name=i['name'],installed=row['version'],upstream=cache[repo]))
    if args.write:
        store(local(root,getattr(args,'host','default')).with_suffix('.upstream.json'),rows)
    if not auto:
        print(json.dumps(rows,ensure_ascii=False,indent=2))
    return int(any(not r['upstream'] for r in rows))


def main():
    p=argparse.ArgumentParser()
    options(p)
    for opt in ('bootstrap','portable','fix','yes','json','quiet','no-run','force','verbose'):
        p.add_argument('--'+opt,action='store_true')
    p.add_argument('--need',action='append')
    root=Path(__file__).resolve().parents[1]
    try:
        return run(root,load(root/'sources.json'),p.parse_args())
    except (ValueError,KeyError,OSError,subprocess.SubprocessError) as exc:
        p.error(str(exc))


if __name__=='__main__':
    sys.exit(main())
