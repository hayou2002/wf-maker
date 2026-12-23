import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import wf_ready as ready
import wf_share


class Readiness(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.root = self.home/'wf-example'
        self.cli = Path(__file__).with_name('wf.py').resolve()
        self.env = dict(os.environ, HOME=tmp.name, USERPROFILE=tmp.name, PYTHONUTF8='1', PYTHONDONTWRITEBYTECODE='1')
        spec = ready.load(self.cli.parents[1]/'assets/workflow-spec.example.json')
        spec['name']='wf-example'
        spec['core_routes']=['router']
        spec['dependencies']=[dict(name='router',repo='example/router',dependency='core',uses='dispatch',verify='return target',missing='stop',version='0.1.0'),
                              dict(name='agent',provider='native',dependency='conditional',when='parallel',verify='return evidence',missing='solo'),
                              dict(name='extras',repo='example/extras',dependency='optional')]
        self.spec=self.home/'spec.json'
        ready.store(self.spec,spec)
        self.invoke(self.cli,'build','--spec',self.spec,'--root',self.home,'--skip-checks')
        self.check=self.root/'scripts/check_deps.py'
        self.router=self.home/'router'
        self.router.mkdir()
        (self.router/'SKILL.md').write_text('---\nname: router\nmetadata:\n  version: "2.1.0"\n---\n',encoding='utf8')
        self.proof=self.home/'proof.txt'
        self.proof.write_text('sample result',encoding='utf8')

    def invoke(self,script,*args,code=0):
        p=subprocess.run([sys.executable,'-B',str(script),*map(str,args)],cwd=self.home,env=self.env,encoding='utf8',capture_output=True,timeout=30)
        self.assertEqual(p.returncode,code,(p.stderr+p.stdout)[:1500])
        return p.stdout

    def status(self,*args,code=1):
        return json.loads(self.invoke(self.check,'--json',*args,code=code))['dependencies']

    def record(self, name='router',stage='verified',code=0):
        i=next(i for i in ready.entries(ready.load(self.root/'sources.json')) if i['name']==name)
        return self.status('--record',name,'--stage',stage,'--evidence',self.proof,'--fingerprint',ready.inspect(self.root,i)['fingerprint'],code=code)

    def test_both_entrypoints(self):
        rows=self.status('--bootstrap')
        self.assertEqual(rows[0]['target'],'latest')
        self.assertEqual(rows[0]['version'],'2.1.0')
        self.assertFalse(rows[0]['verified'])
        self.assertTrue(self.record(stage='configured',code=1)[0]['configured'])
        self.record()
        self.assertEqual(self.status('--status',code=0),json.loads(self.invoke(self.cli,'deps',self.root,'--status','--json'))['dependencies'])
        self.assertTrue(self.status('--need','agent')[1]['blocked'])
        self.assertFalse(self.status('--full')[2]['blocked'])
        self.record('agent')
        self.status('--full',code=0)
        self.status('--host','other')
        self.status('--portable',code=0)

    def test_stale(self):
        self.record()
        self.record('agent')
        (self.router/'logic.py').write_text('new',encoding='utf8')
        rows=self.status('--status')
        self.assertEqual(rows[0]['stage'],'stale')
        self.assertTrue(rows[1]['verified'])
        self.assertEqual(rows[0]['last_good']['version'],'2.1.0')
        self.proof.write_text('changed',encoding='utf8')
        self.assertFalse(self.status('--status')[1]['verified'])

    def test_transitive_cycle_and_missing(self):
        child=dict(name='wf-example',dependency='core',source={'repo':'example/wf-example'})
        ready.store(self.router/'sources.json',dict(sources=[child]))
        self.assertIn('循环',str(self.status()[0]['problems']))
        child['name']='absent'
        ready.store(self.router/'sources.json',dict(sources=[child]))
        self.assertIn('absent',str(self.status()[0]['problems']))

    def test_public(self):
        data=ready.load(self.root/'sources.json')
        self.invoke(self.cli,'check',self.root,'--strict','--sync')
        self.assertFalse(ready.audit(data))
        text=ready.render(data)[0]
        self.assertNotIn('0.1.0',text)
        data['sources'][0]['observed']={'installed':'private'}
        self.assertEqual(text,ready.render(data)[0])
        self.assertEqual(text,(self.root/'references/environment.md').read_text(encoding='utf8'))
        data['sources'][0]['dependency']='optional'
        self.assertTrue(ready.audit(data))
        data['sources'][0]['dependency']='private'
        ready.store(self.root/'sources.json',data)
        self.assertTrue(wf_share.scan_file(self.root/'sources.json','sources.json'))
        with self.assertRaises(ValueError): ready.render(data)

    def test_classification_and_handoff(self):
        import wf_factory
        spec=ready.load(self.spec)
        legacy=dict(name='old',required=True)
        self.assertEqual(ready.normalize(legacy)['layer'],'unclassified')
        self.assertIn('待分类 old',ready.audit(dict(sources=[legacy])))
        spec['dependencies'].append(dict(name='wf-checker',install='host'))
        self.assertTrue(wf_factory.validate_spec(spec))
        link=spec['dependencies'][-1]
        link.update(dependency='optional')
        self.assertIn('缺交接',' '.join(wf_factory.validate_spec(spec)))
        link.update(handoff='artifact',return_to='review')
        self.assertFalse(wf_factory.validate_spec(spec))
        data=wf_factory.recipe(spec)
        self.assertEqual(ready.entries(data)[-1]['dependency'],'optional')
        text=ready.render(data)[0]
        for label in ('核心专业能力','专项专业能力','关联工作流','可选增强','artifact','review'):
            self.assertIn(label,text)
        link.update(name=spec['name'])
        self.assertIn('引用自身',' '.join(wf_factory.validate_spec(spec)))

    def test_child_evidence_scope(self):
        child=self.home/'wf-child'
        child.mkdir()
        (child/'SKILL.md').write_text('child',encoding='utf8')
        task=dict(name='action',dependency='core',provider_type='host',verify='sample',missing='stop',source=dict(provider='host'))
        ready.store(child/'sources.json',dict(workflow=child.name,recipe=1,sources=[task]))
        self.invoke(self.cli,'link',self.root,child.name,'--repo','example/child','--dependency','conditional','--when','review','--handoff','artifact','--return-to','report','--verify','demo','--missing','stop')
        self.record()
        def check(code):
            return next(r for r in self.status('--need',child.name,code=code) if r['name']==child.name)
        row=check(1)
        self.assertIn('核心未验证',str(row['problems']))
        proof=self.home/'child.log'
        proof.write_text('passed',encoding='utf8')
        fp=ready.inspect(child,ready.normalize(task))['fingerprint']
        for stage in ('configured','verified'):
            self.invoke(self.cli,'deps',child,'--record','action','--stage',stage,'--fingerprint',fp,'--evidence',proof,code=int(stage=='configured'))
            self.assertEqual(bool(check(1)['problems']),stage=='configured')
        self.record(child.name)
        self.assertTrue(check(0)['verified'])
        proof.write_text('edited',encoding='utf8')
        self.assertFalse(check(1)['verified'])
        self.status(code=0)

    def test_pinned(self):
        self.invoke(self.cli,'link',self.root,'router','--repo','example/router','--version-policy','pinned','--version','1.2.3','--pin-reason','compatibility')
        self.assertTrue(next(r for r in self.status() if r['name']=='router')['problems'])
        with self.assertRaises(ValueError): ready.normalize(dict(name='bad',version_policy='pinned'))

    def test_refresh_does_not_mutate_recipe(self):
        data=ready.load(self.root/'sources.json')
        old=json.dumps(data)
        with patch.object(ready,'stable',return_value='refs/tags/v2'), patch.object(ready,'local',return_value=self.home/'state.json'):
            self.assertEqual(ready.refresh(self.root,data,type('Args',(),dict(write=True)),True),0)
        self.assertEqual(json.dumps(data),old)
        self.assertTrue((self.home/'state.upstream.json').exists())
