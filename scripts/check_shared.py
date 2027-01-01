#!/usr/bin/env python3
"""只读校验各工作流包 references/shared-manifest.json 与共享文档。

清单：{"schema":1,"files":[{"path":"product.md","owner":"wf-vibecode","sha256":"<64 小写 hex>"}]}
- path 是 references/ 内简单英文小写连字符 .md 文件名；摘要按 UTF-8 原文 CRLF 转 LF 计算。
- 拒绝：越界路径、符号链接、重复登记、未登记的 shared-*.md、缺失文件、坏结构。
- 单包：只验本包完整性，并说明上游未对照。
- 多包：按文件名核对 owner、摘要、内容与清单；任一包漏掉共同条目即报分叉。
- 只报告问题，不改写任何内容。通过退出码 0，发现问题 1。
"""

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

MANIFEST = 'shared-manifest.json'
NAME = re.compile(r'[a-z0-9]+(?:-[a-z0-9]+)*\.md')
OWNER = re.compile(r'[a-z0-9]+(?:[-_][a-z0-9]+)*')
HEX = re.compile(r'[0-9a-f]{64}')


def link(path):
    return path.is_symlink() or getattr(path, 'is_junction', lambda: False)()


def digest(text):
    return hashlib.sha256(text.replace('\r\n', '\n').encode('utf-8')).hexdigest()


def parse(data):
    """校验清单结构，返回 (有效条目, 结构问题)。"""
    if not isinstance(data, dict):
        return [], ['清单不是 JSON 对象']
    errors = []
    if set(data) != {'schema', 'files'}:
        errors.append(f'清单字段应为 schema/files：{sorted(data)}')
    schema = data.get('schema')
    if schema != 1 or isinstance(schema, bool):
        errors.append(f'schema 需为 1：{schema!r}')
    files = data.get('files')
    if not isinstance(files, list) or not files:
        errors.append('files 需为非空数组')
        return [], errors
    entries, seen = [], set()
    for index, item in enumerate(files, 1):
        if not isinstance(item, dict) or set(item) != {'path', 'owner', 'sha256'}:
            errors.append(f'条目 {index} 结构无效')
            continue
        path, owner, sha = item['path'], item['owner'], item['sha256']
        if not isinstance(path, str) or not NAME.fullmatch(path):
            errors.append(f'条目 {index} path 非法：{path!r}')
            continue
        if not isinstance(owner, str) or not OWNER.fullmatch(owner):
            errors.append(f'条目 {index} owner 无效：{owner!r}')
            continue
        if not isinstance(sha, str) or not HEX.fullmatch(sha):
            errors.append(f'条目 {index} sha256 需 64 位小写 hex：{sha!r}')
            continue
        if path in seen:
            errors.append(f'条目 {index} 重复登记：{path}')
            continue
        seen.add(path)
        entries.append({'path': path, 'owner': owner, 'sha256': sha})
    return entries, errors


def inspect(root, label):
    """读单个包，返回 (声明条目, 归一化正文, 问题)。"""
    refs = root / 'references'
    manifest = refs / MANIFEST
    if link(refs) or not refs.is_dir():
        return {}, {}, [f'{label}: references 目录缺失或为符号链接']
    if link(manifest) or not manifest.is_file():
        return {}, {}, [f'{label}: {MANIFEST} 缺失或为符号链接']
    try:
        data = json.loads(manifest.read_text(encoding='utf-8'))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        return {}, {}, [f'{label}: 清单不可读：{exc}']
    entries, problems = parse(data)
    errors = [f'{label}: {text}' for text in problems]
    declared, texts = {}, {}
    for entry in entries:
        path = entry['path']
        declared[path] = entry
        target = refs / path
        if link(target):
            errors.append(f'{label}: {path} 为符号链接')
            continue
        if not target.is_file():
            errors.append(f'{label}: 缺少 {path}')
            continue
        try:
            target.resolve().relative_to(refs.resolve())
        except (OSError, ValueError):
            errors.append(f'{label}: {path} 越出 references')
            continue
        try:
            text = target.read_bytes().decode('utf-8').replace('\r\n', '\n')
        except (OSError, UnicodeDecodeError) as exc:
            errors.append(f'{label}: {path} 无法按 UTF-8 读取：{exc}')
            continue
        if digest(text) != entry['sha256']:
            errors.append(f'{label}: {path} 摘要不符（内容被改动或清单过期）')
        texts[path] = text
    for item in sorted(refs.iterdir()):
        name = item.name
        if name.lower().startswith('shared-') and name.lower().endswith('.md') and name not in declared:
            errors.append(f'{label}: {name} 未登记')
    return declared, texts, errors


def compare(packages):
    """多包按文件名对照 owner、摘要、内容，并查漏记的共同条目。"""
    names = [name for name, _, _ in packages]
    errors = []
    for path in sorted({p for _, declared, _ in packages for p in declared}):
        holders = [name for name, declared, _ in packages if path in declared]
        missing = [name for name in names if name not in holders]
        if missing:
            errors.append(f'{path} 未登记于：{"、".join(missing)}（漏掉共同条目）')
        for field, title in (('owner', 'owner 分叉'), ('sha256', '摘要分叉')):
            values = {name: declared[path][field] for name, declared, _ in packages if path in declared}
            if len(set(values.values())) > 1:
                detail = '，'.join(f'{name}={value}' for name, value in values.items())
                errors.append(f'{path} {title}：{detail}')
        texts = {name: texts[path] for name, _, texts in packages if path in texts}
        if len(set(texts.values())) > 1:
            errors.append(f'{path} 内容分叉：{"、".join(texts)} 正文不一致')
    return errors


def check(dirs):
    """返回 (问题列表, 说明列表)。"""
    roots, seen = [], set()
    for raw in dirs:
        root = Path(raw)
        try:
            key = root.resolve()
        except OSError:
            key = root.absolute()
        if key in seen:
            continue
        seen.add(key)
        roots.append(root)
    if not roots:
        return ['未指定工作流目录'], []
    labels = [root.name or str(root) for root in roots]
    if len(set(labels)) < len(labels):
        labels = [str(root) for root in roots]
    packages, errors = [], []
    for root, label in zip(roots, labels):
        declared, texts, problems = inspect(root, label)
        packages.append((label, declared, texts))
        errors.extend(problems)
    if len(packages) == 1:
        notes = [f'单包 {packages[0][0]}：只验本包完整性，上游未对照']
    else:
        errors.extend(compare(packages))
        notes = [f'多包对照 {len(packages)} 个包：' + '、'.join(labels)]
    return errors, notes


def main(argv=None):
    parser = argparse.ArgumentParser(description='只读校验工作流共享知识清单与内容')
    parser.add_argument('dirs', nargs='*', metavar='工作流目录')
    args = parser.parse_args(argv)
    problems, notes = check(args.dirs)
    for line in problems:
        print(f'- {line}')
    for line in notes:
        print(f'· {line}')
    print(f'结论：{"未通过，%d 个问题" % len(problems) if problems else "通过"}（退出码 {1 if problems else 0}）')
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
