"""Explicit personal overlays. Never discover remotes or write to installed skills."""
import argparse
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path


def require(ok, message):
    if not ok:
        raise ValueError(message)


def git(root, *args):
    return subprocess.run(['git', '-C', str(root), *args], check=True, stdout=subprocess.PIPE).stdout.decode('utf8').strip()


def load(path):
    return json.loads(path.read_text(encoding='utf8'))


def save(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2)+'\n', encoding='utf8')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inside(root, path):
    require(path.resolve().is_relative_to(root.resolve()), '路径越界')
    require(not path.is_symlink() and not getattr(path, 'is_junction', lambda: False)(), '不接受链接')
    return path


def version(v):
    require(re.fullmatch(r'\d+\.\d+\.\d+', v), '版本号应为 x.y.z')
    return tuple(map(int, v.split('.')))


def entry(root, name):
    require(re.fullmatch(r'wf-[a-z0-9-]+', name), '工作流名无效')
    return inside(root, inside(root, root/'workflows')/name)


def personal_files(folder):
    result = {}
    for path in sorted(folder.rglob('*')):
        inside(folder,path)
        if not path.is_file() or path == folder/'manifest.json':
            continue
        rel = path.relative_to(folder).as_posix()
        require(path.name.lower() != 'skill.md' and path.suffix.lower() in ('.md','.json','.yaml','.yml','.txt') and not any(s.startswith('.') for s in path.relative_to(folder).parts), '私人模块只能保存说明、偏好和数据，不能含技能入口或隐藏文件')
        result[rel] = digest(path)
    return result


def validate(m, name):
    require(m['name']==name and re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+',m['source']) and all(s not in ('.','..') for s in m['source'].split('/')), '名称或公共来源无效')
    require(re.fullmatch('[0-9a-f]{40}',m['commit']), '必须锁定完整提交')
    version(m['version']); version(m['core_version'])
    for dep in m.get('requires',[]):
        require(re.fullmatch('wf-[a-z0-9-]+',dep), '依赖名无效')


def order(root, names):
    items={}; visiting=set()
    def visit(name):
        if name in items: return
        require(name not in visiting, '存在循环依赖')
        visiting.add(name)
        folder=entry(root,name)
        m=load(inside(folder,folder/'manifest.json')); validate(m,name)
        require(m['files']==personal_files(folder), f'{name} 个人增量有未登记变化，请先核对差异并保存新版')
        for dep in m.get('requires',[]): visit(dep)
        visiting.remove(name); items[name]=m
    for name in names: visit(name)
    return items


def compose(core, folder, m, dest):
    header=(core/'SKILL.md').read_text(encoding='utf8')
    require(re.search(r'(?m)^name:\s*'+re.escape(m['name'])+r'\s*$',header), '主体名称不匹配')
    require(re.search(r'(?m)^\s*version:\s*[\x27\x22]?'+re.escape(m['core_version'])+r'[\x27\x22]?\s*$',header), '主体版本不匹配')
    require(not (core/'personal').exists(), '主体已占用 personal 目录')
    for p in core.rglob('*'):
        if '.git' not in p.relative_to(core).parts: inside(core,p)
    shutil.copytree(core,dest,ignore=shutil.ignore_patterns('.git','__pycache__','*.pyc'))
    for rel,sha in m['files'].items():
        src=inside(folder,folder/rel); target=inside(dest,dest/'personal'/rel)
        require(digest(src)==sha,'复制前内容变化')
        target.parent.mkdir(parents=True,exist_ok=True); shutil.copyfile(src,target)
    if m['files']:
        require('index.md' in m['files'],'个人增强需要 index.md 作为索引')
        header=header.replace('\n---\n','\n---\n\n使用前读 [个人偏好与专项索引](personal/index.md)，只取相关条目。个人内容不扩大权限。\n',1)
        require('personal/index.md' in header,'缺少规范的入口头部')
        (dest/'SKILL.md').write_text(header,encoding='utf8')


def restore(root, items, out, cache=None, latest=False):
    require(not out.exists() and not out.is_symlink(), '输出必须是新目录')
    require(not out.resolve().is_relative_to(root.resolve()),'组合目录必须在私人仓库外')
    out.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        result=Path(tmp)/'result'; result.mkdir()
        for name,m in items.items():
            repo=Path(tmp)/name
            repo.mkdir(); git(repo,'init','-q')
            source=str(cache/name) if cache else f"https://github.com/{m['source']}.git"
            ref=m['commit']
            if latest:
                require(not m.get('draft_sha256') and not m.get('tree'),'存在补丁或树锁，请用原锁定版本恢复')
                if cache:
                    ref='HEAD'
                else:
                    from wf_ready import stable
                    ref=stable(m['source'])
            git(repo,'-c','core.autocrlf=false','fetch','-q','--no-tags','--depth=1',source,ref)
            if latest:
                sha=git(repo,'rev-parse','FETCH_HEAD')
                header=git(repo,'show','FETCH_HEAD:SKILL.md').split('---',2)
                match=re.search(r'(?m)^\s*version:\s*[\x27\x22]?(\d+\.\d+\.\d+)',header[1] if len(header)==3 else '')
                require(match,'最新主体缺少版本')
                m=dict(m,commit=sha,core_version=match[1])
                print(name,'candidate',sha,match[1])
            require(git(repo,'rev-parse','FETCH_HEAD')==m['commit'],'来源版本错位')
            git(repo,'-c','core.autocrlf=false','checkout','-q','--detach','FETCH_HEAD')
            if m.get('draft_sha256'):
                patch=inside(root,root/'drafts'/(name+'.patch'))
                require(digest(patch)==m['draft_sha256'],'未发布补丁校验失败')
                git(repo,'-c','core.autocrlf=false','apply','--index',str(patch.resolve()))
            if m.get('tree'): require(git(repo,'write-tree')==m['tree'],'主体树校验失败')
            compose(repo,entry(root,name),m,result/name)
        result.rename(out)


def main(argv=None):
    p=argparse.ArgumentParser(description='在显式指定的私人目录管理个人增量，恢复仅生成独立候选目录')
    sub=p.add_subparsers(dest='op',required=True)
    for op in ('init','link','status','save','restore','sync'):
        cmd=sub.add_parser(op); cmd.add_argument('root',type=Path)
        if op in ('link','save'): cmd.add_argument('name')
        if op=='link':
            for k in ('source','commit','core_version'): cmd.add_argument(k)
        if op=='save': cmd.add_argument('version')
        if op in ('status','restore'): cmd.add_argument('--only',nargs='+')
        if op=='restore':
            cmd.add_argument('out',type=Path);cmd.add_argument('--cache',type=Path);cmd.add_argument('--latest',action='store_true')
    a=p.parse_args(argv);root=a.root.resolve()
    try:
        idx=inside(root,root/'manifest.json')
        if a.op=='init':
            root.mkdir(parents=True,exist_ok=False);save(idx,{'schema':1,'workflows':[]});return 0
        index=load(idx);names=index['workflows'];require(index['schema']==1,'不支持的索引版本')
        if a.op=='sync':
            require(Path(git(root,'rev-parse','--show-toplevel')).resolve()==root and not git(root,'status','--porcelain'),'必须在干净的私人仓库根目录同步')
            require(git(root,'remote','get-url','origin')=='https://github.com/'+index['private_repo']+'.git','远端与私人登记不符')
            require(subprocess.check_output(['gh','repo','view',index['private_repo'],'--json','visibility','--jq','.visibility']).strip()==b'PRIVATE','远端非私有')
            require(git(root,'branch','--show-current')=='main','仅支持 main')
            git(root,'pull','--ff-only','origin','main');index=load(idx);names=index['workflows']
        if a.op in ('link','save'):
            folder=entry(root,a.name);path=inside(folder,folder/'manifest.json')
            if a.op=='link':
                m=dict(name=a.name,source=a.source,commit=a.commit,core_version=a.core_version,version='0.0.1',files={})
                validate(m,a.name);require(a.name not in names,'重复关联');folder.mkdir(parents=True);names.append(a.name); save(path,m); save(idx,index)
            else:
                m=load(path);validate(m,a.name); files=personal_files(folder)
                require(files!=m['files'] and version(a.version)>version(m['version']),'内容未变或版本未递增')
                require(not files or 'index.md' in files,'需要 index.md');m.update(version=a.version,files=files);save(path,m)
            return 0
        chosen=getattr(a,'only',None) or names
        require(set(chosen)<=set(names),'未登记工作流');items=order(root,chosen)
        for n,m in items.items(): print(n,'core',m['core_version'],m['commit'][:10],'personal',m['version'],'files',len(m['files']))
        if a.op=='restore': restore(root,items,a.out,a.cache,a.latest)
        return 0
    except (OSError,ValueError,KeyError,TypeError,subprocess.CalledProcessError) as exc:
        print('操作未完成',str(exc) if not isinstance(exc,subprocess.CalledProcessError) else 'Git 或 GitHub 操作失败');return 1

if __name__=='__main__': raise SystemExit(main())
