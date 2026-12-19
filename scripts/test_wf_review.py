import json
import tempfile
import unittest
from pathlib import Path

import wf_factory
import wf_review

ROOT = Path(__file__).resolve().parents[1]


class ReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.spec = json.loads((ROOT / 'assets/workflow-spec.example.json').read_text(encoding='utf-8'))

    def test_snapshot(self):
        self.assertEqual(wf_review.check_library(ROOT), [])
        self.assertTrue(wf_review.check_library(self.root))

    def test_cycle(self):
        graph = [{'workflow': a, 'sources': [{'name': b}]} for a, b in [('a','c'), ('b','a'), ('c','b')]]
        report = wf_review.impact('a', graph)
        self.assertEqual(report['direct'], ['b'])
        self.assertEqual(report['indirect'], ['c'])

    def test_old_spec(self):
        self.spec.pop('cases')
        self.assertFalse(wf_factory.validate_spec(self.spec))
        self.assertFalse((wf_factory.write_spec(self.spec, self.root) / 'evals/behavior.json').exists())

    def test_negative_required(self):
        self.spec['cases'] = self.spec['cases'][:1]
        self.assertIn('缺 negative 案例', wf_factory.validate_spec(self.spec))

    def test_evidence(self):
        target = wf_factory.write_spec(self.spec, self.root)
        cases = json.loads((target / 'evals/behavior.json').read_text(encoding='utf-8'))
        self.assertTrue(wf_review.case_errors(cases, target))
        for i, case in enumerate(cases):
            case.update(status='PASS', evidence=f'evals/{i}.txt')
            (target / case['evidence']).write_text('observation', encoding='utf-8')
        self.assertFalse(wf_review.case_errors(cases, target))
        for path in ('evals/behavior.json', '../outside', 'missing'):
            cases[0]['evidence'] = path
            self.assertTrue(wf_review.case_errors(cases, target))

    def test_unsafe_extra(self):
        self.spec['extra_files'] = {'../outside': 'bad'}
        with self.assertRaises(wf_factory.FactoryError):
            wf_factory.write_spec(self.spec, self.root)
        self.assertFalse((self.root / 'outside').exists())
