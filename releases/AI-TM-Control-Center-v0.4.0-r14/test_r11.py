import contextlib, json, sqlite3, subprocess, unittest, http.client, threading
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlencode
from unittest.mock import Mock
import control_center as c
import dashboard as d
import test_dashboard

class R11(unittest.TestCase):
    live=test_dashboard.Tests.live
    snap=test_dashboard.Tests.snap
    def setUp(self):
        test_dashboard.Tests.setUp(self)
        self.time=0
        self.collect=Mock(return_value=('saved',{'checked':'verified'}))
        self.poll=c.Polling(self.root,clock=lambda:self.time,collect=self.collect)
        self.form={'email':'private@example.com','confirm':'YES'}
        self.local={'task_id':'r11-local-test','confirm':'YES'}
    def test_poll_consent(self):
        self.assertRaises(ValueError,self.poll.start,dict(self.form,confirm='NO')); self.collect.assert_not_called()
    def test_poll_schedule(self):
        self.assertTrue(self.poll.start(self.form)['active']); self.assertEqual(self.collect.call_count,1)
        self.time=599; self.poll.tick(); self.assertEqual(self.collect.call_count,1)
        self.time=600; self.poll.tick(); self.assertEqual(self.collect.call_count,2)
        self.assertNotIn(self.form['email'],json.dumps(self.poll.view()))
    def test_poll_expire(self):
        self.poll.start(self.form); self.time=3600; self.poll.tick(); self.assertEqual(self.collect.call_count,1); self.assertIsNone(self.poll.email); self.assertEqual(self.poll.status,'EXPIRED')
    def test_poll_stop(self):
        self.poll.start(self.form); self.poll.stop(); self.time=600; self.poll.tick(); self.assertEqual(self.collect.call_count,1); self.assertIsNone(self.poll.email)
    def test_poll_failure(self):
        self.poll.start(self.form); self.collect.side_effect=ValueError('failure'); self.time=600; self.poll.tick(); self.assertEqual(self.poll.status,'POLL_FAILED_REVIEW_REQUIRED'); self.time=1200; self.poll.tick(); self.assertEqual(self.collect.call_count,2); self.assertIsNone(self.poll.email)
    def test_poll_first_failure(self):
        self.collect.side_effect=ValueError('failure'); self.assertRaises(ValueError,self.poll.start,self.form); self.assertFalse(self.poll.view()['active'])
    def test_poll_duplicate(self):
        self.poll.start(self.form); self.assertRaises(ValueError,self.poll.start,self.form); self.assertEqual(self.collect.call_count,1)
    def test_monitor(self):
        out=c.render(self.snap(),'/secret','token',monitor=True,poll=self.poll); self.assertNotIn('<form',out); self.assertIn('STOPPED',out)
    def test_local_consent(self):
        run=Mock(); self.assertRaises(ValueError,c.local_task,self.root,dict(self.local,confirm='NO'),run); run.assert_not_called()
    def test_local_duplicate(self):
        run=Mock(); self.assertRaises(ValueError,c.local_task,self.root,dict(self.local,task_id='r08a-local-001'),run); run.assert_not_called()
    def test_local_missing(self):
        self.t.unlink(); run=Mock(); self.assertRaises(ValueError,c.local_task,self.root,self.local,run); run.assert_not_called(); self.assertFalse(self.t.exists())
    def test_local_uncertain(self):
        with contextlib.closing(sqlite3.connect(self.t)) as db: db.execute("UPDATE tasks SET state='UNCERTAIN'"); db.commit()
        run=Mock(); self.assertRaises(ValueError,c.local_task,self.root,self.local,run); run.assert_not_called()
    def test_local_timeout(self):
        run=Mock(side_effect=subprocess.TimeoutExpired('fake',120)); self.assertRaisesRegex(ValueError,'UNCERTAIN',c.local_task,self.root,self.local,run); run.assert_called_once()
    def test_local_no_evidence(self):
        run=Mock(return_value=subprocess.CompletedProcess([],0)); self.assertRaisesRegex(ValueError,'EVIDENCE_MISSING',c.local_task,self.root,self.local,run)
    def test_local_success(self):
        def run(args,**kwargs):
            self.assertEqual(args[-5:],['--task-id',self.local['task_id'],'--workspace',c.LOCAL_WORKSPACE,'--approve-local']); self.assertEqual(args[3],'run-local'); self.assertNotIn('shell',kwargs)
            with contextlib.closing(sqlite3.connect(self.t)) as db:
                db.execute('INSERT INTO tasks VALUES(?,?,?,?,?,?)',(self.local['task_id'],c.LOCAL_WORKSPACE,'SUCCEEDED_LOCAL','t','t',json.dumps(dict(mode='LOCAL_ONLY',exit_code=0,text=d.runtime.MARKER,terminal_id='term_test')))); db.commit()
            return subprocess.CompletedProcess(args,0)
        self.assertTrue(c.local_task(self.root,self.local,run)['verified'])
    def test_http_routes(self):
        local=Mock(return_value={'state':'SUCCEEDED_LOCAL'}); server=HTTPServer(('127.0.0.1',0),BaseHTTPRequestHandler); host=f'127.0.0.1:{server.server_port}'; route='/secret'; server.RequestHandlerClass=c.handler_for(route,host,self.root,'token',snapshot=lambda _:self.snap(),poll=self.poll,local=local)
        thread=threading.Thread(target=server.serve_forever,daemon=True); thread.start()
        def cleanup(): server.shutdown(); server.server_close(); thread.join()
        self.addCleanup(cleanup)
        def req(path,data,csrf='token',origin=None):
            with contextlib.closing(http.client.HTTPConnection(host,timeout=5)) as conn:
                conn.request('POST',route+path,urlencode(dict(data,csrf=csrf)),{'Host':host,'Origin':origin or 'http://'+host,'Content-Type':'application/x-www-form-urlencoded'}); r=conn.getresponse(); return r.status,r.read().decode()
        self.assertEqual(req('/poll-start',self.form,csrf='bad')[0],403); self.collect.assert_not_called()
        status,body=req('/poll-start',self.form); self.assertEqual(status,200); self.assertIn('ACTIVE',body); self.assertNotIn(self.form['email'],body)
        self.assertEqual(req('/collect-codex',self.form)[0],400)
        self.assertEqual(req('/poll-stop',{})[0],200); self.assertFalse(self.poll.view()['active'])
        self.assertEqual(req('/local-task',self.local,origin='http://evil')[0],403); local.assert_not_called()
        self.assertEqual(req('/local-task',self.local)[0],200); local.assert_called_once()
        self.assertEqual(req('/dispatch',self.local)[0],403)
