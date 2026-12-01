import contextlib
import datetime as dt
import http.client
import json
import io
from email.message import Message
from unittest.mock import Mock
import sqlite3
import threading
import unittest
from urllib.parse import urlencode
from http.server import HTTPServer, BaseHTTPRequestHandler
import control_center as c
import dashboard as d
import test_dashboard

class InteractiveTests(unittest.TestCase):
    live=test_dashboard.Tests.live
    snap=test_dashboard.Tests.snap
    def setUp(self):
        test_dashboard.Tests.setUp(self)
        self.at=c.now()+dt.timedelta(seconds=1)
        self.f=dict(profile='codex-01',short='93',weekly='85',observed=self.at.isoformat(),short_reset=(self.at+dt.timedelta(hours=5)).isoformat(),weekly_reset=(self.at+dt.timedelta(days=5)).isoformat(),confirm='YES')
    def save(self): return c.save_snapshot(self.root,self.f,lambda:self.at)
    def test_save(self):
        before=(self.r.read_bytes(),self.t.read_bytes()); self.save()
        with d.readonly(self.q) as db:
            row=db.execute("SELECT * FROM quota WHERE profile='codex-01'").fetchone(); self.assertEqual(row['checked'],self.f['observed']); self.assertEqual(row['short'],93); self.assertEqual(row['weekly'],85)
            event=db.execute("SELECT detail FROM events WHERE event='MANUAL_QUOTA' ORDER BY id DESC").fetchone(); self.assertEqual(json.loads(event['detail'])['source'],'R09B_MANUAL')
        self.assertEqual(before,(self.r.read_bytes(),self.t.read_bytes()))
    def test_stale_input(self):
        self.f['observed']=(self.at-dt.timedelta(seconds=121)).isoformat(); self.assertRaises(ValueError,self.save)
    def test_future_input(self):
        self.f['observed']=(self.at+dt.timedelta(seconds=1)).isoformat(); self.assertRaises(ValueError,self.save)
    def test_disabled(self):
        self.f['profile']='codex-02'; self.assertRaises(ValueError,self.save)
    def test_approval(self):
        self.f['confirm']='NO'; self.assertRaises(ValueError,self.save)
    def test_expired_reset(self):
        self.f['short_reset']=self.at.isoformat(); self.assertRaises(ValueError,self.save)
    def test_missing_codex_reset(self):
        self.f['weekly_reset']=''; self.assertRaises(ValueError,self.save)
    def test_invalid_percentage(self):
        self.f['short']='nan'; self.assertRaises(ValueError,self.save)
    def test_duplicate_measurement(self):
        self.save(); self.assertRaises(ValueError,self.save)
    def test_missing_write_db(self):
        self.q.unlink(); self.assertRaises(ValueError,self.save); self.assertFalse(self.q.exists())
    def test_reservation_blocks_write(self):
        with contextlib.closing(sqlite3.connect(self.q)) as db:
            db.execute("INSERT INTO tasks(id,profile,kind,status,created) VALUES('a','codex-01','normal','RESERVED','t')"); db.commit()
        self.assertRaises(ValueError,self.save)
    def test_no_dispatch_plan(self):
        p=c.plan(self.snap(),'codex-pilot'); self.assertTrue(p['manual_review_eligible']); self.assertFalse(p['dispatch_allowed'])
    def test_plan_bad_generation(self):
        values=iter(['gen','different']); self.assertFalse(c.plan(self.snap(server=lambda _:next(values)),'codex-pilot')['manual_review_eligible'])
    def test_monitor_no_form(self):
        html=c.render(self.snap(),'/secret','token',monitor=True); self.assertNotIn('<form',html); self.assertIn('content="30"',html)
    def test_form_escaping(self):
        html=c.render(self.snap(),'/secret','token',message='<script>alert(1)</script>'); self.assertNotIn('<script>',html); self.assertIn('&lt;script&gt;',html)
    def test_duplicate_fields(self): self.assertRaises(ValueError,c.fields,'csrf=a&csrf=b',['csrf'])
    def rejected_handler(self, path='/secret/dispatch', host='127.0.0.1:1234', origin='http://127.0.0.1:1234', body=b'csrf=token', length=None, transfer=None, content_type='application/x-www-form-urlencoded'):
        snapshot=Mock(side_effect=AssertionError('Rejected request must not read live state'))
        cls=c.handler_for('/secret','127.0.0.1:1234',self.root,'token',snapshot=snapshot)
        h=cls.__new__(cls); h.path=path; h.headers=Message()
        h.headers['Host']=host; h.headers['Origin']=origin
        h.headers['Content-Type']=content_type
        h.headers['Content-Length']=str(len(body)) if length is None else str(length)
        if transfer is not None: h.headers['Transfer-Encoding']=transfer
        h.rfile=io.BytesIO(body); h.reply=Mock(); h.send_error=Mock()
        return h,snapshot
    def test_forbidden_body_drained_before_403(self):
        for kwargs in ({}, {'path':'/secret/plan','origin':'http://evil'}, {'path':'/secret/plan','host':'evil'}):
            with self.subTest(kwargs=kwargs):
                h,snapshot=self.rejected_handler(**kwargs)
                h.send_error.side_effect=lambda status: self.assertEqual(h.rfile.tell(),len(h.rfile.getvalue()))
                h.do_POST(); h.send_error.assert_called_once_with(403); snapshot.assert_not_called(); h.reply.assert_not_called()
    def test_unsupported_type_body_drained(self):
        h,snapshot=self.rejected_handler(path='/secret/plan',content_type='text/plain')
        h.do_POST(); h.send_error.assert_called_once_with(415); self.assertEqual(h.rfile.tell(),len(h.rfile.getvalue())); snapshot.assert_not_called()
    def test_oversize_not_drained(self):
        h,snapshot=self.rejected_handler(length=4097)
        h.do_POST(); h.send_error.assert_called_once_with(403); self.assertEqual(h.rfile.tell(),0); snapshot.assert_not_called()
    def test_transfer_encoding_not_drained(self):
        h,snapshot=self.rejected_handler(transfer='chunked')
        h.do_POST(); h.send_error.assert_called_once_with(403); self.assertEqual(h.rfile.tell(),0); snapshot.assert_not_called()
    def test_truncated_body_rejected(self):
        h,snapshot=self.rejected_handler(path='/secret/plan',length=100)
        h.do_POST(); h.send_error.assert_called_once_with(400); snapshot.assert_not_called()
    def test_http(self):
        server=HTTPServer(('127.0.0.1',0),BaseHTTPRequestHandler); host=f'127.0.0.1:{server.server_port}'; route='/secret'; csrf='token'; server.RequestHandlerClass=c.handler_for(route,host,self.root,csrf,snapshot=lambda _:self.snap()); thread=threading.Thread(target=server.serve_forever,daemon=True); thread.start()
        def cleanup(): server.shutdown(); server.server_close(); thread.join()
        self.addCleanup(cleanup)
        def request(method,path,body=None,origin=None,host_override=None):
            conn=http.client.HTTPConnection(host,timeout=5); headers={'Host':host_override or host}
            if origin: headers['Origin']=origin
            if body is not None: headers['Content-Type']='application/x-www-form-urlencoded'
            try:
                conn.request(method,path,body,headers); r=conn.getresponse(); return r.status,r.read().decode('utf-8')
            finally: conn.close()
        self.assertEqual(request('GET',route)[0],200)
        self.assertEqual(request('GET',route,host_override='evil')[0],404)
        self.assertEqual(request('POST',route+'/plan','csrf=token&agent=codex-pilot','http://evil')[0],403)
        self.assertEqual(request('POST',route+'/plan','csrf=bad&agent=codex-pilot','http://'+host)[0],403)
        before=self.q.read_bytes()
        for _ in range(10):
            self.assertEqual(request('POST',route+'/dispatch','csrf=token','http://'+host)[0],403)
        self.assertEqual(before,self.q.read_bytes())
        status,body=request('POST',route+'/plan','csrf=token&agent=codex-pilot','http://'+host); self.assertEqual(status,200); self.assertIn('CLOUD_DISPATCH_DISABLED',body)
        f=dict(self.f,csrf=csrf,observed=c.now().isoformat()); status,body=request('POST',route+'/quota',urlencode(f),'http://'+host); self.assertEqual(status,200); self.assertIn('Kota ölçümü kaydedildi',body)
        self.assertEqual(request('POST',route+'/quota',urlencode(f),'http://'+host)[0],400)
