import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'check_shared.py'
sys.path.insert(0, str(SCRIPT.parent))
import check_shared  # noqa: E402

MANIFEST = 'shared-manifest.json'


def digest(text):
    return hashlib.sha256(text.replace('\r\n', '\n').encode('utf-8')).hexdigest()


class SharedTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def package(self, name, files, *, owner='wf-vibecode', manifest=None, manifest_name=MANIFEST):
        root = self.root / name
        refs = root / 'references'
        refs.mkdir(parents=True, exist_ok=True)
        for filename, text in files.items():
            target = refs / filename
            if isinstance(text, bytes):
                target.write_bytes(text)
            else:
                target.write_bytes(text.encode('utf-8'))
        if manifest is None:
            manifest = {'schema': 1, 'files': [
                {'path': p, 'owner': owner, 'sha256': digest(t.decode('utf-8') if isinstance(t, bytes) else t)}
                for p, t in files.items()]}
        if isinstance(manifest, str):
            (refs / manifest_name).write_text(manifest, encoding='utf-8')
        elif manifest is not False:
            (refs / manifest_name).write_text(json.dumps(manifest, ensure_ascii=False), encoding='utf-8')
        return root

    def snapshot(self, root):
        return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob('*') if p.is_file()}

    def symlink(self, target, link):
        try:
            link.symlink_to(target, target_is_directory=Path(target).is_dir())
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f'当前环境无法创建符号链接：{exc}')

    def test_digest_normalizes_crlf(self):
        self.assertEqual(check_shared.digest('a\r\nb\r\n'), hashlib.sha256(b'a\nb\n').hexdigest())
        self.assertEqual(check_shared.digest('a\nb\n'), check_shared.digest('a\r\nb\r\n'))

    def test_single_package_integrity_only(self):
        root = self.package('wf-vibecode', {'product.md': '标题\r\n正文\r\n', 'perception.md': '# 感知\n'})
        before = self.snapshot(root)
        problems, notes = check_shared.check([root])
        self.assertEqual(problems, [])
        self.assertIn('上游未对照', notes[0])
        self.assertEqual(self.snapshot(root), before)

    def test_crlf_raw_digest_is_not_accepted(self):
        text = 'a\r\nb\r\n'
        raw = hashlib.sha256(text.encode('utf-8')).hexdigest()
        manifest = {'schema': 1, 'files': [{'path': 'product.md', 'owner': 'wf-vibecode', 'sha256': raw}]}
        root = self.package('wf-vibecode', {'product.md': text}, manifest=manifest)
        problems, _ = check_shared.check([root])
        self.assertTrue(any('摘要不符' in p for p in problems), problems)

    def test_tampered_content_reported_and_not_rewritten(self):
        root = self.package('wf-vibecode', {'product.md': '原文\n'})
        target = root / 'references' / 'product.md'
        target.write_bytes('改动\n'.encode('utf-8'))
        before = self.snapshot(root)
        problems, _ = check_shared.check([root])
        self.assertTrue(any('product.md 摘要不符' in p for p in problems), problems)
        self.assertEqual(self.snapshot(root), before)
        self.assertEqual(target.read_bytes(), '改动\n'.encode('utf-8'))

    def test_missing_and_unregistered(self):
        manifest = {'schema': 1, 'files': [
            {'path': 'product.md', 'owner': 'wf-vibecode', 'sha256': digest('a\n')},
            {'path': 'ghost.md', 'owner': 'wf-vibecode', 'sha256': digest('b\n')}]}
        root = self.package('wf-vibecode', {'product.md': 'a\n', 'shared-extra.md': 'x\n',
                                            'Shared-Upper.md': 'y\n', 'notes.md': 'z\n'}, manifest=manifest)
        problems, _ = check_shared.check([root])
        self.assertTrue(any('缺少 ghost.md' in p for p in problems), problems)
        self.assertTrue(any('shared-extra.md 未登记' in p for p in problems), problems)
        self.assertTrue(any('Shared-Upper.md 未登记' in p for p in problems), problems)
        self.assertFalse(any('notes.md' in p for p in problems), problems)
        self.assertFalse(any(MANIFEST in p for p in problems), problems)

    def test_bad_paths_rejected(self):
        for bad in ['../product.md', 'sub/product.md', 'Product.md', 'product file.md', 'product.txt',
                    '-product.md', 'product--x.md', '', 'product.md\n', 'a/b.md']:
            with self.subTest(bad=bad):
                manifest = {'schema': 1, 'files': [{'path': bad, 'owner': 'wf-vibecode', 'sha256': digest('a\n')}]}
                root = self.package(f'p-{abs(hash(bad))}', {'product.md': 'a\n'}, manifest=manifest)
                problems, _ = check_shared.check([root])
                self.assertTrue(any('path 非法' in p for p in problems), problems)

    def test_bad_structure(self):
        good = {'path': 'product.md', 'owner': 'wf-vibecode', 'sha256': digest('a\n')}
        cases = {
            'schema': {'schema': 2, 'files': [good]},
            'bool': {'schema': True, 'files': [good]},
            'empty': {'schema': 1, 'files': []},
            'not-list': {'schema': 1, 'files': {'product.md': good}},
            'extra-key': {'schema': 1, 'files': [good], 'note': 'x'},
            'no-files': {'schema': 1},
            'entry-extra': {'schema': 1, 'files': [dict(good, size=1)]},
            'entry-missing': {'schema': 1, 'files': [{'path': 'product.md', 'owner': 'wf-vibecode'}]},
            'owner': {'schema': 1, 'files': [dict(good, owner='')]},
            'upper-sha': {'schema': 1, 'files': [dict(good, sha256=good['sha256'].upper())]},
            'short-sha': {'schema': 1, 'files': [dict(good, sha256='abc')]},
            'duplicate': {'schema': 1, 'files': [good, good]},
            'array': [],
            'text': '{',
        }
        for name, manifest in cases.items():
            with self.subTest(name=name):
                root = self.package(f's-{name}', {'product.md': 'a\n'}, manifest=manifest)
                problems, _ = check_shared.check([root])
                self.assertTrue(problems, f'{name} 应被拒绝')

    def test_missing_manifest_or_references(self):
        root = self.root / 'empty'
        root.mkdir()
        problems, _ = check_shared.check([root])
        self.assertTrue(any('references' in p for p in problems), problems)
        root = self.package('no-manifest', {'product.md': 'a\n'}, manifest=False)
        problems, _ = check_shared.check([root])
        self.assertTrue(any('shared-manifest.json 缺失' in p for p in problems), problems)

    def test_symlinks_rejected(self):
        outside = self.root / 'outside.md'
        outside.write_bytes('外\n'.encode('utf-8'))
        root = self.package('wf-vibecode', {'product.md': 'a\n'})
        link = root / 'references' / 'product.md'
        link.unlink()
        self.symlink(outside, link)
        problems, _ = check_shared.check([root])
        self.assertTrue(any('product.md 为符号链接' in p for p in problems), problems)

        other = self.package('wf-design', {'product.md': 'a\n'})
        manifest = other / 'references' / MANIFEST
        moved = self.root / 'moved-manifest.json'
        moved.write_bytes(manifest.read_bytes())
        manifest.unlink()
        self.symlink(moved, manifest)
        problems, _ = check_shared.check([other])
        self.assertTrue(any('shared-manifest.json 缺失或为符号链接' in p for p in problems), problems)

        third = self.root / 'wf-link'
        third.mkdir()
        self.symlink(other / 'references', third / 'references')
        problems, _ = check_shared.check([third])
        self.assertTrue(any('references 目录缺失或为符号链接' in p for p in problems), problems)

    def test_two_packages_agree(self):
        files = {'product.md': '产品\n', 'shared-glossary.md': '术语\r\n'}
        a = self.package('wf-vibecode', files)
        b = self.package('wf-design', {k: v.replace('\r\n', '\n') for k, v in files.items()})
        problems, notes = check_shared.check([a, b])
        self.assertEqual(problems, [])
        self.assertIn('多包对照', notes[0])

    def test_two_packages_fork(self):
        a = self.package('wf-vibecode', {'product.md': '甲\n'})
        b = self.package('wf-design', {'product.md': '乙\n'})
        problems, _ = check_shared.check([a, b])
        self.assertTrue(any('product.md 摘要分叉' in p for p in problems), problems)
        self.assertTrue(any('product.md 内容分叉' in p for p in problems), problems)
        self.assertFalse(any('owner 分叉' in p for p in problems), problems)

    def test_two_packages_owner_fork(self):
        a = self.package('wf-vibecode', {'product.md': '甲\n'}, owner='wf-vibecode')
        b = self.package('wf-design', {'product.md': '甲\n'}, owner='wf-design')
        problems, _ = check_shared.check([a, b])
        self.assertTrue(any('product.md owner 分叉' in p for p in problems), problems)
        self.assertFalse(any('摘要分叉' in p or '内容分叉' in p for p in problems), problems)

    def test_missing_common_entry(self):
        a = self.package('wf-vibecode', {'product.md': '甲\n', 'shared-glossary.md': '词\n'})
        b = self.package('wf-design', {'product.md': '甲\n'})
        problems, _ = check_shared.check([a, b])
        self.assertTrue(any('shared-glossary.md 未登记于：wf-design' in p for p in problems), problems)

    def test_three_packages_partial(self):
        a = self.package('wf-vibecode', {'product.md': '甲\n', 'shared-glossary.md': '词\n'})
        b = self.package('wf-design', {'product.md': '甲\n', 'shared-glossary.md': '词\n'})
        c = self.package('wf-maker', {'product.md': '甲\n'})
        problems, _ = check_shared.check([a, b, c])
        self.assertTrue(any('shared-glossary.md 未登记于：wf-maker' in p for p in problems), problems)
        self.assertEqual(len(problems), 1, problems)

    def test_three_packages_agree(self):
        files = {'product.md': '甲\n', 'shared-glossary.md': '词\n'}
        roots = [self.package(name, files) for name in ('wf-vibecode', 'wf-design', 'wf-maker')]
        problems, _ = check_shared.check(roots)
        self.assertEqual(problems, [])

    def test_cli_exit_codes(self):
        good = self.package('wf-vibecode', {'product.md': '甲\n'})
        before = self.snapshot(good)
        run = subprocess.run([sys.executable, '-B', str(SCRIPT), str(good)],
                             capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn('上游未对照', run.stdout)
        self.assertEqual(self.snapshot(good), before)
        (good / 'references' / 'product.md').write_bytes('乙\n'.encode('utf-8'))
        run = subprocess.run([sys.executable, '-B', str(SCRIPT), str(good)],
                             capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
        run = subprocess.run([sys.executable, '-B', str(SCRIPT)],
                             capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(run.returncode, 1, run.stdout + run.stderr)


if __name__ == '__main__':
    unittest.main()
