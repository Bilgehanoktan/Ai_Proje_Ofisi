"""Read-only dashboard for the accepted RC2/R08A stack. No dispatch or quota mutation."""
import argparse
import contextlib
import datetime as dt
import hashlib
import html
import json
import pathlib
import secrets
import sqlite3
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from socketserver import TCPServer
import manager
import controller
import runtime

VERSION = '0.3.0-preview-r09a'
ROOT = pathlib.Path(__file__).resolve().parent
MANAGER = 'AI-TM-v0.1.1'
REGISTRY = 'AI-TM-v0.2.1-rc2'
DISPATCHER = 'AI-TM-Dispatcher-v0.2.1-r08a'
DEPENDENCIES = {
    MANAGER: {'manager.py':'e243f86bfd0ceb8eddea4bd01c3f5bcee56473f7858b41fb63128591a867b14f', 'legacy_manager.py':'2ff560f3e339b60eb149729711d23d1e7be27280225059a6d78cd089b4418ce8'},
    REGISTRY: {'controller.py':'f8a9a0dac5ab68768a07497690f4006edc92f4e01b4b5fe2e69f0d6776fe05ff', 'runtime.py':'3748ccc5e74745d84764fb570c53d1b5e7ee4d5ef5740905a41270c6845c8a31'},
    DISPATCHER: {'dispatcher.py':'6542575a1715b05877c661daae2d153100784231ca332e077c6e28252e4c842e', 'controller.py':'f8a9a0dac5ab68768a07497690f4006edc92f4e01b4b5fe2e69f0d6776fe05ff', 'runtime.py':'3748ccc5e74745d84764fb570c53d1b5e7ee4d5ef5740905a41270c6845c8a31'}
}
EXPECTED = {'agy-hook-pilot':'agy-claude', 'codex-pilot':'codex-01'}


def verify(root, component):
    for name, expected in DEPENDENCIES[component].items():
        p = root / component / name
        if not p.is_file() or hashlib.sha256(p.read_bytes()).hexdigest() != expected:
            raise ValueError('DEPENDENCY_HASH_MISMATCH: '+component+'/'+name)


@contextlib.contextmanager
def readonly(path):
    if not path.is_file():
        raise ValueError('DATABASE_MISSING: '+path.name)
    with contextlib.closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=5)) as db:
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        yield db


def quota_data(root):
    verify(root,MANAGER)
    with readonly(root/MANAGER/'usage-v011.sqlite3') as db:
        result=[]
        for profile in manager.PROFILES:
            row=db.execute('SELECT * FROM quota WHERE profile=?',(profile,)).fetchone()
            remaining,status=manager.quota_remaining(db,profile)
            selected,reason=manager.decide(db,'normal',profile)
            result.append(dict(profile=profile,remaining=remaining,status=status,
                               snapshot=dict(row) if row else None,normal_policy=reason,
                               manual_review_eligible=selected==profile and reason=='MANUAL_CLOUD_APPROVAL_REQUIRED'))
        usage=[dict(x) for x in db.execute('SELECT profile,status,count(*) AS tasks,sum(total_tokens) AS reported_tokens,count(total_tokens) AS measured_tasks FROM tasks GROUP BY profile,status ORDER BY profile,status')]
        reserved=[dict(x) for x in db.execute("SELECT id,profile,kind FROM tasks WHERE status='RESERVED' ORDER BY id")]
    return dict(profiles=result,usage=usage,reserved=reserved)


def registry_data(root,probe=controller.probe):
    verify(root,REGISTRY)
    with readonly(root/REGISTRY/'registry.sqlite3') as db:
        rows=[dict(x) for x in db.execute('SELECT * FROM agents ORDER BY name')]
        events=db.execute('SELECT count(*) FROM observations').fetchone()[0]
    agents=[]
    for row in rows:
        if EXPECTED.get(row['name']) != row['profile']:
            live=controller.observation('UNKNOWN','UNSUPPORTED_PILOT')
        else:
            live=probe(row['terminal_id'],row['generation'],profile=row['profile'])
        agents.append(dict(name=row['name'],profile=row['profile'],terminal_id=row['terminal_id'],generation=row['generation'],recorded_at=row['updated'],recorded_state=row['state'],live=live))
    return dict(agents=agents,event_count=events)


def task_data(root):
    verify(root,DISPATCHER)
    with readonly(root/DISPATCHER/'tasks.sqlite3') as db:
        counts={x['state']:x['n'] for x in db.execute('SELECT state,count(*) n FROM tasks GROUP BY state')}
        rows=[dict(x) for x in db.execute('SELECT task_id,workspace,state,created,updated,evidence FROM tasks ORDER BY created DESC LIMIT 50')]
        pilot=db.execute('SELECT state,evidence FROM tasks WHERE task_id=?',('r08a-local-001',)).fetchone()
    def valid_local(x):
        try:
            e=json.loads(x['evidence'])
            return (x['state']=='SUCCEEDED_LOCAL' and e.get('mode')=='LOCAL_ONLY' and type(e.get('exit_code')) is int and e['exit_code']==0 and e.get('text')==runtime.MARKER and runtime.valid_id(e.get('terminal_id'),'term'))
        except (ValueError,TypeError,AttributeError): return False
    for x in rows:
        x['verified_local_evidence']=valid_local(x)
        del x['evidence'] # do not expose arbitrary task content
    return dict(counts=counts,recent=rows,pilot_evidence=bool(pilot and valid_local(pilot)))


def section(fn):
    try: return {'ok':True,'data':fn()}
    except (OSError,ValueError,sqlite3.Error,TypeError,KeyError,runtime.RuntimeErrorReport) as exc:
        msg=str(exc) if isinstance(exc,ValueError) and str(exc).startswith(('DEPENDENCY_HASH_MISMATCH:','DATABASE_MISSING:')) else type(exc).__name__
        return {'ok':False,'error':msg}


def snapshot(root=ROOT.parent,probe=controller.probe,server=controller.server,call=runtime.fixed_call):
    sections={}
    sections['server_before']=section(lambda:server(call))
    sections['quota']=section(lambda:quota_data(root))
    sections['registry']=section(lambda:registry_data(root,probe))
    sections['tasks']=section(lambda:task_data(root))
    sections['server_after']=section(lambda:server(call))
    ok=all(x['ok'] for x in sections.values())
    generation=sections['server_before'].get('data')
    stable=bool(generation and generation==sections['server_after'].get('data'))
    agents=sections['registry'].get('data',{}).get('agents',[])
    live_ok=stable and len(agents)==2 and {a['name']:a['profile'] for a in agents}==EXPECTED and all(a['generation']==generation and a['live']['state'] in ('RUNNING','RUNNING_UNCLASSIFIED') for a in agents)
    accepted=bool(ok and live_ok and sections['tasks']['data']['pilot_evidence'])
    return dict(version=VERSION,observed_at=dt.datetime.now(dt.timezone.utc).isoformat(),cloud_execution_enabled=False,read_only=True,ok=ok and stable,acceptance=accepted,sections=sections)


def render(s):
    def esc(x): return html.escape(str(x if x is not None else '—'),quote=True)
    def table(headers,rows):
        return '<div class="table"><table><thead><tr>'+''.join('<th>'+esc(x)+'</th>' for x in headers)+'</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+esc(x)+'</td>' for x in row)+'</tr>' for row in rows)+'</tbody></table></div>'
    def data(key): return s['sections'][key].get('data',{})
    def block(key,title,body):
        status=s['sections'][key]
        return '<section><h2>'+esc(title)+'</h2>'+(body if status['ok'] else '<p class="warn">'+esc(status['error'])+'</p>')+'</section>'
    q=data('quota'); a=data('registry'); t=data('tasks')
    qrows=[]
    for x in q.get('profiles',[]):
        saved=x['snapshot'] or {}
        qrows.append((x['profile'],saved.get('short'),saved.get('weekly'),x['remaining'],x['status'],x['normal_policy'],saved.get('checked'),saved.get('short_reset'),saved.get('weekly_reset')))
    agents=[(x['name'],x['profile'],x['live']['state'],x['live']['task_state'],x['live']['reason'],x['recorded_at']) for x in a.get('agents',[])]
    tasks=[(x['task_id'],x['state'],x['verified_local_evidence'],x['updated']) for x in t.get('recent',[])]
    usage=[(x['profile'],x['status'],x['tasks'],x['measured_tasks'],x['reported_tokens']) for x in q.get('usage',[])]
    banner='Canlı kabul kriterleri sağlandı' if s['acceptance'] else 'Canlı kabul eksik — inceleme gerekli'
    return '''<!doctype html><html lang="tr"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>AI-TM Control Center</title><style>
    *{box-sizing:border-box}body{margin:0;background:#0c1423;color:#e7eef9;font:15px system-ui,sans-serif}main{max-width:1500px;margin:auto;padding:32px}header{display:flex;justify-content:space-between;align-items:center;gap:16px;flex-wrap:wrap}h1{font-size:30px;margin:0}h2{font-size:18px;margin:0 0 14px}p{color:#a8b9d0}a{color:#e7eef9;background:#263c5a;padding:12px 20px;border-radius:8px;text-decoration:none}.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px;margin:24px 0}article,section{background:#152237;border:1px solid #293b53;border-radius:12px;padding:20px}article strong{display:block;font-size:25px;margin-top:8px}section{margin:14px 0}.table{overflow:auto}table{border-collapse:collapse;width:100%;font-size:13px}td,th{padding:11px;text-align:left;border-bottom:1px solid #293b53;white-space:nowrap}th{color:#9fb3cd}.warn{color:#f4bd68}.good{color:#75dfb0}small{color:#9fb3cd}footer{padding:15px 0;color:#9fb3cd}</style><main>'''+f'<header><div><h1>AI-TM Control Center</h1><p>{esc(VERSION)} · Sadece okuma · {esc(s["observed_at"])}</p></div><a href="">Yenile</a></header><p class="{"good" if s["acceptance"] else "warn"}">{esc(banner)}</p><div class="tiles"><article>Kayıtlı ajan<strong>{len(agents)}</strong></article><article>Yerel başarılı görev<strong>{esc(t.get("counts",{}).get("SUCCEEDED_LOCAL","—"))}</strong></article><article>Bulut yürütme<strong>KAPALI</strong></article><article>Kota uygun profiller<strong>{sum(x["manual_review_eligible"] for x in q.get("profiles",[]))}</strong></article></div>'+block('registry','Ajanlar · canlı süreç doğrulaması',table(['Ajan','Profil','Canlı durum','Görev','Neden','Son kayıt (UTC)'],agents))+block('quota','Kota ve politika · kayıtlı yüzde canlı kota değildir',table(['Profil','Kayıtlı kısa %','Kayıtlı hafta %','Geçerli kalan %','Durum','Normal görev kararı','Ölçüm (UTC)','Kısa reset','Hafta reset'],qrows))+block('tasks','Görev defteri · son 50 kayıt',table(['Görev','Durum','Yerel kanıt doğrulandı','Güncelleme (UTC)'],tasks))+block('quota','Token muhasebesi · yalnızca kaydedilen ölçümler',table(['Profil','Durum','Görev','Ölçülen görev','Raporlanan token'],usage) if usage else '<p>Raporlanmış token verisi yok veya görev defteri boş.</p>')+block('server_after','cmux sunucu nesli','<p>'+esc(data('server_after'))+'</p>')+'<footer>Bu panel görev göndermez, kota güncellemez, kayıtları değiştirmez. UNKNOWN görev tamamlandı anlamına gelmez. Eski kota kayıtları geçerli kullanım hakkı değildir.</footer></main></html>'


def handler_for(route,host,root):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.headers.get('Host')!=host or self.path!=route:
                self.send_error(404); return
            body=render(snapshot(root)).encode('utf-8')
            self.send_response(200)
            for k,v in {'Content-Type':'text/html; charset=utf-8','Content-Length':str(len(body)),'Cache-Control':'no-store','Content-Security-Policy':"default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",'X-Content-Type-Options':'nosniff','Referrer-Policy':'no-referrer'}.items(): self.send_header(k,v)
            self.end_headers(); self.wfile.write(body)
        def log_message(self,*args): pass
    return Handler


def serve(root):
    route='/'+secrets.token_urlsafe(24)
    # Single-threaded loopback-only service; no write endpoints.
    with HTTPServer(('127.0.0.1',0),BaseHTTPRequestHandler) as httpd:
        host='127.0.0.1:'+str(httpd.server_port)
        httpd.RequestHandlerClass=handler_for(route,host,root)
        url='http://'+host+route
        print('LOCAL_DASHBOARD: '+url,flush=True)
        webbrowser.open(url)
        try: httpd.serve_forever()
        except KeyboardInterrupt: pass


def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--version',action='version',version=VERSION); p.add_argument('--snapshot',action='store_true'); p.add_argument('--acceptance',action='store_true'); args=p.parse_args()
    if args.snapshot or args.acceptance:
        s=snapshot(); print(json.dumps(s,indent=2,ensure_ascii=True)); return 0 if (s['acceptance'] if args.acceptance else s['ok']) else 2
    serve(ROOT.parent); return 0

if __name__=='__main__': sys.exit(main())
