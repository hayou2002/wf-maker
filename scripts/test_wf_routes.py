import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import wf_factory as factory


class RouteTests(unittest.TestCase):
    def setUp(self):
        self.spec = json.loads((Path(__file__).resolve().parents[1] / 'assets/workflow-spec.example.json').read_text(encoding='utf-8'))
        self.stages = self.spec['stages']

    def errors(self):
        return '\n'.join(factory.validate_spec(self.spec))

    def test_legacy(self):
        self.spec.pop('cases')
        for count in range(1, 6):
            self.spec['stages'] = self.stages[:count]
            self.assertEqual(self.errors(), '')
        self.spec['stages'] = []
        self.assertIn('stages', self.errors())

    def test_advice_only(self):
        for count in (9, 10):
            self.spec['stages'] = [dict(self.stages[0], name=str(i)) for i in range(count)]
            out, err = io.StringIO(), io.StringIO()
            with patch('sys.argv', ['factory', '--spec', 'sample', '--dry-run', '--json']), \
                    patch.object(Path, 'read_text', return_value=json.dumps(self.spec)), \
                    redirect_stdout(out), redirect_stderr(err):
                self.assertEqual(factory.main(), 0)
            self.assertEqual(json.loads(out.getvalue())['stages'], count)
            self.assertEqual('建议' in err.getvalue(), count > 9)

    def test_example(self):
        examples = self.spec.pop('_stage_examples')
        for stage in self.stages:
            stage.update(examples.get(stage['name'], {}))
        self.assertEqual(self.errors(), '')
        self.assertIn('首个匹配', factory.render_skill_md(self.spec))
        book = factory.render_playbook(self.spec)
        for phrase in ('缺索引工具', '路径变化 → 返回2 定位', '交给4 执行', '文档编辑器',
                       'references/routing.md', '交接验收', '失效后重验', '停止并报告', '→ 结束'):
            self.assertIn(phrase, book)

    def test_targets(self):
        for route in ({'to': '不存在'}, {'return_to': 'END'}, {'to': []},
                      {'to': 'END', 'return_to': '1 判定'}, {'to': 'END', 'when': ' '}):
            self.stages[0]['routes'] = [dict({'when': '确认'}, **route)]
            self.assertIn('routes', self.errors())

    def test_loop_with_implicit_step(self):
        self.stages[1]['routes'] = [{'when': '重试', 'return_to': '1 判定'}]
        self.assertIn('无出口', self.errors())
        self.stages[1]['routes'].append({'when': '完成', 'to': '3 成稿'})
        self.assertEqual(self.errors(), '')
        self.stages[-1]['routes'] = [{'when': '继续', 'to': '5 收尾'}]
        self.assertIn('无出口', self.errors())

    def test_required_cases(self):
        self.spec['cases'] = self.spec['cases'][:2]
        self.stages[0]['routes'] = [{'when': '继续', 'to': '2 定位'}]
        self.assertEqual(self.errors(), '缺 handoff 案例')
        self.stages[0]['routes'] = [{'when': '受阻', 'to': 'STOP'}]
        self.assertEqual(self.errors(), '缺 failure 案例')
        self.stages[0].pop('routes')
        for key in ('fallback', 'revalidate'):
            self.stages[0][key] = '重新读取'
            self.assertEqual(self.errors(), '缺 failure 案例')
            self.stages[0].pop(key)
        self.spec.pop('cases')
        self.stages[0].update(acceptance='人工对照原文', fallback='暂停')
        self.assertIn('缺 handoff 案例', self.errors())
        self.assertIn('缺 failure 案例', self.errors())
