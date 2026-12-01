import datetime as dt
import contextlib
import sqlite3
import json
import http.client
import threading
from http.server import HTTPServer, BaseHTTPRequestHandler
from unittest.mock import Mock
from urllib.parse import urlencode
import unittest
import control_center as c
import dashboard as d
import quota_probe as q
import test_dashboard

class ProviderTests(unittest.TestCase):
    live=test_dashboard.Tests.live
    snap=test_dashboard.Tests.snap
    def setUp(self):
        test_dashboard.Tests.setUp(self)
        self.at=c.now()+dt.timedelta(seconds=2)
        self.rsp=dict(profile='codex-01',source='CODEX_APP_SERVER',checked=self.at.isoformat(),short=99,weekly=90,remaining=90,short_reset=(self.at+dt.timedelta(hours=4)).isoformat(),weekly_reset=(self.at+dt.timedelta(days=5)).isoformat(),rate_limit_reached_reported=False,credits_reported=True,has_credits=False,unlimited_credits=False,paid_fallback_verified=False,cloud_execution_enabled=False,manager_written=False)
        self.probe=Mock(return_value=self.rsp)
        self.f=dict(email='private@example.com',confirm='YES')
    def collect(self): return c.collect_codex(self.root,self.f,self.probe,lambda:self.at)
    def test_save_provider(self):
        before=(self.r.read_bytes(),self.t.read_bytes()); _,r=self.collect(); self.assertTrue(r['manager_written']); self.assertFalse(r['cloud_execution_enabled']); self.assertEqual(before,(self.r.read_bytes(),self.t.read_bytes()))
        self.probe.assert_called_once_with(q.CMD,self.f['email'])
        with d.readonly(self.q) as db:
            row=db.execute("SELECT * FROM quota WHERE profile='codex-01'").fetchone(); self.assertEqual(row['checked'],self.rsp['checked']); self.assertEqual(row['short'],99)
            event=db.execute("SELECT detail FROM events WHERE event='PROVIDER_QUOTA'").fetchone(); self.assertEqual(json.loads(event['detail'])['source'],'CODEX_APP_SERVER'); self.assertNotIn(self.f['email'],event['detail'])
        self.assertNotIn(self.f['email'],json.dumps(r))
    def test_no_approval(self):
        self.f['confirm']='NO'; self.assertRaises(ValueError,self.collect); self.probe.assert_not_called()
    def test_blocked_provider(self):
        self.probe.side_effect=q.Blocked('ACCOUNT_MISMATCH'); before=self.q.read_bytes(); self.assertRaises(ValueError,self.collect); self.assertEqual(before,self.q.read_bytes())
    def test_wrong_profile(self):
        self.rsp['profile']='codex-02'; before=self.q.read_bytes(); self.assertRaises(ValueError,self.collect); self.assertEqual(before,self.q.read_bytes())
    def test_rate_limited(self):
        self.rsp['rate_limit_reached_reported']=True; before=self.q.read_bytes(); self.assertRaises(ValueError,self.collect); self.assertEqual(before,self.q.read_bytes())
    def test_stale(self):
        self.rsp['checked']=(self.at-dt.timedelta(seconds=121)).isoformat(); before=self.q.read_bytes(); self.assertRaises(ValueError,self.collect); self.assertEqual(before,self.q.read_bytes())
    def test_replay(self):
        self.collect(); before=self.q.read_bytes(); self.assertRaises(ValueError,self.collect); self.assertEqual(before,self.q.read_bytes())
    def test_reservation(self):
        with contextlib.closing(sqlite3.connect(self.q)) as db:
            db.execute("INSERT INTO tasks(id,profile,kind,status,created) VALUES('a','codex-01','normal','RESERVED','t')"); db.commit()
        self.assertRaises(ValueError,self.collect); self.probe.assert_not_called()
    def test_http_provider(self):
        self.rsp['checked']=(c.now()-dt.timedelta(milliseconds=20)).isoformat()
        with contextlib.closing(sqlite3.connect(self.q)) as db: db.execute("UPDATE quota SET checked='2000-01-01T00:00:00+00:00'"); db.commit()
        server=HTTPServer(('127.0.0.1',0),BaseHTTPRequestHandler); host=f'127.0.0.1:{server.server_port}'; route='/secret'; server.RequestHandlerClass=c.handler_for(route,host,self.root,'token',snapshot=lambda _:self.snap(),probe=self.probe); thread=threading.Thread(target=server.serve_forever,daemon=True); thread.start()
        def cleanup(): server.shutdown(); server.server_close(); thread.join()
        self.addCleanup(cleanup)
        def req(path,csrf='token',origin=None):
            conn=http.client.HTTPConnection(host,timeout=5)
            try:
                conn.request('POST',route+path,urlencode(dict(self.f,csrf=csrf)),{'Host':host,'Origin':origin or 'http://'+host,'Content-Type':'application/x-www-form-urlencoded'}); r=conn.getresponse(); return r.status,r.read().decode()
            finally: conn.close()
        self.assertEqual(req('/collect-codex',csrf='wrong')[0],403); self.assertEqual(req('/collect-codex',origin='http://evil')[0],403); self.probe.assert_not_called()
        status,body=req('/collect-codex'); self.assertEqual(status,200); self.assertIn('CODEX_APP_SERVER',body); self.assertNotIn(self.f['email'],body); self.assertEqual(req('/dispatch')[0],403)
    def test_monitor_no_provider_form(self): self.assertNotIn('/collect-codex',c.render(self.snap(),'/secret','token',monitor=True))
