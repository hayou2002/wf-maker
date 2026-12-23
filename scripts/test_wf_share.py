import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import wf_share


def make_symlink(target: Path, link: Path) -> bool:
    try:
        os.symlink(target, link, target_is_directory=target.is_dir())
        return True
    except (OSError, NotImplementedError):
        return False


class WfShareTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.source = self.base / "src"
        self.source.mkdir()

    def tearDown(self):
        self.temp.cleanup()

    def write(self, rel: str, text: str) -> Path:
        path = self.source / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def run_main(self, argv: list[str]) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = wf_share.main(argv)
        return code, out.getvalue(), err.getvalue()

    # ---------- scan ----------

    def test_scan_clean_directory(self):
        self.write("README.md", "# demo\n\n这是一份可以公开的说明。\n")
        self.write("scripts/run.py", "print('hello')\n")
        result = wf_share.scan_directory(self.source)
        self.assertTrue(result["ok"])
        self.assertEqual(result["findings"], [])
        self.assertEqual(len(result["files"]), 2)
        code, out, _ = self.run_main(["scan", str(self.source), "--json"])
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(out)["ok"])

    def test_scan_reports_each_category_without_original_text(self):
        secret = "sk-" + "B7x" * 10
        self.write("docs/notes.md", f"key: {secret}\nremote: git@github.com:me/private-repo.git\n")
        self.write("docs/paths.md", "data at " + "\\".join(['C:', 'Users', 'alice', 'private', 'data.txt']) + "\n")
        self.write("docs/env.md", "home is %USERPROFILE%\\skills and D:\\work\\out\n")
        self.write(".env", "TOKEN=" + secret + "\n")
        result = wf_share.scan_directory(self.source)
        self.assertFalse(result["ok"])
        categories = {item["category"] for item in result["findings"]}
        self.assertTrue({"credential", "private_repo", "private_path", "personal_config", "env_binding"} <= categories)
        payload = json.dumps(result, ensure_ascii=False)
        self.assertNotIn(secret, payload)
        self.assertNotIn("private-repo.git", payload)
        self.assertNotIn("alice", payload)
        self.assertNotIn("%USERPROFILE%", payload)
        code, out, _ = self.run_main(["scan", str(self.source), "--json"])
        self.assertEqual(code, 1)
        self.assertNotIn(secret, out)

    def test_scan_finding_has_location(self):
        self.write("scripts/deploy.py", "A = 1\nKEY = 'AKIA" + "ABCDEFGHIJKLMNOP" + "'\n")
        result = wf_share.scan_directory(self.source)
        hit = next(item for item in result["findings"] if item["category"] == "credential")
        self.assertEqual(hit["path"], "scripts/deploy.py")
        self.assertEqual(hit["line"], 2)
        self.assertEqual(hit["rule"], "aws_access_key")

    def test_scan_placeholders_are_not_flagged(self):
        self.write("docs/example.md", "token: \"your-token-goes-here-123456\"\npassword = \"example-password-value\"\n")
        result = wf_share.scan_directory(self.source)
        self.assertTrue(result["ok"], result["findings"])

    def test_scan_reports_symlinks_without_following(self):
        outside = self.base / "outside"
        outside.mkdir()
        secret = "sk-" + "Z9q" * 10
        (outside / "leak.txt").write_text(secret + "\n", encoding="utf-8")
        if not make_symlink(outside / "leak.txt", self.source / "link.txt"):
            self.skipTest("当前环境不能创建符号链接")
        make_symlink(outside, self.source / "linkdir")
        result = wf_share.scan_directory(self.source)
        symlinks = [item for item in result["findings"] if item["category"] == "symlink"]
        paths = {item["path"] for item in symlinks}
        self.assertEqual(paths, {"link.txt", "linkdir"})
        self.assertFalse(any(item["category"] == "credential" for item in result["findings"]))
        self.assertEqual(result["files"], [])
        self.assertNotIn(secret, json.dumps(result, ensure_ascii=False))

    def test_scan_is_read_only_and_skips_vcs_dir(self):
        target = self.write("a.txt", "plain\n")
        (self.source / ".git").mkdir()
        (self.source / ".git" / "config").write_text('[remote "origin"]\n\turl = git@github.com:me/secret.git\n', encoding="utf-8")
        before = target.stat().st_mtime_ns
        result = wf_share.scan_directory(self.source)
        self.assertTrue(result["ok"])
        self.assertEqual(target.stat().st_mtime_ns, before)
        self.assertEqual(sorted(p.name for p in self.source.iterdir()), [".git", "a.txt"])
        self.assertTrue(any(item["reason"] == "vcs_dir" for item in result["skipped"]))

    def test_scan_missing_source_returns_2(self):
        code, _, err = self.run_main(["scan", str(self.base / "missing")])
        self.assertEqual(code, 2)
        self.assertIn("跑不动", err)

    # ---------- export ----------

    def test_export_copies_only_whitelisted_files(self):
        self.write("README.md", "# demo\n")
        self.write("docs/guide.md", "guide\n")
        self.write("docs/internal.md", "not listed\n")
        dest = self.base / "out"
        code, out, _ = self.run_main(
            ["export", str(self.source), str(dest), "--file", "README.md", "--file", "docs/guide.md", "--json"]
        )
        self.assertEqual(code, 0, out)
        result = json.loads(out)
        self.assertEqual(result["count"], 2)
        self.assertEqual(sorted(p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file()), ["README.md", "docs/guide.md"])
        self.assertFalse((dest / "docs" / "internal.md").exists())

    def test_export_accepts_existing_empty_directory(self):
        self.write("README.md", "# demo\n")
        dest = self.base / "empty"
        dest.mkdir()
        result = wf_share.export_files(self.source, dest, ["README.md"])
        self.assertEqual(result["count"], 1)
        self.assertTrue((dest / "README.md").is_file())

    def test_export_rejects_non_empty_destination(self):
        self.write("README.md", "# demo\n")
        dest = self.base / "out"
        dest.mkdir()
        (dest / "old.txt").write_text("old\n", encoding="utf-8")
        with self.assertRaises(wf_share.ShareRejected):
            wf_share.export_files(self.source, dest, ["README.md"])
        self.assertFalse((dest / "README.md").exists())
        self.assertEqual((dest / "old.txt").read_text(encoding="utf-8"), "old\n")

    def test_export_rejects_destination_inside_source(self):
        self.write("README.md", "# demo\n")
        with self.assertRaises(wf_share.ShareRejected):
            wf_share.export_files(self.source, self.source / "out", ["README.md"])
        self.assertFalse((self.source / "out").exists())

    def test_export_rejects_out_of_bounds_entries(self):
        (self.base / "outside.txt").write_text("outside\n", encoding="utf-8")
        self.write("README.md", "# demo\n")
        for entry in ["../outside.txt", "docs/../../outside.txt", "/etc/passwd", "C:/Windows/win.ini", "docs\\guide.md", "./README.md", ".git/config", "a//b.md"]:
            with self.subTest(entry=entry):
                dest = self.base / f"out-{abs(hash(entry))}"
                with self.assertRaises(wf_share.ShareRejected):
                    wf_share.export_files(self.source, dest, [entry])
                self.assertFalse(dest.exists())

    def test_export_rejects_sensitive_content_and_writes_nothing(self):
        self.write("README.md", "# demo\n")
        secret = "sk-" + "Q1w" * 10
        self.write("docs/leak.md", f"token {secret}\n")
        dest = self.base / "out"
        with self.assertRaises(wf_share.ShareRejected) as ctx:
            wf_share.export_files(self.source, dest, ["README.md", "docs/leak.md"])
        self.assertNotIn(secret, str(ctx.exception))
        self.assertFalse(dest.exists())

    def test_export_rejects_personal_config_name_and_missing_file(self):
        self.write(".env", "PUBLIC=1\n")
        self.write("docs/id_rsa", "not really a key\n")
        dest = self.base / "out"
        for entry in [".env", "docs/id_rsa", "docs/missing.md"]:
            with self.subTest(entry=entry):
                with self.assertRaises(wf_share.ShareRejected):
                    wf_share.export_files(self.source, dest, [entry])
                self.assertFalse(dest.exists())

    def test_export_rejects_symlink_file_and_symlink_directory(self):
        self.write("README.md", "# demo\n")
        outside = self.base / "outside"
        outside.mkdir()
        (outside / "plain.md").write_text("plain\n", encoding="utf-8")
        if not make_symlink(outside / "plain.md", self.source / "linked.md"):
            self.skipTest("当前环境不能创建符号链接")
        make_symlink(outside, self.source / "linkeddir")
        dest = self.base / "out"
        for entry in ["linked.md", "linkeddir/plain.md"]:
            with self.subTest(entry=entry):
                with self.assertRaises(wf_share.ShareRejected):
                    wf_share.export_files(self.source, dest, [entry])
                self.assertFalse(dest.exists())

    def test_export_requires_whitelist_and_source(self):
        dest = self.base / "out"
        with self.assertRaises(wf_share.ShareRejected):
            wf_share.export_files(self.source, dest, [])
        self.assertFalse(dest.exists())
        code, _, _ = self.run_main(["export", str(self.base / "missing"), str(dest), "--file", "README.md"])
        self.assertEqual(code, 2)

    def test_export_cli_rejection_returns_1_without_secret(self):
        self.write("README.md", "# demo\n")
        secret = "ghp_" + "A1b2C3d4E5" * 3
        self.write("docs/leak.md", f"gh {secret}\n")
        dest = self.base / "out"
        code, out, err = self.run_main(["export", str(self.source), str(dest), "--file", "docs/leak.md"])
        self.assertEqual(code, 1)
        self.assertNotIn(secret, out + err)
        self.assertFalse(dest.exists())


if __name__ == "__main__":
    unittest.main()
