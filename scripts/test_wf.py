"""wf.py 的回归测试。

运行：py -3 -m unittest discover -s scripts -p "test_*.py"

重点覆盖 skill_version 的两个失效模式：
1. 大 SKILL.md 上的正则回溯（hana-app-creator 的 147 KB 文件曾直接卡死）；
2. frontmatter 的各种写法（引号、裸值、空块、未闭合）。
"""

import importlib.util
import argparse
import contextlib
import io
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).with_name("wf.py")
SPEC = importlib.util.spec_from_file_location("wf_under_test", SCRIPT)
wf = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(wf)

FACTORY = Path(__file__).with_name("wf_factory.py")
FACTORY_SPEC = importlib.util.spec_from_file_location("wf_factory_under_test", FACTORY)
wf_factory = importlib.util.module_from_spec(FACTORY_SPEC)
FACTORY_SPEC.loader.exec_module(wf_factory)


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


class BundleSourceGuardTest(unittest.TestCase):
    def test_github_source_is_rejected(self):
        record = {
            "name": "oil-plan",
            "source": {"kind": "github", "repo": "oil-oil/oil-dev-skills"},
        }
        error = wf.bundle_guard_error(record, snapshot=False)
        self.assertIn("oil-oil/oil-dev-skills", error)
        self.assertIn("--snapshot", error)

    def test_snapshot_allows_github_source(self):
        record = {
            "name": "oil-plan",
            "source": {"kind": "github", "repo": "oil-oil/oil-dev-skills"},
        }
        self.assertEqual(wf.bundle_guard_error(record, snapshot=True), "")

    def test_local_source_is_allowed(self):
        record = {"name": "local-tool", "source": {"kind": "local"}}
        self.assertEqual(wf.bundle_guard_error(record, snapshot=False), "")

    def test_check_flags_bundled_github_entry(self):
        entry = {
            "name": "oil-plan",
            "mode": "bundle",
            "source": {"kind": "github", "repo": "oil-oil/oil-dev-skills"},
        }
        self.assertIn("却内置", wf.entry_bundle_problem(entry))

    def test_check_flags_custom_vendor_entry(self):
        entry = {
            "name": "dsh-plugin-authoring",
            "mode": "inline",
            "source": {"kind": "github", "repo": "DEVbyQIN/dsh-plugin-kit"},
            "vendor": {"dir": "vendor/dsh-plugin-authoring"},
        }
        self.assertIn("却内置", wf.entry_bundle_problem(entry))

    def test_check_accepts_explicit_snapshot(self):
        entry = {
            "name": "oil-plan",
            "mode": "bundle",
            "source": {"kind": "github", "repo": "oil-oil/oil-dev-skills"},
            "snapshot": True,
        }
        self.assertEqual(wf.entry_bundle_problem(entry), "")

    def test_check_ignores_plain_inline_github_entry(self):
        entry = {
            "name": "bilibili-skill",
            "mode": "inline",
            "source": {"kind": "github", "repo": "justinzm/bilibili_skill"},
        }
        self.assertEqual(wf.entry_bundle_problem(entry), "")


class WorkflowPathTest(unittest.TestCase):
    """build --root 生成到技能目录外时，检查需要按路径定位工作流。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_need_wf_accepts_directory_path(self):
        wf_dir = self.root / "wf-demo"
        wf_dir.mkdir()
        (wf_dir / "sources.json").write_text(
            '{"workflow": "wf-demo", "sources": []}', encoding="utf-8"
        )
        self.assertEqual(wf.need_wf(str(wf_dir)), wf_dir.resolve())

    def test_need_wf_rejects_directory_without_sources(self):
        wf_dir = self.root / "not-a-workflow"
        wf_dir.mkdir()
        with self.assertRaises(SystemExit):
            wf.need_wf(str(wf_dir))


class BundleDirTest(unittest.TestCase):
    def test_bundle_dir_of(self):
        with tempfile.TemporaryDirectory() as tmp:
            wf_dir = Path(tmp)
            (wf_dir / "vendor" / "dep").mkdir(parents=True)
            entry = {"mode": "bundle", "bundle": {"dir": "vendor/dep"}}
            self.assertEqual(wf.bundle_dir_of(wf_dir, entry), wf_dir / "vendor" / "dep")
            missing = {"mode": "bundle", "bundle": {"dir": "vendor/missing"}}
            self.assertIsNone(wf.bundle_dir_of(wf_dir, missing))


class GrowthCheckTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, relative: str, count: int) -> None:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(f"line{i}" for i in range(count)), encoding="utf-8")

    def test_flags_long_playbook(self):
        self.write("references/playbook.md", 301)
        notes = wf.check_growth(self.root)
        self.assertTrue(any("[体量]" in note and "playbook.md" in note for note in notes))

    def test_quiet_below_limits(self):
        self.write("SKILL.md", 100)
        self.write("references/playbook.md", 200)
        self.write("references/habits.md", 80)
        self.assertEqual(wf.check_growth(self.root), [])


class HistoryTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_append_history(self):
        wf_dir = self.root / "wf-demo"
        wf_dir.mkdir()
        (wf_dir / "sources.json").write_text(
            json.dumps({"workflow": "wf-demo", "sources": []}),
            encoding="utf-8",
        )
        wf.append_history(wf_dir, "0.1.1", "修了 X\n第二行")
        data = json.loads((wf_dir / "sources.json").read_text(encoding="utf-8"))
        self.assertEqual(data["workflow"], "wf-demo")
        self.assertEqual(data["history"][0]["version"], "0.1.1")
        self.assertEqual(data["history"][0]["reason"], "修了 X 第二行")
        self.assertFalse((wf_dir / "CHANGELOG.md").exists())

        wf.append_history(wf_dir, "0.1.2", "补了 Y")
        data = json.loads((wf_dir / "sources.json").read_text(encoding="utf-8"))
        self.assertEqual(len(data["history"]), 2)
        self.assertEqual(data["history"][1]["version"], "0.1.2")

    def test_append_history_without_sources(self):
        wf_dir = self.root / "plain"
        wf_dir.mkdir()
        self.assertIsNone(wf.append_history(wf_dir, "0.1.1", "x"))
        self.assertFalse((wf_dir / "CHANGELOG.md").exists())


class ConstraintCheckTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, content: str) -> Path:
        wf_dir = self.root / "wf-demo"
        (wf_dir / "references").mkdir(parents=True, exist_ok=True)
        (wf_dir / "SKILL.md").write_text(
            "## 重点强调与约束\n\n见 [constraints.md](references/constraints.md)。\n",
            encoding="utf-8",
        )
        (wf_dir / "references" / "constraints.md").write_text(content, encoding="utf-8")
        return wf_dir

    def test_valid_constraint_passes(self):
        wf_dir = self.write(
            "## C1 提交前跑测试\n"
            "- 触发：提交前\n"
            "- 必须：跑测试\n"
            "- 违反：不提交\n"
            "- 执行：`scripts/check.py`\n"
            "- 证据：退出码\n"
        )
        notes, blocking = wf.check_constraints(wf_dir)
        self.assertEqual(blocking, 0)
        self.assertEqual(notes, [])

    def test_missing_enforcement_blocks(self):
        wf_dir = self.write(
            "## C1 提交前跑测试\n"
            "- 触发：提交前\n"
            "- 必须：跑测试\n"
            "- 违反：不提交\n"
            "- 证据：退出码\n"
        )
        notes, blocking = wf.check_constraints(wf_dir)
        self.assertGreaterEqual(blocking, 1)
        self.assertTrue(any("执行" in note for note in notes))

    def test_vague_enforcement_blocks(self):
        wf_dir = self.write(
            "## C1 提交前跑测试\n"
            "- 触发：提交前\n"
            "- 必须：跑测试\n"
            "- 违反：不提交\n"
            "- 执行：注意一下\n"
            "- 证据：退出码\n"
        )
        notes, blocking = wf.check_constraints(wf_dir)
        self.assertGreaterEqual(blocking, 1)
        self.assertTrue(any("不可验证" in note for note in notes))


class ScaffoldContractTest(unittest.TestCase):
    def test_new_skill_links_constraints_governance_and_maintenance(self):
        text = wf.new_skill_md("wf-demo", "演示")
        for heading in ("## 重点强调与约束", "## 文件治理", "## 维护与治理"):
            self.assertIn(heading, text)
        self.assertIn("references/constraints.md", text)

    def test_new_constraints_have_executable_fields(self):
        text = wf.new_constraints("演示")
        for cid in ("C1", "C2", "C3"):
            self.assertIn(f"## {cid} ", text)
        for field in ("触发", "必须", "违反", "执行", "证据"):
            self.assertIn(f"- {field}：", text)

    def test_factory_defaults_to_constraints(self):
        text = wf_factory.render_skill_md(
            {"name": "wf-demo", "title": "演示", "stages": [], "triggers": ["演示"], "exclusions": ["无关"]}
        )
        self.assertIn("## 重点强调与约束", text)
        self.assertIn("references/constraints.md", text)

    def test_factory_renders_non_goals(self):
        spec = {
            "name": "wf-demo",
            "title": "演示",
            "summary": "摘要",
            "stages": [],
            "triggers": ["演示"],
            "exclusions": ["无关"],
            "non_goals": ["本期不做 A"],
        }
        for text in (
            wf_factory.render_skill_md(spec),
            wf_factory.render_playbook(spec),
            wf_factory.render_readme(spec),
        ):
            self.assertIn("本期不做", text)
            self.assertIn("本期不做 A", text)

    def test_new_skill_has_non_goals_placeholder(self):
        self.assertIn("## 本期不做", wf.new_skill_md("wf-demo", "演示"))

class VersionCarryTest(unittest.TestCase):
    def test_patch_99_carries_to_minor(self):
        self.assertEqual(wf.policy_bump_level("0.1.99", "patch"), "minor")

    def test_patch_98_stays_patch(self):
        self.assertEqual(wf.policy_bump_level("0.1.98", "patch"), "patch")

    def test_explicit_minor_is_kept(self):
        self.assertEqual(wf.policy_bump_level("0.1.10", "minor"), "minor")


class DigestMetadataTest(unittest.TestCase):
    def test_metadata_changes_do_not_trigger_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "SKILL.md").write_text("# demo\n", encoding="utf-8")
            (root / "sources.json").write_text('{"version": 1}\n', encoding="utf-8")
            before, _ = wf.skill_digest(root)
            (root / "sources.json").write_text('{"version": 2}\n', encoding="utf-8")
            after_metadata, _ = wf.skill_digest(root)
            self.assertEqual(before, after_metadata)
            (root / "SKILL.md").write_text("# demo changed\n", encoding="utf-8")
            after_skill, _ = wf.skill_digest(root)
            self.assertNotEqual(before, after_skill)


class ManagementTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def make_wf(self, schema=None, maker=None, reviewed=None) -> Path:
        wf_dir = self.root / "wf-demo"
        (wf_dir / "references").mkdir(parents=True, exist_ok=True)
        (wf_dir / "SKILL.md").write_text(
            '---\nname: wf-demo\nmetadata:\n  version: "0.1.0"\n---\n\n# Demo\n',
            encoding="utf-8",
        )
        data = {
            "workflow": "wf-demo",
            "title": "Demo",
            "status": "active",
            "sources": [],
        }
        if schema is not None:
            data["schema"] = schema
        if maker is not None:
            data["maker"] = maker
        if reviewed is not None:
            data["reviewed"] = reviewed
        (wf_dir / "sources.json").write_text(json.dumps(data), encoding="utf-8")
        return wf_dir

    def test_schema_constant_matches_factory(self):
        self.assertEqual(wf.WF_SCHEMA, wf_factory.WORKFLOW_SCHEMA)

    def test_audit_marks_old_schema_for_refresh(self):
        wf_dir = self.make_wf(schema=1)
        row = wf.audit_workflow(wf_dir)
        self.assertEqual(row["state"], "待刷新")
        self.assertEqual(row["schema"], 1)

    def test_audit_marks_unstamped_current_schema(self):
        wf_dir = self.make_wf(schema=wf.WF_SCHEMA)
        row = wf.audit_workflow(wf_dir)
        self.assertEqual(row["state"], "待盖章")

    def test_audit_flags_stale_review(self):
        wf_dir = self.make_wf(
            schema=wf.WF_SCHEMA, maker=wf.maker_version(), reviewed="2020-01-01"
        )
        row = wf.audit_workflow(wf_dir)
        self.assertEqual(row["state"], "有提示")
        self.assertTrue(any(note.startswith("[审阅]") for note in row["notes"]))
        self.assertGreater(row["review_age_days"], wf.REVIEW_DAYS)

    def test_review_age_days_handles_missing_or_bad(self):
        self.assertIsNone(wf.review_age_days(""))
        self.assertIsNone(wf.review_age_days("not-a-date"))

    def test_usability_report_collects_signals(self):
        wf_dir = self.make_wf(schema=wf.WF_SCHEMA, maker=wf.maker_version())
        (wf_dir / "SKILL.md").write_text(
            '---\nname: wf-demo\ndescription: "Demo。不用于 X。"\n'
            'metadata:\n  version: "0.1.0"\n---\n\n'
            "## 阶段\n\n| 阶段 | 做什么 |\n| --- | --- |\n| 1 | 测试 |\n",
            encoding="utf-8",
        )
        (wf_dir / "references" / "playbook.md").write_text(
            "## 1 测试\n\n判据：通过。\n停点：无。\n", encoding="utf-8"
        )
        report = wf.usability_report(wf_dir)
        self.assertEqual(report["stages"], 1)
        self.assertEqual(report["stage_gaps"], 0)
        self.assertTrue(report["has_exclude"])
        self.assertGreaterEqual(report["judges"], 1)
        self.assertTrue(report["trials"])
        self.assertTrue(report["warnings"])

    def test_usability_reads_split_stage_files(self):
        wf_dir = self.make_wf(schema=wf.WF_SCHEMA, maker=wf.maker_version())
        (wf_dir / "SKILL.md").write_text(
            '---\nname: wf-demo\ndescription: "Demo。不用于 X。"\n'
            'metadata:\n  version: "0.1.0"\n---\n\n'
            "## 阶段\n\n| 阶段 | 做什么 |\n| --- | --- |\n| 1 | 测试 |\n",
            encoding="utf-8",
        )
        (wf_dir / "references" / "playbook.md").write_text(
            "# 阶段索引\n\n- [阶段 1](stages/1.md)\n", encoding="utf-8"
        )
        stages = wf_dir / "references" / "stages"
        stages.mkdir()
        (stages / "1.md").write_text(
            "## 阶段 1 测试\n\n判据：通过。\n停点：无。\n", encoding="utf-8"
        )
        report = wf.usability_report(wf_dir)
        self.assertEqual(report["stages"], 1)
        self.assertEqual(report["stage_gaps"], 0)
        self.assertGreaterEqual(report["judges"], 1)

    def test_stamp_records_maker_schema_and_history(self):
        wf_dir = self.make_wf(schema=1)
        result = wf.stamp_workflow(wf_dir, "确认过没有新问题")
        self.assertTrue(result["stamped"])
        data = json.loads((wf_dir / "sources.json").read_text(encoding="utf-8"))
        self.assertEqual(data["schema"], wf.WF_SCHEMA)
        self.assertEqual(data["maker"], wf.maker_version())
        self.assertTrue(data["reviewed"])
        self.assertIn("确认过没有新问题", data["history"][0]["reason"])
        self.assertEqual(wf.audit_workflow(wf_dir)["state"], "正常")

    def test_stamp_refuses_blocking_constraint(self):
        wf_dir = self.make_wf(schema=1)
        (wf_dir / "SKILL.md").write_text(
            "---\nname: wf-demo\nmetadata:\n  version: \"0.1.0\"\n---\n\n"
            "## 重点强调与约束\n\n见 [constraints.md](references/constraints.md)。\n",
            encoding="utf-8",
        )
        (wf_dir / "references" / "constraints.md").write_text(
            "## C1 缺字段\n- 触发：提交前\n", encoding="utf-8"
        )
        result = wf.stamp_workflow(wf_dir, "不该通过")
        self.assertFalse(result["stamped"])
        self.assertGreaterEqual(result["blocking"], 1)


class DependencySourceTest(unittest.TestCase):
    def test_local_only_source_is_a_gap(self):
        entry = {"name": "demo", "source": {"kind": "local", "root": "shared", "rel": "demo"}}
        self.assertIn("只登记了本机路径", wf.source_gap(entry))

    def test_repo_url_install_and_private_are_complete(self):
        for source in (
            {"kind": "github", "repo": "owner/repo"},
            {"kind": "url", "url": "https://example.com/demo"},
            {"kind": "local", "install": "npx --yes skills add owner/repo"},
            {"kind": "local", "private": True},
            {"kind": "plugin", "provider": "demo"},
        ):
            with self.subTest(source=source):
                self.assertEqual(wf.source_gap({"name": "demo", "source": source}), "")

    def test_install_command_prefers_explicit_and_github(self):
        self.assertEqual(
            wf.install_command({"name": "demo", "source": {"install": "custom install"}}),
            "custom install",
        )
        command = wf.install_command(
            {"name": "demo", "source": {"kind": "github", "repo": "owner/repo", "subpath": "skills/demo"}}
        )
        self.assertIn("npx --yes skills add owner/repo", command)
        self.assertIn("--skill demo", command)
        self.assertIn("未登记来源", wf.install_command({"name": "demo", "source": {"kind": "local"}}))

    def test_render_env_surfaces_source_gaps(self):
        with tempfile.TemporaryDirectory() as tmp:
            wf_dir = Path(tmp)
            data = {
                "workflow": "wf-demo",
                "sources": [
                    {"name": "demo", "mode": "reference", "source": {"kind": "local", "root": "shared", "rel": "demo"}}
                ],
                "system": [{"name": "Python", "purpose": "test", "check": "py -3 --version"}],
            }
            text, _ = wf.render_env(wf_dir, data)
            self.assertIn("来源缺失", text)
            self.assertIn("check_deps.py --bootstrap", text)
            self.assertIn("Python", text)


class DependencyCommandTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def make_wf(self) -> Path:
        wf_dir = self.root / "wf-demo"
        wf_dir.mkdir()
        data = {
            "workflow": "wf-demo",
            "status": "active",
            "sources": [],
            "system": [
                {
                    "name": "Python",
                    "purpose": "test",
                    "check": f'"{sys.executable}" --version',
                    "install": f'"{sys.executable}" --version',
                    "url": "https://www.python.org/downloads/",
                }
            ],
        }
        (wf_dir / "sources.json").write_text(json.dumps(data), encoding="utf-8")
        return wf_dir

    def args(self, wf_dir: Path, **overrides):
        values = {
            "workflow": str(wf_dir),
            "emit": False,
            "json": False,
            "bootstrap": False,
            "force": False,
            "need": None,
            "offline": True,
            "no_run": False,
            "timeout": 10,
            "fix": False,
            "upgrade": False,
            "yes": True,
            "portable": False,
            "quiet": False,
            "verbose": False,
        }
        values.update(overrides)
        return argparse.Namespace(**values)

    def run_deps(self, wf_dir: Path, **overrides):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = wf.cmd_deps(self.args(wf_dir, **overrides))
        return code, output.getvalue()

    def test_bootstrap_writes_state_and_skips_next_run(self):
        wf_dir = self.make_wf()
        with mock.patch.object(wf, "state_dir", lambda: self.root / "state"):
            first_code, first_output = self.run_deps(wf_dir, bootstrap=True)
            self.assertEqual(first_code, 0)
            self.assertIn("依赖齐全", first_output)
            self.assertTrue(list((self.root / "state").glob("wf-demo-*.json")))
            with mock.patch.object(wf, "dependency_rows", wraps=wf.dependency_rows) as rows_mock:
                second_code, second_output = self.run_deps(wf_dir, bootstrap=True)
                self.assertEqual(second_code, 0)
                self.assertEqual(rows_mock.call_count, 0)
            self.assertIn("环境已就绪", second_output)

    def test_need_existing_and_unknown(self):
        wf_dir = self.make_wf()
        code, output = self.run_deps(wf_dir, need=["Python"])
        self.assertEqual(code, 0)
        self.assertIn("正常", output)
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors):
            code, _ = self.run_deps(wf_dir, need=["nope"])
        self.assertEqual(code, 2)
        self.assertIn("没有找到依赖", errors.getvalue())

    def test_portable_checker_compiles_and_has_smart_modes(self):
        source = wf.portable_checker_source()
        compile(source, "check_deps.py", "exec")
        for token in ("--bootstrap", "--need", "--portable", "结论：", "退出码"):
            self.assertIn(token, source)

    def test_link_can_register_missing_skill_with_repo(self):
        wf_dir = self.make_wf()
        args = argparse.Namespace(
            workflow=str(wf_dir),
            skill="demo",
            mode="reference",
            provider=None,
            uses="test",
            credentials=None,
            config=None,
            config_where=None,
            config_status=None,
            repo="owner/repo",
            subpath="skills/demo",
            url=None,
            install=None,
            source_version="v1.2.3",
            private=False,
            json=True,
        )
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = wf.cmd_link(args)
        self.assertEqual(code, 0)
        data = json.loads((wf_dir / "sources.json").read_text(encoding="utf-8"))
        source = data["sources"][0]["source"]
        self.assertEqual(source["repo"], "owner/repo")
        self.assertEqual(source["subpath"], "skills/demo")
        self.assertEqual(source["version"], "v1.2.3")


class VersionParseTest(unittest.TestCase):
    def test_v_prefix_is_stripped(self):
        self.assertEqual(wf.extract_version("v24.13.1"), "24.13.1")
        self.assertTrue(wf.version_matches("22+", "v24.13.1"))

    def test_plain_tool_output(self):
        self.assertEqual(wf.extract_version("LibreOffice 24.8.4"), "24.8.4")


class SourceGapTest(unittest.TestCase):
    def test_bundle_is_reproducible(self):
        entry = {"name": "demo", "mode": "bundle", "source": {"kind": "library"}}
        self.assertEqual(wf.source_gap(entry), "")


class SopFolderTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.sops = self.root / "references" / "sops"
        self.sops.mkdir(parents=True)
        (self.root / "SKILL.md").write_text("# demo\n\nSOP 入口见 references/sops/index.md。\n", encoding="utf-8")
        (self.sops / "index.md").write_text("[live](live.md)\n\n模板见 _template.md。\n", encoding="utf-8")
        (self.sops / "_template.md").write_text("# 场景\n", encoding="utf-8")

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, relative: str, line_count: int) -> Path:
        path = self.sops / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("# x\n" + "line\n" * line_count, encoding="utf-8")
        return path

    def test_long_sop_without_folder_is_flagged(self):
        self.write("live.md", 151)
        notes = wf.check_sops(self.root)
        self.assertTrue(any("超过 150；建 sops/live/" in note for note in notes))

    def test_sop_folder_requires_index(self):
        self.write("live.md", 10)
        self.write("live/01-baseline.md", 10)
        notes = wf.check_sops(self.root)
        self.assertTrue(any("sops/live/ 缺 00-index.md" in note for note in notes))

    def test_folder_index_links_are_checked(self):
        self.write("live.md", 10)
        self.write("live/00-index.md", 3)
        (self.sops / "live" / "00-index.md").write_text("[missing](99-missing.md)\n", encoding="utf-8")
        notes = wf.check_sops(self.root)
        self.assertTrue(any("99-missing.md" in note for note in notes))

    def test_orphan_folder_is_flagged(self):
        self.write("live/00-index.md", 3)
        notes = wf.check_sops(self.root)
        self.assertTrue(any("没有同名 SOP 正文 live.md" in note for note in notes))

    def test_well_formed_folder_is_clean(self):
        self.write("live.md", 20)
        self.write("live/00-index.md", 3)
        (self.sops / "live" / "00-index.md").write_text("[baseline](01-baseline.md)\n", encoding="utf-8")
        self.write("live/01-baseline.md", 20)
        notes = wf.check_sops(self.root)
        self.assertFalse(any("sops/live/" in note for note in notes))


class TriggerOverlapTest(unittest.TestCase):
    def test_semantic_tokens_keep_cjk_bigrams_and_ascii(self):
        tokens = wf.semantic_tokens("做 Hana 扩展应用开发，不用于改文案")
        self.assertIn("hana", tokens)
        self.assertIn("扩展", tokens)
        self.assertIn("应用", tokens)
        self.assertNotIn("工作流", tokens)

    def test_trigger_scope_ignores_negative_boundary(self):
        self.assertEqual(wf.trigger_scope_text("做 A。不用于做 B。"), "做 A")

    def test_overlap_rows_ranks_shared_tokens(self):
        profiles = [
            {"name": "wf-a", "title": "A", "tokens": {"hana", "扩展", "应用"}},
            {"name": "wf-b", "title": "B", "tokens": {"hana", "扩展", "卡片"}},
            {"name": "wf-c", "title": "C", "tokens": {"pdf"}},
        ]
        rows = wf.overlap_rows(profiles, limit=2)
        self.assertEqual(rows[0]["rivals"][0]["name"], "wf-b")
        self.assertIn("hana", rows[0]["rivals"][0]["shared"])

    def test_trigger_phrases_stop_at_negative_boundary(self):
        phrases = wf.trigger_phrases(
            "做 Hana 扩展时先走这条。触发场景：做个 Hana 扩展、加个卡片。不用于只改文案。"
        )
        self.assertIn("做个 Hana 扩展", phrases)
        self.assertIn("加个卡片", phrases)
        self.assertFalse(any("只改文案" in item for item in phrases))

    def test_trigger_digest_is_stable(self):
        self.assertEqual(wf.trigger_digest("abc"), wf.trigger_digest("abc"))
        self.assertNotEqual(wf.trigger_digest("abc"), wf.trigger_digest("abcd"))


class TriggerEvalTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "SKILL.md").write_text(
            '---\nname: wf-demo\ndescription: "做个演示。触发场景：做演示。不用于写代码。"\n---\n',
            encoding="utf-8",
        )
        self.evals = self.root / "evals"
        self.evals.mkdir()

    def tearDown(self):
        self._tmp.cleanup()

    def write_eval(self, description_digest: str, positive=None, negative=None):
        payload = {
            "description_digest": description_digest,
            "positive": positive if positive is not None else ["做演示"],
            "negative": negative if negative is not None else ["写代码"],
        }
        (self.evals / "trigger-queries.json").write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8"
        )

    def test_stale_description_is_flagged(self):
        self.write_eval("sha256:old")
        notes = wf.trigger_eval_notes(self.root)
        self.assertTrue(any("早于当前 description" in note for note in notes))

    def test_missing_negative_is_flagged(self):
        description = "做个演示。触发场景：做演示。不用于写代码。"
        self.write_eval(wf.trigger_digest(description), negative=[])
        notes = wf.trigger_eval_notes(self.root)
        self.assertTrue(any("negative" in note for note in notes))


class DependencySyncAuditTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.wf_dir = self.root / "wf-demo"
        (self.wf_dir / "references").mkdir(parents=True)
        (self.wf_dir / "SKILL.md").write_text(
            '---\nname: wf-demo\nmetadata:\n  version: "0.1.0"\n---\n\n# Demo\n',
            encoding="utf-8",
        )

    def tearDown(self):
        self._tmp.cleanup()

    def write_sources(self, sources=None, system=None) -> dict:
        payload = {
            "workflow": "wf-demo",
            "title": "Demo",
            "status": "active",
            "updated": "2026-12-19",
            "sources": list(sources or []),
        }
        if system is not None:
            payload["system"] = system
        (self.wf_dir / "sources.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        return payload

    def sync_env(self) -> None:
        wf.refresh_env(self.wf_dir, quiet=True)

    def make_skill(self, version="1.0.0", body="原始内容") -> Path:
        path = self.root / "skills" / "dep-audit-sample"
        path.mkdir(parents=True, exist_ok=True)
        (path / "SKILL.md").write_text(
            f'---\nname: dep-audit-sample\nmetadata:\n  version: "{version}"\n---\n\n{body}\n',
            encoding="utf-8",
        )
        (path / "notes.md").write_text(f"notes {body}\n", encoding="utf-8")
        return path

    def reference_entry(self, skill: Path, version="1.0.0", **overrides) -> dict:
        digest, files = wf.skill_digest(skill)
        entry = {
            "name": "dep-audit-sample",
            "mode": "reference",
            "source": {
                "kind": "github",
                "repo": "owner/repo",
                "subpath": "skills/dep-audit-sample",
                "commit": "a" * 40,
                "version": version,
                "root": "shared",
                "rel": "dep-audit-sample",
            },
            "recorded": "2026-12-19",
            "uses": "审计测试",
            "digest": digest,
            "files": files,
        }
        entry.update(overrides)
        return entry

    def audit(self, skill: Path | None):
        if skill is None:
            return wf.dependency_sync_audit(self.wf_dir)
        with mock.patch.object(wf, "resolve_entry", return_value=skill):
            return wf.dependency_sync_audit(self.wf_dir)

    def test_clean_reference_passes(self):
        skill = self.make_skill()
        self.write_sources([self.reference_entry(skill)])
        self.sync_env()
        notes, blocking = self.audit(skill)
        self.assertEqual(notes, [])
        self.assertEqual(blocking, 0)

    def test_source_missing_blocks(self):
        skill = self.make_skill()
        entry = self.reference_entry(
            skill, source={"kind": "local", "root": "shared", "rel": "dep-audit-sample"}
        )
        self.write_sources([entry])
        self.sync_env()
        notes, blocking = self.audit(skill)
        self.assertTrue(any("来源缺失" in note for note in notes))
        self.assertGreaterEqual(blocking, 1)

    def test_repo_without_commit_or_version_blocks(self):
        skill = self.make_skill()
        entry = self.reference_entry(skill)
        entry["source"].pop("commit")
        entry["source"].pop("version")
        self.write_sources([entry])
        self.sync_env()
        notes, blocking = self.audit(skill)
        self.assertTrue(any("commit / version" in note for note in notes))
        self.assertGreaterEqual(blocking, 1)

    def test_version_mismatch_blocks(self):
        skill = self.make_skill(version="2.0.0")
        entry = self.reference_entry(skill, version="1.0.0")
        self.write_sources([entry])
        self.sync_env()
        notes, blocking = self.audit(skill)
        self.assertTrue(any("登记版本 1.0.0 与已装版本 2.0.0 不符" in note for note in notes))
        self.assertGreaterEqual(blocking, 1)

    def test_recorded_files_digest_contradiction_not_mutated(self):
        skill = self.make_skill()
        entry = self.reference_entry(skill)
        entry["files"]["SKILL.md"] = "sha256:" + "0" * 64
        self.write_sources([entry])
        self.sync_env()
        before = (self.wf_dir / "sources.json").read_bytes()
        notes, blocking = self.audit(skill)
        self.assertTrue(any("files 与 digest 不一致" in note for note in notes))
        self.assertGreaterEqual(blocking, 1)
        self.assertEqual((self.wf_dir / "sources.json").read_bytes(), before)

    def test_installed_drift_blocks_without_trusting_new_digest(self):
        skill = self.make_skill()
        entry = self.reference_entry(skill)
        self.write_sources([entry])
        self.sync_env()
        original_digest = entry["digest"]
        (skill / "notes.md").write_text("被改过\n", encoding="utf-8")
        before = (self.wf_dir / "sources.json").read_bytes()
        notes, blocking = self.audit(skill)
        self.assertTrue(any("已装文件已漂移" in note for note in notes))
        self.assertGreaterEqual(blocking, 1)
        self.assertEqual((self.wf_dir / "sources.json").read_bytes(), before)
        data = json.loads((self.wf_dir / "sources.json").read_text(encoding="utf-8"))
        self.assertEqual(data["sources"][0]["digest"], original_digest)
        notes_again, _ = self.audit(skill)
        self.assertTrue(any("已装文件已漂移" in note for note in notes_again))

    def test_environment_mismatch_and_env_digest_are_flagged(self):
        skill = self.make_skill()
        self.write_sources([self.reference_entry(skill)])
        self.sync_env()
        env_path = self.wf_dir / "references" / "environment.md"
        env_path.write_text(env_path.read_text(encoding="utf-8") + "\n手改\n", encoding="utf-8")
        notes, blocking = self.audit(skill)
        self.assertTrue(any("environment.md 与当前登记" in note for note in notes))
        self.assertTrue(any("env_digest 不符" in note for note in notes))
        self.assertGreaterEqual(blocking, 2)

    def test_registration_change_without_env_refresh_is_flagged(self):
        skill = self.make_skill()
        self.write_sources([self.reference_entry(skill)])
        self.sync_env()
        data = json.loads((self.wf_dir / "sources.json").read_text(encoding="utf-8"))
        data["sources"][0]["uses"] = "换了用途但没刷新清单"
        (self.wf_dir / "sources.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        notes, blocking = self.audit(skill)
        self.assertTrue(any("environment.md 与当前登记" in note for note in notes))
        self.assertGreaterEqual(blocking, 1)

    def test_legacy_sources_without_env_digest_still_sync(self):
        skill = self.make_skill()
        entry = self.reference_entry(skill)
        self.write_sources([entry])
        self.sync_env()
        data = json.loads((self.wf_dir / "sources.json").read_text(encoding="utf-8"))
        data.pop("env_digest", None)
        (self.wf_dir / "sources.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        notes, blocking = self.audit(skill)
        self.assertEqual((notes, blocking), ([], 0))

    def test_legacy_entry_without_digest_is_reported(self):
        skill = self.make_skill()
        entry = self.reference_entry(skill)
        entry.pop("digest")
        entry.pop("files")
        self.write_sources([entry])
        self.sync_env()
        notes, blocking = self.audit(skill)
        self.assertTrue(any("缺摘要证据" in note for note in notes))
        self.assertGreaterEqual(blocking, 1)

    def test_system_dependency_evidence(self):
        self.write_sources([], system=[{"name": "LibreOffice"}])
        self.sync_env()
        notes, blocking = self.audit(None)
        self.assertTrue(any("缺安装方式或来源网址" in note for note in notes))
        self.assertTrue(any("缺检查命令" in note for note in notes))
        self.assertTrue(any("缺版本（version）" in note for note in notes))
        self.assertGreaterEqual(blocking, 3)

    def test_bundle_distinguished_from_reference(self):
        vendor = self.wf_dir / "vendor" / "dep-bundle"
        vendor.mkdir(parents=True)
        (vendor / "ENTRY.md").write_text("# bundled\n", encoding="utf-8")
        bundle_digest, _ = wf.skill_digest(vendor)
        entry = {
            "name": "dep-bundle",
            "mode": "bundle",
            "source": {"kind": "local"},
            "recorded": "2026-12-19",
            "uses": "内置测试",
            "digest": "sha256:" + "1" * 64,
            "bundle": {
                "dir": "vendor/dep-bundle",
                "entry": "ENTRY.md",
                "digest": bundle_digest,
            },
        }
        self.write_sources([entry])
        self.sync_env()
        notes, blocking = self.audit(None)
        self.assertEqual((notes, blocking), ([], 0))
        (vendor / "ENTRY.md").write_text("# changed\n", encoding="utf-8")
        notes, blocking = self.audit(None)
        self.assertTrue(any("内置副本文件与登记摘要不一致" in note for note in notes))
        self.assertGreaterEqual(blocking, 1)

    def test_bundle_missing_dir_and_github_snapshot_rule(self):
        entry = {
            "name": "dep-bundle",
            "mode": "bundle",
            "source": {"kind": "github", "repo": "owner/repo", "commit": "b" * 40},
            "recorded": "2026-12-19",
            "uses": "内置来源",
            "digest": "sha256:" + "1" * 64,
            "bundle": {"dir": "vendor/dep-bundle", "entry": "ENTRY.md", "digest": "sha256:" + "2" * 64},
        }
        self.write_sources([entry])
        self.sync_env()
        notes, blocking = self.audit(None)
        self.assertTrue(any("内置副本目录丢失" in note for note in notes))
        self.assertTrue(any("却内置" in note for note in notes))
        self.assertFalse(any("来源缺失" in note for note in notes))
        self.assertGreaterEqual(blocking, 1)

    def bump_args(self, target: Path):
        return argparse.Namespace(target=str(target), level="patch", write=True, reason="测试", json=False)

    def test_bump_refuses_when_environment_stale(self):
        skill = self.make_skill()
        self.write_sources([self.reference_entry(skill)])
        self.sync_env()
        env_path = self.wf_dir / "references" / "environment.md"
        env_path.write_text(env_path.read_text(encoding="utf-8") + "\n手改\n", encoding="utf-8")
        output = io.StringIO()
        with mock.patch.object(wf, "run_creator_script") as creator:
            with contextlib.redirect_stdout(output):
                code = wf.cmd_bump(self.bump_args(self.wf_dir))
        self.assertEqual(code, 1)
        creator.assert_not_called()
        self.assertIn("bump 未写入", output.getvalue())
        self.assertIn("0.1.0", (self.wf_dir / "SKILL.md").read_text(encoding="utf-8"))

    def test_bump_without_sources_runs_as_before(self):
        plain = self.root / "plain-skill"
        plain.mkdir()
        (plain / "SKILL.md").write_text(
            '---\nname: plain-skill\nmetadata:\n  version: "0.1.0"\n---\n', encoding="utf-8"
        )
        with mock.patch.object(wf, "run_creator_script", return_value=0) as creator:
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                code = wf.cmd_bump(self.bump_args(plain))
        self.assertEqual(code, 0)
        creator.assert_called_once()

    def test_bump_synced_workflow_keeps_digest_untouched(self):
        skill = self.make_skill()
        entry = self.reference_entry(skill)
        self.write_sources([entry])
        self.sync_env()
        original_digest = entry["digest"]
        with mock.patch.object(wf, "github_latest_commit", return_value={"sha": "b" * 40}), mock.patch.object(wf, "run_creator_script", return_value=0):
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                code = wf.cmd_bump(self.bump_args(self.wf_dir))
        self.assertEqual(code, 0)
        data = json.loads((self.wf_dir / "sources.json").read_text(encoding="utf-8"))
        self.assertEqual(data["sources"][0]["digest"], original_digest)
        self.assertEqual(data["history"][-1]["reason"], "测试")
        with mock.patch.object(wf, "resolve_entry", return_value=skill):
            self.assertEqual(wf.dependency_sync_audit(self.wf_dir), ([], 0))

    def test_check_sync_flag_reuses_check_and_default_stays_compatible(self):
        skill = self.make_skill()
        self.write_sources([self.reference_entry(skill)])
        self.sync_env()

        def check(sync: bool):
            args = argparse.Namespace(
                workflow=str(self.wf_dir),
                agent="codex",
                strict=False,
                portable=False,
                sources=False,
                sync=sync,
                json=False,
            )
            output = io.StringIO()
            with mock.patch.object(wf, "resolve_entry", return_value=skill):
                with contextlib.redirect_stdout(output):
                    code = wf.cmd_check(args)
            return code, output.getvalue()

        code, _ = check(False)
        self.assertEqual(code, 0)
        (self.wf_dir / "references" / "environment.md").write_text("手改清单\n", encoding="utf-8")
        code, output = check(False)
        self.assertEqual(code, 0)
        code, output = check(True)
        self.assertEqual(code, 1)
        self.assertIn("[同步]", output)

    def test_due_by_age_origin_or_local_change(self):
        key = ("commit", "owner/repo", "")
        obs = dict(origin=list(key), installed="1", upstream="a" * 40, checked_at="2026-12-12")
        with mock.patch.object(wf, "today", return_value="2026-12-18"):
            self.assertFalse(wf.update_due(obs, key, "1"))
            self.assertTrue(wf.update_due(obs, key, "2"))
            self.assertTrue(wf.update_due(obs, ("commit", "other/repo", ""), "1"))
        with mock.patch.object(wf, "today", return_value="2026-12-19"):
            self.assertTrue(wf.update_due(obs, key, "1"))

    def test_preview_write_failure_and_cache(self):
        e = self.reference_entry(self.make_skill())
        original = self.write_sources([e])
        args = argparse.Namespace(timeout=1, write=False, json=True, no_run=True)
        def refresh(auto=False):
            with contextlib.redirect_stdout(io.StringIO()):
                return wf.refresh_versions(self.wf_dir, wf.load_sources(self.wf_dir), args, auto=auto)
        with mock.patch.object(wf, "github_latest_commit", return_value={"sha": "b" * 40}) as query:
            refresh()
            self.assertEqual(original, wf.load_sources(self.wf_dir))
            args.write = True
            refresh()
            refresh(True)
            self.assertEqual(query.call_count, 2)
            query.return_value = None
            self.assertEqual(refresh(), 1)
            refresh(True)
            self.assertEqual(query.call_count, 3)
        result = wf.load_sources(self.wf_dir)
        self.assertEqual(wf.dependency_digest(original), wf.dependency_digest(result))
        row = result["sources"][0]
        self.assertEqual(row["observed"]["upstream"], "b" * 40)
        self.assertEqual(row["source"], e["source"])
        self.assertEqual(wf.environment_sync_notes(self.wf_dir), ([], 0))

    def test_oil_dedup_and_private_skip(self):
        entries = [dict(name=n, mode="reference", source=dict(url="https://ui.oiloil.org", private=n=="c")) for n in "abc"]
        data = self.write_sources(entries)
        args = argparse.Namespace(timeout=1, write=True, json=True, no_run=True)
        with mock.patch.object(wf, "oil_versions", return_value={n:{"latest":"1.2.3"} for n in "abc"}) as api, contextlib.redirect_stdout(io.StringIO()):
            wf.refresh_versions(self.wf_dir, data, args)
        api.assert_called_once()
        self.assertNotIn("observed", entries[2])
        self.assertEqual(entries[1]["observed"]["upstream"], "1.2.3")

    def test_refresh_env_uses_same_date_as_sources(self):
        skill = self.make_skill()
        self.write_sources([self.reference_entry(skill)])
        self.sync_env()
        data = json.loads((self.wf_dir / "sources.json").read_text(encoding="utf-8"))
        env_text = (self.wf_dir / "references" / "environment.md").read_text(encoding="utf-8")
        self.assertIn(f"更新时间：{data['updated']}", env_text)
        self.assertEqual(data["env_digest"], wf.hashlib.sha256(env_text.encode("utf-8")).hexdigest())
        with mock.patch.object(wf, "resolve_entry", return_value=skill):
            self.assertEqual(wf.environment_sync_notes(self.wf_dir), ([], 0))


if __name__ == "__main__":
    unittest.main(verbosity=2)
