"""wf.py 的回归测试。

运行：py -3 -m unittest discover -s scripts -p "test_*.py"

重点覆盖 skill_version 的两个失效模式：
1. 大 SKILL.md 上的正则回溯（hana-app-creator 的 147 KB 文件曾直接卡死）；
2. frontmatter 的各种写法（引号、裸值、空块、未闭合）。
"""

import importlib.util
import tempfile
import time
import unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name("wf.py")
SPEC = importlib.util.spec_from_file_location("wf_under_test", SCRIPT)
wf = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(wf)


class SkillVersionTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, content: str) -> Path:
        skill = self.root / "skill"
        skill.mkdir(exist_ok=True)
        (skill / "SKILL.md").write_text(content, encoding="utf-8")
        return skill

    def test_quoted_version(self):
        skill = self.write('---\nmetadata:\n  version: "1.2.3"\n---\n')
        self.assertEqual(wf.skill_version(skill), "1.2.3")

    def test_single_quoted_version(self):
        skill = self.write("---\nmetadata:\n  version: '0.10.0'\n---\n")
        self.assertEqual(wf.skill_version(skill), "0.10.0")

    def test_bare_version(self):
        skill = self.write("---\nmetadata:\n  version: 2.0.1\n---\n")
        self.assertEqual(wf.skill_version(skill), "2.0.1")

    def test_version_after_other_metadata_fields(self):
        skill = self.write(
            "---\nname: a\nmetadata:\n"
            "  default-enabled: false\n"
            "  icon: assets/icon.png\n"
            '  version: "0.9.9"\n'
            "---\n"
        )
        self.assertEqual(wf.skill_version(skill), "0.9.9")

    def test_top_level_version_is_not_metadata_version(self):
        skill = self.write("---\nversion: 9.9.9\nmetadata:\n  icon: x.png\n---\n")
        self.assertEqual(wf.skill_version(skill), "")

    def test_missing_metadata(self):
        skill = self.write("---\nname: a\ndescription: b\n---\n")
        self.assertEqual(wf.skill_version(skill), "")

    def test_missing_frontmatter(self):
        skill = self.write("# title\n\nbody\n")
        self.assertEqual(wf.skill_version(skill), "")

    def test_unterminated_frontmatter(self):
        skill = self.write('---\nmetadata:\n  version: "1.0.0"\n')
        self.assertEqual(wf.skill_version(skill), "")

    def test_empty_metadata_block(self):
        skill = self.write("---\nmetadata:\nname: b\n---\n")
        self.assertEqual(wf.skill_version(skill), "")

    def test_huge_file_does_not_backtrack(self):
        """回归：147 KB 级的 SKILL.md 曾让正则指数级回溯。"""
        body = "\n".join(
            f"## section {i}\n\nprose mentioning metadata: and version: noise."
            for i in range(4000)
        )
        content = (
            '---\nname: big\ndescription: "big"\nmetadata:\n'
            '  version: "0.10.0"\n---\n\n' + body + "\n"
        )
        self.assertGreater(len(content), 200_000)
        skill = self.write(content)

        started = time.time()
        version = wf.skill_version(skill)
        elapsed = time.time() - started

        self.assertEqual(version, "0.10.0")
        self.assertLess(elapsed, 0.5, f"took {elapsed:.2f}s, likely backtracking again")


if __name__ == "__main__":
    unittest.main(verbosity=2)
