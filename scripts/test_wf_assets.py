import unittest, tempfile, json, contextlib, io
from pathlib import Path
import wf_assets as a
import wf_share

class AssetTests(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory();self.addCleanup(d.cleanup)
        self.base=Path(d.name);self.root=self.base/'assets';self.out=self.base/'out'
        self.name='wf-demo';self.src=self.base/self.name
        self.src.mkdir();a.git(self.src,'init','-q')
        self.original='---\nname: wf-demo\nmetadata:\n  version: "0.1.0"\n---\nDemo\n'
        (self.src/'SKILL.md').write_text(self.original,encoding='utf8');a.git(self.src,'add','SKILL.md')
        a.git(self.src,'-c','user.name=Tester','-c','user.email=test@example.org','commit','-qm','initial')
        self.call('init',self.root); self.call('link',self.root,self.name,'example/demo',a.git(self.src,'rev-parse','HEAD'),'0.1.0')
        self.personal=a.entry(self.root,self.name);self.manifest=self.personal/'manifest.json'
    def call(self,*args,ok=True):
        with contextlib.redirect_stdout(io.StringIO()): code=a.main(list(map(str,args)))
        self.assertEqual(code,0 if ok else 1)
    def restore(self,ok=True): self.call('restore',self.root,self.out,'--cache',self.base,ok=ok)
    def test_latest_and_rollback(self):
        updated=self.original.replace('0.1.0','0.1.1')
        (self.src/'SKILL.md').write_text(updated,encoding='utf8')
        a.git(self.src,'-c','user.name=Tester','-c','user.email=test@example.org','commit','-qam','update')
        self.call('restore',self.root,self.out,'--cache',self.base,'--latest')
        self.assertEqual((self.out/self.name/'SKILL.md').read_text(encoding='utf8'),updated)
        self.out=self.base/'rollback'
        self.restore()
        self.assertEqual((self.out/self.name/'SKILL.md').read_text(encoding='utf8'),self.original)
    def test_clean(self):
        self.restore();self.assertEqual((self.out/self.name/'SKILL.md').read_text(encoding='utf8'),self.original)
        self.restore(False)
    def test_single_entry(self):
        (self.personal/'index.md').write_text('custom',encoding='utf8');self.call('status',self.root,ok=False)
        self.call('save',self.root,self.name,'0.0.2');self.restore()
        self.assertEqual(len(list(self.out.rglob('SKILL.md'))),1)
        self.assertTrue(wf_share.path_findings('personal/index.md'))
        self.assertIn('personal/index.md',(self.out/self.name/'SKILL.md').read_text(encoding='utf8'))
        self.assertEqual((self.src/'SKILL.md').read_text(encoding='utf8'),self.original)
    def test_cycle(self):
        m=a.load(self.manifest);m['requires']=[self.name];a.save(self.manifest,m);self.restore(False);self.assertFalse(self.out.exists())
    def test_wrong_version(self):
        m=a.load(self.manifest);m['core_version']='1.0.0';a.save(self.manifest,m);self.restore(False);self.assertFalse(self.out.exists())
    def test_bad_entry(self):
        (self.personal/'SKILL.md').touch();self.call('save',self.root,self.name,'0.0.2',ok=False)
    def test_dirty(self):
        (self.personal/'index.md').touch();self.call('save',self.root,self.name,'0.0.1',ok=False);self.restore(False)
