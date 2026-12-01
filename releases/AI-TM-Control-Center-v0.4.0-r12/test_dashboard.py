import contextlib
import hashlib
import json
import pathlib
import shutil
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
import dashboard as d
import manager
import controller

class Tests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.root=pathlib.Path(tmp.name)
        for folder,names in d.DEPENDENCIES.items():
            dest=self.root/folder; dest.mkdir()
            for name in names:
                if name=='dispatcher.py': source=d.ROOT/'fixtures'/name
                else: source=d.ROOT/name
                # Tests are self-contained: dispatcher fixture is a copy of accepted source.
                if not source.is_file(): source=d.ROOT/'fixtures'/name
                shutil.copyfile(source,dest/name)
        self.q=self.root/d.MANAGER/'usage-v011.sqlite3'
        with contextlib.closing(manager.connect(self.q)) as db:
            manager.save_quota(db,'codex-01',100,90)
            manager.save_quota(db,'agy-claude',100,10)
        self.r=self.root/d.REGISTRY/'registry.sqlite3'
        with contextlib.closing(controller.connect(self.r)) as db:
            for name,profile in d.EXPECTED.items():
                db.execute('INSERT INTO agents VALUES(?,?,?,?,?,?,?,?,?,?,?)',(name,profile,'term_'+profile.replace('-',''),'gen','t','t','RUNNING_UNCLASSIFIED','UNKNOWN','TERMINAL','1','NO_NATIVE_STATE'))
            db.commit()
        self.t=self.root/d.DISPATCHER/'tasks.sqlite3'
        with contextlib.closing(sqlite3.connect(self.t)) as db:
            db.execute('CREATE TABLE tasks(task_id TEXT PRIMARY KEY,workspace TEXT,state TEXT,created TEXT,updated TEXT,evidence TEXT)')
            db.execute('INSERT INTO tasks VALUES(?,?,?,?,?,?)',('r08a-local-001','ws_a','SUCCEEDED_LOCAL','t','t',json.dumps(dict(mode='LOCAL_ONLY',exit_code=0,text=d.runtime.MARKER,terminal_id='term_a')))); db.commit()
    def live(self,*args,**kwargs): return controller.observation('RUNNING_UNCLASSIFIED','NO_NATIVE_STATE')
    def snap(self,probe=None,server=None): return d.snapshot(self.root,probe or self.live,server or (lambda _: 'gen'))
    def test_acceptance(self): self.assertTrue(self.snap()['acceptance'])
    def test_read_only(self):
        before=[x.read_bytes() for x in (self.q,self.r,self.t)]; self.snap(); self.assertEqual(before,[x.read_bytes() for x in (self.q,self.r,self.t)])
    def test_missing_no_creation(self):
        self.t.unlink(); s=self.snap(); self.assertFalse(s['acceptance']); self.assertFalse(self.t.exists())
    def test_dependency_mismatch(self):
        (self.root/d.MANAGER/'manager.py').write_text('changed'); s=self.snap(); self.assertFalse(s['acceptance']); self.assertFalse(s['sections']['quota']['ok'])
    def test_quota(self):
        rows={x['profile']:x for x in d.quota_data(self.root)['profiles']}; self.assertEqual(rows['codex-01']['remaining'],90); self.assertTrue(rows['codex-01']['manual_review_eligible']); self.assertFalse(rows['agy-claude']['manual_review_eligible']); self.assertEqual(rows['codex-02']['status'],'PROFILE_DISABLED')
    def test_stale(self):
        with contextlib.closing(sqlite3.connect(self.q)) as db: db.execute("UPDATE quota SET checked='2000-01-01T00:00:00+00:00'"); db.commit()
        row=d.quota_data(self.root)['profiles'][0]; self.assertIsNone(row['remaining']); self.assertEqual(row['snapshot']['short'],100); self.assertFalse(row['manual_review_eligible'])
    def test_generation_change(self):
        values=iter(['gen','other']); self.assertFalse(self.snap(server=lambda _:next(values))['acceptance'])
    def test_identity_mismatch(self): self.assertFalse(self.snap(probe=lambda *a,**k:controller.observation('IDENTITY_MISMATCH','wrong'))['acceptance'])
    def test_invalid_evidence(self):
        with contextlib.closing(sqlite3.connect(self.t)) as db: db.execute("UPDATE tasks SET evidence='{}'"); db.commit()
        self.assertFalse(self.snap()['acceptance'])
    def test_no_cloud(self): self.assertFalse(self.snap()['cloud_execution_enabled'])
    def test_unknown_tokens(self): self.assertEqual(d.quota_data(self.root)['usage'],[])
    def test_escape(self):
        s=self.snap(); s['sections']['registry']['data']['agents'][0]['name']='<script>alert(1)</script>'; out=d.render(s); self.assertNotIn('<script>',out); self.assertIn('&lt;script&gt;',out)
    def test_query_only(self):
        with d.readonly(self.t) as db:
            with self.assertRaises(sqlite3.OperationalError): db.execute('DELETE FROM tasks')
    def test_partial_render(self):
        self.q.unlink(); self.assertIn('DATABASE_MISSING',d.render(self.snap()))

if __name__=='__main__': unittest.main()
