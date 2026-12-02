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


if __name__ == "__main__":
    unittest.main()
