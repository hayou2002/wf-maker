import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import wf_script


class WfScriptTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "sources.json").write_text(
            json.dumps({"workflow": "wf-test", "sources": []}),
            encoding="utf-8",
        )

    def tearDown(self):
        self.temp.cleanup()

    def test_create_script_passes_contract(self):
        result = wf_script.create_script(self.root, "quick_check", "检查示例")
        self.assertTrue((self.root / result["entry"]).is_file())
        errors, warnings = wf_script.script_errors(self.root, wf_script.read_sources(self.root))
        self.assertEqual(errors, [])
        self.assertEqual(warnings, [])

    def test_missing_contract_is_error_for_workflow_script(self):
        script = self.root / "scripts" / "broken.py"
        script.parent.mkdir()
        script.write_text("print('hi')\n", encoding="utf-8")
        data = wf_script.read_sources(self.root)
        data["scripts"] = [
            {
                "name": "broken",
                "purpose": "坏脚本",
                "kind": "helper",
                "lang": "python",
                "entry": "scripts/broken.py",
                "test": "",
                "target": "",
                "owner": "",
                "last_verified": "2026-12-02",
            }
        ]
        errors, _ = wf_script.script_errors(self.root, data)
        self.assertTrue(any("结论" in item for item in errors))

    def test_name_must_be_snake_case(self):
        with self.assertRaises(wf_script.ScriptError):
            wf_script.create_script(self.root, "bad-name", "检查示例")

    def test_package_modules_do_not_need_registration(self):
        package = self.root / "scripts" / "checks"
        package.mkdir(parents=True)
        (package / "__init__.py").write_text("", encoding="utf-8")
        (package / "helper.py").write_text("def check(): return True\n", encoding="utf-8")
        (self.root / "scripts" / "loose.py").write_text("print('x')\n", encoding="utf-8")
        _, warnings = wf_script.script_errors(self.root, wf_script.read_sources(self.root))
        self.assertFalse(any("checks/helper.py" in item for item in warnings))
        self.assertTrue(any("loose.py" in item for item in warnings))

    def test_legacy_script_skips_contract_but_still_checks_secret(self):
        script = self.root / "scripts" / "legacy.py"
        script.parent.mkdir()
        script.write_text("print('hi')\n", encoding="utf-8")
        data = wf_script.read_sources(self.root)
        data["scripts"] = [
            {
                "name": "legacy",
                "purpose": "存量脚本",
                "kind": "helper",
                "lang": "python",
                "entry": "scripts/legacy.py",
                "test": "",
                "target": "",
                "contract": "legacy",
                "last_verified": "2026-12-02",
            }
        ]
        errors, warnings = wf_script.script_errors(self.root, data)
        self.assertEqual(errors, [])
        self.assertEqual(warnings, [])
        script.write_text("KEY = 'sk-" + "a" * 30 + "'\n", encoding="utf-8")
        errors, _ = wf_script.script_errors(self.root, data)
        self.assertTrue(any("密钥" in item for item in errors))

    def test_bundle_owner_resolves_from_vendor(self):
        vendor = self.root / "vendor" / "dep" / "scripts"
        vendor.mkdir(parents=True)
        (vendor / "check.py").write_text(
            "print('结论：通过（退出码 0：ok）')\n# --json\n",
            encoding="utf-8",
        )
        data = {
            "workflow": "wf-test",
            "sources": [
                {"name": "dep", "mode": "bundle", "bundle": {"dir": "vendor/dep"}}
            ],
            "scripts": [
                {
                    "name": "check",
                    "entry": "scripts/check.py",
                    "owner": "dep",
                    "kind": "detector",
                    "contract": "ok",
                }
            ],
        }
        errors, _ = wf_script.script_errors(self.root, data)
        self.assertEqual(errors, [])

    def test_bundle_owner_reports_missing_vendor(self):
        data = {
            "workflow": "wf-test",
            "sources": [
                {"name": "dep", "mode": "bundle", "bundle": {"dir": "vendor/missing"}}
            ],
            "scripts": [
                {
                    "name": "check",
                    "entry": "scripts/check.py",
                    "owner": "dep",
                    "kind": "detector",
                    "contract": "ok",
                }
            ],
        }
        errors, _ = wf_script.script_errors(self.root, data)
        self.assertTrue(any("内置副本目录丢失" in error for error in errors))


if __name__ == "__main__":
    unittest.main()
