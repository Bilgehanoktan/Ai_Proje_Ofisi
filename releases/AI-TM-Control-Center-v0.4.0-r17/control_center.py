"""Interactive loopback control center. No cloud dispatch; user-approved direct Codex quota collection."""
import argparse
import contextlib
import datetime as dt
import hmac
import html
import json
from pathlib import Path
import re
import secrets
import sqlite3
import sys
import subprocess
import time
import webbrowser
from http.server import BaseHTTPRequestHandler
from threading import Lock, Thread
from urllib.parse import parse_qs
import dashboard as d
import manager
import quota_probe
import agent_manager
import kaggle_center
import inference_center
import resource_center
import task_page
import intelligent_router
from task_queue import Queue
from read_cache import BoundedHTTPServer, ProviderReads

VERSION='0.4.0-r17'
ROOT=d.ROOT
ALLOWED=('codex-01','agy-claude','agy-gemini')

def now(): return dt.datetime.now(dt.timezone.utc)
def esc(value): return html.escape(str(value),quote=True)

def fields(body, expected):
    f=parse_qs(body,keep_blank_values=True,strict_parsing=True,max_num_fields=12)
    if set(f)!=set(expected) or any(len(v)!=1 for v in f.values()):
        raise ValueError('INVALID_FIELDS')
    return {k:v[0] for k,v in f.items()}

def quota_input(f, at):
    if f['profile'] not in ALLOWED or f['confirm']!='YES': raise ValueError('PROFILE_OR_APPROVAL_REQUIRED')
    checked=dt.datetime.fromisoformat(f['observed'])
    if checked.utcoffset() is None: raise ValueError('MEASUREMENT_OFFSET_REQUIRED')
    age=(at-checked).total_seconds()
    if age<0 or age>120: raise ValueError('MEASUREMENT_NOT_FRESH_120_SECONDS')
    s,w=manager.percentage(f['short']),manager.percentage(f['weekly'])
    sr,wr=(manager.reset_time(f[k]) if f[k] else None for k in ('short_reset','weekly_reset'))
    if f['profile']=='codex-01' and not (sr and wr): raise ValueError('CODEX_RESET_TIMES_REQUIRED')
    if any(at>=dt.datetime.fromisoformat(x) for x in (sr,wr) if x): raise ValueError('RESET_ALREADY_PASSED')
    return f['profile'],s,w,checked.isoformat(),sr,wr

def save_snapshot(root,f,clock=now,*,source='R09B_MANUAL'):
    if source not in ('R09B_MANUAL','CODEX_APP_SERVER'): raise ValueError('INVALID_SOURCE')
    d.verify(root,d.MANAGER)
    path=root/d.MANAGER/'usage-v011.sqlite3'
    if not path.is_file(): raise ValueError('DATABASE_MISSING')
    # rw prohibits accidental creation. Preserve actual observation time, not submit time.
    with contextlib.closing(sqlite3.connect(path.resolve().as_uri()+'?mode=rw',uri=True,timeout=5)) as db:
        db.row_factory=sqlite3.Row
        with db:
            db.execute('BEGIN IMMEDIATE')
            profile,s,w,checked,sr,wr=quota_input(f,clock())
            if db.execute("SELECT 1 FROM tasks WHERE profile!='ollama' AND status='RESERVED'").fetchone(): raise ValueError('CLOUD_TASK_ALREADY_RESERVED')
            old=db.execute('SELECT checked FROM quota WHERE profile=?',(profile,)).fetchone()
            if old and dt.datetime.fromisoformat(old['checked'])>=dt.datetime.fromisoformat(checked): raise ValueError('MEASUREMENT_NOT_NEWER')
            db.execute('INSERT OR REPLACE INTO quota VALUES(?,?,?,?,?,?)',(profile,s,w,checked,sr,wr))
            manager.log(db,'MANUAL_QUOTA' if source=='R09B_MANUAL' else 'PROVIDER_QUOTA',profile,dict(short=s,weekly=w,short_reset=sr,weekly_reset=wr,observed=checked,source=source))
    return 'Kota ölçümü kaydedildi: '+profile

def collect_codex(root,f,probe=quota_probe.probe,clock=now):
    # Never accept a provider snapshot from a browser. The server collects it.
    email=f['email'].strip()
    if f['confirm']!='YES' or not re.fullmatch(r'[^\s@]{1,128}@[^\s@]{1,128}',email):
        raise ValueError('ACCOUNT_OR_APPROVAL_REQUIRED')
    d.verify(root,d.MANAGER)
    # Avoid calling provider if the existing database is absent or reserved.
    with d.readonly(root/d.MANAGER/'usage-v011.sqlite3') as db:
        if db.execute("SELECT 1 FROM tasks WHERE profile!='ollama' AND status='RESERVED'").fetchone():
            raise ValueError('CLOUD_TASK_ALREADY_RESERVED')
    try:
        r=probe(quota_probe.CMD,email)
    except quota_probe.Blocked:
        raise ValueError('PROVIDER_PROBE_BLOCKED') from None
    if r.get('profile')!='codex-01' or r.get('source')!='CODEX_APP_SERVER' or r.get('rate_limit_reached_reported') is not False or r.get('cloud_execution_enabled') is not False or r.get('manager_written') is not False:
        raise ValueError('PROVIDER_SNAPSHOT_NOT_ELIGIBLE')
    data=dict(profile='codex-01',confirm='YES',observed=r['checked'],short=r['short'],weekly=r['weekly'],short_reset=r['short_reset'],weekly_reset=r['weekly_reset'])
    msg=save_snapshot(root,data,clock,source='CODEX_APP_SERVER')
    # Explicit allowlist: no account identifiers or raw RPC messages in response.
    result={k:r[k] for k in ('profile','source','checked','short','weekly','short_reset','weekly_reset','remaining','credits_reported','has_credits','unlimited_credits','paid_fallback_verified')}
    result.update(manager_written=True,cloud_execution_enabled=False)
    return msg,result

# All poll mutations are serialized with HTTP writes. Views use a short state lock.
# Explicitly authorized for one hour, every ten minutes, and never persisted.
class Polling:
    def __init__(self,root,probe=quota_probe.probe,clock=time.monotonic,collect=collect_codex):
        self.root,self.probe,self.clock,self.collect=root,probe,clock,collect
        self.state_lock = Lock()
        self.email=None; self.end=0; self.due=0; self.status='STOPPED'; self.last=None
    def view(self):
        with self.state_lock:
            return dict(active=self.email is not None,status=self.status,last=self.last,
                        next_in_seconds=max(0,int(self.due-self.clock())) if self.email else None,
                        remaining_seconds=max(0,int(self.end-self.clock())) if self.email else None)
    def ready(self):
        with self.state_lock:
            return self.email is not None and (self.clock() >= self.end or self.clock() >= self.due)
    def stop(self,status='STOPPED'):
        with self.state_lock:
            self.email=None; self.end=0; self.due=0; self.status=status
    def start(self,f):
        if self.email is not None: raise ValueError('POLL_ALREADY_ACTIVE')
        email=f['email'].strip()
        if f['confirm']!='YES' or not re.fullmatch(r'[^\s@]{1,128}@[^\s@]{1,128}',email):
            raise ValueError('ACCOUNT_OR_APPROVAL_REQUIRED')
        with self.state_lock:
            self.email=email; self.end=self.clock()+3600; self.due=self.clock(); self.last=None
            self.status='ACTIVE'
        self.tick()
        if self.email is None: raise ValueError(self.status)
        return self.view()
    def tick(self):
        if self.email is None: return
        at=self.clock()
        if at>=self.end: self.stop('EXPIRED'); return
        if at<self.due: return
        try:
            _,r=self.collect(self.root,dict(email=self.email,confirm='YES'),probe=self.probe)
            with self.state_lock:
                self.last=r['checked']; self.status='ACTIVE'
                self.due=self.clock()+600
            if self.clock()>=self.end: self.stop('EXPIRED')
        except Exception:
            # Never retry automatically after failure; no account or error text in status.
            self.stop('POLL_FAILED_REVIEW_REQUIRED')

LOCAL_WORKSPACE='ws_b6f1bc9f9bf0d3a19ef2607c14bfe237'
def local_task(root,f,run=subprocess.run):
    if f['confirm']!='YES' or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,63}',f['task_id']):
        raise ValueError('LOCAL_APPROVAL_OR_ID_REQUIRED')
    d.verify(root,d.DISPATCHER)
    directory=root/d.DISPATCHER
    with d.readonly(directory/'tasks.sqlite3') as db:
        if db.execute('SELECT 1 FROM tasks WHERE task_id=?',(f['task_id'],)).fetchone():
            raise ValueError('TASK_ALREADY_RECORDED_NO_RETRY')
        if db.execute("SELECT 1 FROM tasks WHERE state IN ('IN_FLIGHT','UNCERTAIN')").fetchone():
            raise ValueError('UNRESOLVED_LOCAL_TASK')
    try:
        completed=run([sys.executable,'-B',str(directory/'dispatcher.py'),'run-local','--task-id',f['task_id'],'--workspace',LOCAL_WORKSPACE,'--approve-local'],cwd=directory,capture_output=True,timeout=120)
    except (OSError,subprocess.TimeoutExpired):
        raise ValueError('LOCAL_OUTCOME_UNCERTAIN_INSPECT_LEDGER') from None
    if completed.returncode!=0: raise ValueError('LOCAL_OUTCOME_NOT_VERIFIED_INSPECT_LEDGER')
    with d.readonly(directory/'tasks.sqlite3') as db:
        row=db.execute('SELECT state,workspace,evidence FROM tasks WHERE task_id=?',(f['task_id'],)).fetchone()
        if not row or row['state']!='SUCCEEDED_LOCAL' or row['workspace']!=LOCAL_WORKSPACE: raise ValueError('LOCAL_EVIDENCE_MISSING')
        e=json.loads(row['evidence'])
        if not (e.get('mode')=='LOCAL_ONLY' and type(e.get('exit_code')) is int and e['exit_code']==0 and e.get('text')==d.runtime.MARKER and d.runtime.valid_id(e.get('terminal_id'),'term')):
            raise ValueError('LOCAL_EVIDENCE_INVALID')
    return dict(task_id=f['task_id'],state='SUCCEEDED_LOCAL',verified=True,cloud_execution_enabled=False)

def plan(s,agent):
    if agent not in d.EXPECTED: raise ValueError('UNKNOWN_AGENT')
    sections=s['sections']; profile=d.EXPECTED[agent]
    a=next((a for a in sections['registry'].get('data',{}).get('agents',[]) if a['name']==agent),None)
    q=next((q for q in sections['quota'].get('data',{}).get('profiles',[]) if q['profile']==profile),None)
    eligible=bool(s['ok'] and a and a['profile']==profile and a['generation']==sections['server_before'].get('data') and a['live']['state'] in ('RUNNING','RUNNING_UNCLASSIFIED') and q and q['manual_review_eligible'])
    return dict(agent=agent,profile=profile,process_state=a['live']['state'] if a else 'UNKNOWN',task_state=a['live']['task_state'] if a else 'UNKNOWN',quota_policy=q['normal_policy'] if q else 'UNKNOWN',manual_review_eligible=eligible,dispatch_allowed=False,reason='CLOUD_DISPATCH_DISABLED')

def render(s,route,csrf,monitor=False,message='',result=None,poll=None):
    page=d.render(s).replace(d.VERSION,VERSION).replace('Sadece okuma','Manuel yönetim / canlı izleme').replace('Bu panel görev göndermez, kota güncellemez, kayıtları değiştirmez.','Bu panel yalnızca açık onaylı kota kayıtlarını ve sabit yerel test görevlerini yönetir. Bulut görevi göndermez.').replace('href=""','href="'+esc(route if not monitor else route+'/monitor')+'"')
    css='''<style>main{max-width:1600px;padding:24px}body{font-size:16px}h1{font-size:32px}table{font-size:14px}.controls{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:16px}label{display:block;margin:12px 0 5px;color:#b9cce6}input,select,button{font:inherit;border-radius:7px;border:1px solid #466080;padding:10px;background:#0e1b2d;color:#eef4ff}input:not([type=checkbox]),select{width:100%}button{cursor:pointer;background:#32588a;margin-top:14px}nav{display:flex;gap:10px;flex-wrap:wrap;margin:18px 0}code,pre{white-space:pre-wrap;overflow-wrap:anywhere} .hint{font-size:13px} </style>'''
    page=page.replace('<main>',css+'<main>',1)
    nav=f'<nav><a href="{esc(route)}">Yönetim</a><a href="{esc(route)}/monitor">Otomatik izle (30 sn)</a><a href="{esc(route)}/agents">Live Agent Manager</a><a href="{esc(route)}/kaggle">Kaggle Compute Center</a><a href="{esc(route)}/inference">DeepSeek Inference Center</a><a href="{esc(route)}/resources">Birleşik Kaynak Yönetimi</a><a href="{esc(route)}/tasks">Merkezi Task Manager</a></nav>'
    notice='<p class="warn">'+esc(message)+'</p>' if message else ''
    if monitor:
        controls='<p class="hint">30 saniyede bir yenilenir. Bu görünümden kayıt değiştirilemez.</p>'
        page=page.replace('<title>','<meta http-equiv="refresh" content="30"><title>',1)
    else:
        hidden=f'<input type="hidden" name="csrf" value="{esc(csrf)}">'
        options=''.join(f'<option>{esc(x)}</option>' for x in ALLOWED)
        agents=''.join(f'<option>{esc(x)}</option>' for x in d.EXPECTED)
        example=dt.datetime.now().astimezone().isoformat(timespec='seconds')
        controls=f'''<div class="controls"><section><h2>Manuel kota kaydı</h2><p class="hint">Sağlayıcının güncel ekranından ölç. Eski veriyi yenileme olarak kaydetme. Tarihleri ISO 8601 ve saat dilimiyle gir. Codex için iki reset zorunlu.</p><form method="post" action="{esc(route)}/quota">{hidden}<label>Profil</label><select name="profile">{options}</select><label>5 saat / kısa kota kalan %</label><input name="short" type="number" min="0" max="100" step="any" required><label>Haftalık kota kalan %</label><input name="weekly" type="number" min="0" max="100" step="any" required><label>Gerçek ölçüm zamanı (en fazla 120 sn önce)</label><input name="observed" placeholder="{esc(example)}" required><label>Kısa reset</label><input name="short_reset" placeholder="2026-12-01T05:16:00+03:00"><label>Haftalık reset</label><input name="weekly_reset" placeholder="2026-12-06T23:28:00+03:00"><label><input type="checkbox" name="confirm" value="YES" required> Güncel sağlayıcı ölçümünü doğruladım; kaydı onaylıyorum.</label><button type="submit">Kota kaydet</button></form></section><section><h2>Görev ön kontrolü</h2><p>Canlı ajan kimliği, kayıtlı kota ve %20 rezerv politikası değerlendirilir. Bu işlem modele görev göndermez.</p><form method="post" action="{esc(route)}/plan">{hidden}<label>Ajan</label><select name="agent">{agents}</select><button type="submit">Ön kontrol yap</button></form>'''
        if result is not None: controls+='<pre>'+esc(json.dumps(result,indent=2,ensure_ascii=False))+'</pre>'
        controls+='</section></div>'
        controls+=f'''<section><h2>Codex — sağlayıcıdan kota ölç ve kaydet</h2><p class="hint">App Server üzerinden gerçek kota ölçümü. Yalnızca codex-01 (ChatGPT Plus). E-posta sadece yerel hesap doğrulaması için kullanılır, kaydedilmez. Model görevi gönderilmez. Otomatik sorgu ancak ayrı süreli takip onayı ile yapılır.</p><form method="post" action="{esc(route)}/collect-codex">{hidden}<label>Codex hesabının e-posta adresi</label><input name="email" type="email" maxlength="257" autocomplete="off" required><label><input type="checkbox" name="confirm" value="YES" required> Bu hesaptan güncel kota ölçümü alınmasını ve kaydedilmesini onaylıyorum.</label><button type="submit">Codex kotasını ölç ve kaydet</button></form></section>'''
    if poll is not None:
        state=poll.view()
        follow=f'<section><h2>Codex · süreli otomatik kota takibi</h2><p>Durum: {esc(state["status"])} · Son ölçüm: {esc(state["last"] or "—")} · Sonraki ölçüm (sn): {esc(state["next_in_seconds"])} · Kalan takip süresi (sn): {esc(state["remaining_seconds"])}</p><p class="hint">10 dakikada bir, en fazla 1 saat; panel sunucusu açıkken. Hata halinde durur. E-posta yalnızca süreç belleğinde tutulur. Antigravity için otomatik sağlayıcı çağrısı yapılmaz.</p>'
        if not monitor:
            if state['active']:
                follow+=f'<form method="post" action="{esc(route)}/poll-stop">{hidden}<button>Otomatik takibi durdur</button></form>'
            else:
                follow+=f'<form method="post" action="{esc(route)}/poll-start">{hidden}<label>Codex hesap e-postası</label><input name="email" type="email" maxlength="257" autocomplete="off" required><label><input type="checkbox" name="confirm" value="YES" required> Bir saat süreyle 10 dakikada bir ölçüm ve kayıt yapılmasını onaylıyorum.</label><button>Otomatik takibi başlat</button></form>'
        controls=follow+'</section>'+controls
        if not monitor:
            ident='r11-local-'+secrets.token_hex(6)
            controls+=f'<section><h2>Yerel görev çalıştır</h2><p class="hint">Yalnızca R08A sabit echo testi. Model kullanılmaz; rastgele komut çalıştırılmaz. Belirsiz bir sonuçta tekrar gönderme.</p><form method="post" action="{esc(route)}/local-task">{hidden}<label>Görev kimliği</label><input name="task_id" value="{ident}" maxlength="64" required><label><input type="checkbox" name="confirm" value="YES" required> Sabit yerel testin yürütülmesini onaylıyorum.</label><button>Yerel testi çalıştır</button></form></section>'
        controls+='<section><h2>Sağlayıcı politikası</h2><p>Antigravity: manuel /usage ve manuel kota kaydı. Codex: otomatik kota takibi desteklenir; bulut görevi ve ücretli kredi fallback kapıları henüz kapalı. Gerçek token ölçümü yok.</p></section>'
    return page.replace('</header>','</header>'+nav+notice+controls,1)

def handler_for(route,host,root,csrf,snapshot=d.snapshot,probe=quota_probe.probe,poll=None,local=local_task,kaggle=kaggle_center.collect,agents=None,gpu=inference_center.collect,reads=None,writes=None,tasks=None):
    origin='http://'+host
    queue = tasks if tasks is not None else (Queue(root / "ai-tm-r16-tasks.sqlite3") if root is not None else None)
    task_actions = {"create": ("title", "target", "priority", "timeout", "dependency", "request_id"),
                    "route": ("title", "kind", "priority", "timeout", "dependency", "request_id"),
                    "approve": ("task",), "cancel": ("task",), "retry": ("task",), "run": ()}
    task_routes = {route+"/tasks/"+action: action for action in task_actions} if queue else {}
    agent_view = agents if agents is not None else agent_manager.AgentManager(snapshot=snapshot, hooks=agent_manager.hook_diagnostics)
    last_gpu = {}
    history = resource_center.History()
    writer = writes if writes is not None else Lock()

    def render_cached(page, status):
        message = {"LOADING": "Sağlayıcı verisi alınıyor.", "STALE": "Son kayıt gösteriliyor. Canlı veri güncel değil.",
                   "ERROR": "Sağlayıcı okunamadı. Yenilemeyi deneyin."}.get(status)
        return page.replace("<main>", f'<main><p role="status">{message}</p>', 1) if message else page

    def empty_snapshot():
        return dict(acceptance=False, observed_at="—", sections={
            key: dict(ok=False, error="Canlı veri alınıyor")
            for key in ("registry", "quota", "tasks", "server_after")})

    def gpu_snapshot():
        return (reads.peek("gpu") or {}) if reads else last_gpu

    def write_snapshot():
        if reads:
            with reads.groups["cmux"]:
                return snapshot(root)
        return snapshot(root)

    def read_view(key, domain, loader, ttl, failed=lambda _: False):
        return reads.request(key, domain, loader, ttl, failed) if reads else (loader(), "FRESH")

    def get_kaggle():
        data = kaggle()
        history.record(data)
        return data
    def route_task(form):
        previous = queue.routing_receipt(form["request_id"])
        if previous is not None:
            return previous
        kind = form["kind"]
        if root is None or kind == "smoke":
            return intelligent_router.decide(kind, form["timeout"], [], {})
        if kind not in intelligent_router.KINDS:
            raise ValueError("Görev türü tanınmıyor.")
        kaggle_data, kaggle_status = ({}, "UNKNOWN")
        agent_data, agent_status = ({}, "UNKNOWN")
        if kind in ("inference", "tpu-check"):
            kaggle_data, kaggle_status = read_view("kaggle", "kaggle", get_kaggle, 35,
                                                  lambda item: not item["connected"])
        else:
            agent_data, agent_status = read_view("agents", "cmux", lambda: agent_view.refresh(root), 10,
                                                 lambda item: not item["connected"])
        resources, _ = resource_center.build(root, kaggle_data or {}, kaggle_status, history)
        report = (gpu_snapshot().get("report") or {})
        telemetry = {}
        if report.get("evidence") == "VERIFIED" and report.get("load") is not None:
            telemetry["kaggle-gpu"] = {"seconds": report["generation"] + report["load"]}
        return intelligent_router.decide(form["kind"], form["timeout"], resources,
                                         agent_data if agent_status == "FRESH" and agent_data else {},
                                         telemetry=telemetry)

    routes=(route+'/inference/preview',route+'/quota',route+'/plan',route+'/collect-codex')+((route+'/poll-start',route+'/poll-stop',route+'/local-task') if poll is not None else ())+tuple(task_routes)
    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup(); self.connection.settimeout(15)
        def valid_host(self): return self.headers.get_all('Host')==[host]
        def reply(self,body,status=200):
            body=body.encode('utf-8'); self.send_response(status)
            for k,v in {'Content-Type':'text/html; charset=utf-8','Content-Length':str(len(body)),'Cache-Control':'no-store','Content-Security-Policy':"default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",'X-Content-Type-Options':'nosniff','Referrer-Policy':'same-origin'}.items(): self.send_header(k,v)
            self.end_headers(); self.wfile.write(body)
        def do_GET(self):
            pages = ("", "/monitor", "/kaggle", "/agents", "/inference", "/resources") + (("/tasks",) if queue else ())
            if not self.valid_host() or self.path not in tuple(route+x for x in pages):
                self.send_error(404)
                return
            if self.path == route+'/tasks':
                try:
                    self.reply(task_page.render(queue, route, csrf))
                except (OSError, sqlite3.Error):
                    self.send_error(503)
                return
            if self.path == route+'/inference':
                data, status = read_view("gpu", "kaggle", gpu, 45, lambda item: bool(item.get("error")))
                if reads is None:
                    last_gpu.update(data)
                page = inference_center.render(data or {}, route, csrf)
            elif self.path == route+'/agents':
                data, status = read_view("agents", "cmux", lambda: agent_view.refresh(root), 10,
                                         lambda item: not item["connected"])
                if data is not None and status == "STALE":
                    stale = []
                    for row in data["agents"]:
                        native = dict(row["native"], state="UNKNOWN", reason="STALE_READ",
                                      heartbeat=None, task=None, model=None)
                        stale.append(dict(row, state="UNKNOWN", terminal="UNKNOWN", native=native))
                    data = dict(data, agents=stale, connected=False)
                page = agent_manager.render(data or dict(agents=[], events=[], errors=[], observed_at=None,
                                                        connected=False), route)
            elif self.path in (route+'/kaggle', route+'/resources'):
                data, status = read_view("kaggle", "kaggle", get_kaggle, 35,
                                         lambda item: not item["connected"])
                if self.path.endswith("/resources"):
                    items, ledger = resource_center.build(root, data or {}, status, history)
                    page = resource_center.render(items, ledger, route)
                else:
                    blank = dict(quotas=None, jobs={}, pilot=None, measured=None, report=None,
                                 pilot_state=None, errors={}, connected=False)
                    page = kaggle_center.render(data or blank, route)
            else:
                data, status = read_view("dashboard", "cmux", lambda: snapshot(root), 10,
                                         lambda item: not item["ok"])
                if data is not None and status == "STALE":
                    data = dict(data, acceptance=False)
                page = render(data or empty_snapshot(),route,csrf,monitor=self.path.endswith('/monitor'),poll=poll)
            self.reply(render_cached(page, status))

        def do_POST(self):
            # HTTP/1.0: close after each response. On Windows, closing a socket
            # with a pending request body may reset it before the client reads 403.
            # Consume only a bounded, unambiguous body, even for forbidden routes.
            # Never parse, render or mutate data before authorization.
            self.close_connection = True
            forbidden = (not self.valid_host() or self.path not in routes or self.headers.get_all('Origin')!=[origin])
            limit = 8192 if self.path == route+'/inference/preview' else 4096
            lengths=self.headers.get_all('Content-Length') or []
            if self.headers.get('Transfer-Encoding') is not None:
                self.send_error(403 if forbidden else 415); return
            if len(lengths)!=1 or not re.fullmatch(r'[0-9]{1,10}',lengths[0]) or not 0<=int(lengths[0])<=limit:
                self.send_error(403 if forbidden else 400); return
            length=int(lengths[0])
            try:
                body=self.rfile.read(length)
            except OSError:
                self.send_error(403 if forbidden else 400); return
            if len(body)!=length:
                self.send_error(403 if forbidden else 400); return
            if forbidden:
                self.send_error(403); return
            if self.headers.get('Content-Type','').split(';')[0]!='application/x-www-form-urlencoded':
                self.send_error(415); return
            if not body:
                self.send_error(400); return
            try:
                raw=body.decode('utf-8')
                if self.path in task_routes:
                    action = task_routes[self.path]
                    try:
                        form = fields(raw, ('csrf', *task_actions[action]))
                        if not hmac.compare_digest(form.pop('csrf').encode(), csrf.encode()):
                            self.send_error(403)
                            return
                        if action == "create":
                            queue.create(**form)
                            notice = "Görev oluşturuldu. İnsan onayı bekleniyor."
                        elif action == "route":
                            decision = route_task(form)
                            chosen = decision["chosen"]
                            if chosen:
                                kind = form.pop("kind")
                                if kind != decision["kind"]:
                                    raise ValueError("Karar türü değişti.")
                                queue.create(**form, target=chosen["target"], decision=decision)
                                notice = "Yönlendirme kaydedildi. İnsan onayı bekleniyor."
                            else:
                                notice = "Uygun hedef bulunamadı. Kaynak veya ajan verisi yenilenince tekrar deneyin."
                            self.reply(task_page.render(queue, route, csrf, notice, decision))
                            return
                        elif action == "run":
                            notice = queue.run_next()
                        else:
                            queue.change(form["task"], action)
                            notice = "Görev kaydı güncellendi."
                        self.reply(task_page.render(queue, route, csrf, notice))
                    except ValueError as exc:
                        notice = str(exc) if str(exc) in ("Bağımlılık bulunamadı.", "Görev bu işlem için uygun değil.") else "Görev işlemi doğrulanamadı."
                        self.reply(task_page.render(queue, route, csrf, notice), 400)
                    except (OSError, sqlite3.Error):
                        self.send_error(503)
                    return
                if self.path == route+'/inference/preview':
                    try:
                        f = fields(raw, ('csrf','model','gpu','prompt','max_tokens','temperature','review'))
                        if not hmac.compare_digest(f.pop('csrf').encode(), csrf.encode()):
                            self.send_error(403)
                            return
                        plan_data = inference_center.preview(f)
                    except (ValueError, OverflowError):
                        self.reply(inference_center.render(gpu_snapshot(), route, csrf, error='Önizleme girdilerini kontrol et.'), 400)
                        return
                    self.reply(inference_center.render(gpu_snapshot(), route, csrf, plan=plan_data))
                    return
                quota=self.path.endswith('/quota')
                collect=self.path.endswith('/collect-codex')
                start=self.path.endswith('/poll-start'); stop=self.path.endswith('/poll-stop'); loc=self.path.endswith('/local-task')
                f=fields(raw,('csrf','profile','short','weekly','observed','short_reset','weekly_reset','confirm') if quota else ('csrf','email','confirm') if collect or start else ('csrf',) if stop else ('csrf','task_id','confirm') if loc else ('csrf','agent'))
                if not hmac.compare_digest(f.pop('csrf').encode(),csrf.encode()): self.send_error(403); return
                with writer:
                    if reads and (quota or collect or start or stop or loc):
                        reads.invalidate("dashboard", "agents")
                    try:
                        if start:
                            result=poll.start(f); self.reply(render(write_snapshot(),route,csrf,message='Otomatik takip baslatildi',result=result,poll=poll))
                        elif stop:
                            poll.stop(); self.reply(render(write_snapshot(),route,csrf,message='Otomatik takip durduruldu',poll=poll))
                        elif loc:
                            result=local(root,f); self.reply(render(write_snapshot(),route,csrf,message='Yerel gorev dogrulandi',result=result,poll=poll))
                        elif quota:
                            if poll is not None and poll.email is not None and f['profile']=='codex-01': raise ValueError('STOP_POLL_BEFORE_MANUAL_CODEX_WRITE')
                            msg=save_snapshot(root,f)
                            self.reply(render(write_snapshot(),route,csrf,message=msg,poll=poll))
                        elif collect:
                            if poll is not None and poll.email is not None: raise ValueError('STOP_POLL_BEFORE_MANUAL_CODEX_WRITE')
                            msg,result=collect_codex(root,f,probe=probe)
                            self.reply(render(write_snapshot(),route,csrf,message=msg,result=result,poll=poll))
                        else:
                            s=write_snapshot(); self.reply(render(s,route,csrf,result=plan(s,f['agent']),poll=poll))
                    finally:
                        if reads and (quota or collect or start or stop or loc):
                            reads.invalidate("dashboard", "agents")
            except (ValueError,TypeError,KeyError,OverflowError,sqlite3.Error,OSError) as exc:
                self.reply(render(write_snapshot(),route,csrf,message='İşlem doğrulanamadı; yeniden göndermeden önce mevcut kaydı incele. '+(str(exc) if isinstance(exc,ValueError) else type(exc).__name__),poll=poll),400)
        def log_message(self,*args): pass
    return Handler

def serve(root):
    route='/'+secrets.token_urlsafe(24); csrf=secrets.token_urlsafe(32)
    poll=Polling(root)
    reads = ProviderReads()
    writes = Lock()

    def tick():
        try:
            if poll.ready():
                reads.invalidate("dashboard", "agents")
                try:
                    poll.tick()
                finally:
                    reads.invalidate("dashboard", "agents")
        finally:
            writes.release()

    class Server(BoundedHTTPServer):
        def service_actions(self):
            if poll.ready() and writes.acquire(blocking=False):
                try:
                    Thread(target=tick, name="authorized-quota-poll").start()
                except RuntimeError:
                    writes.release()
                    raise

    try:
        with Server(('127.0.0.1',0),BaseHTTPRequestHandler) as httpd:
            host='127.0.0.1:'+str(httpd.server_port)
            httpd.RequestHandlerClass=handler_for(route,host,root,csrf,poll=poll,reads=reads,writes=writes)
            url='http://'+host+route; print('LOCAL_DASHBOARD: '+url,flush=True); webbrowser.open(url)
            try: httpd.serve_forever()
            except KeyboardInterrupt: pass
    finally:
        with writes:
            poll.stop()
        reads.close()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--version', action='version', version=VERSION)
    p.add_argument('--acceptance', action='store_true')
    p.add_argument('--runtime-root', type=Path, default=ROOT.parent,
                   help='Directory containing the existing Manager, Registry and Dispatcher.')
    args=p.parse_args()
    root = args.runtime_root.resolve()
    if args.acceptance:
        s=d.snapshot(root); print(json.dumps({'version':VERSION,'data_acceptance':s['acceptance'],'cloud_execution_enabled':False,'automatic_dispatch_enabled':False,'data':s},indent=2)); return 0 if s['acceptance'] else 2
    serve(root); return 0
if __name__=='__main__': sys.exit(main())
