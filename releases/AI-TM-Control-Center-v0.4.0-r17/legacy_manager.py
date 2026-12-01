"""Local-first token manager PoC. No paid API calls; cloud execution is manual."""
import argparse, datetime as dt, hashlib, json, pathlib, shutil, sqlite3, sys, urllib.request, urllib.error
ROOT = pathlib.Path(__file__).resolve().parent
PROVIDERS = ('codex', 'gemini', 'ollama')
UTC = dt.timezone.utc

def now(): return dt.datetime.now(UTC)
def stamp(): return now().isoformat()
def connect(path=None):
    db = sqlite3.connect(path or ROOT/'usage.sqlite3', timeout=10)
    db.row_factory = sqlite3.Row
    db.executescript('''CREATE TABLE IF NOT EXISTS quota(provider TEXT PRIMARY KEY, short_remaining INTEGER NOT NULL, long_remaining INTEGER, checked TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tasks(id TEXT PRIMARY KEY, provider TEXT NOT NULL, kind TEXT NOT NULL, status TEXT NOT NULL, created TEXT NOT NULL, finished TEXT, input_tokens INTEGER, output_tokens INTEGER, cached_tokens INTEGER, total_tokens INTEGER, note TEXT, prompt_hash TEXT);
''')
    return db

def quota_remaining(db, provider, at=None):
    q=db.execute('SELECT * FROM quota WHERE provider=?',(provider,)).fetchone()
    if not q: return None, 'NO_QUOTA_SNAPSHOT'
    if ((at or now())-dt.datetime.fromisoformat(q['checked'])).total_seconds()>1800: return None,'STALE_QUOTA_SNAPSHOT'
    return min(x for x in (q['short_remaining'],q['long_remaining']) if x is not None),'OK'

def decide(db, kind):
    if kind in ('docs','simple'): return 'ollama','LOCAL_FIRST'
    provider='gemini' if kind=='research' else 'codex'
    if db.execute("SELECT 1 FROM tasks WHERE provider IN ('codex','gemini') AND status='RESERVED'").fetchone(): return None,'CLOUD_TASK_ALREADY_RESERVED'
    q,reason=quota_remaining(db,provider)
    if q is None: return None,reason+':'+provider
    if q<=20: return None,'RESERVE_20_PERCENT:'+provider
    if q<=40 and kind!='critical': return None,'CRITICAL_ONLY:'+provider
    return provider,'MANUAL_CLOUD_APPROVAL_REQUIRED'

def bounded(value):
    n=int(value)
    if not 0<=n<=100: raise argparse.ArgumentTypeError('Expected 0..100')
    return n

def count(v):
    if isinstance(v,int) and not isinstance(v,bool) and v>=0: return v
    raise ValueError('Invalid or missing token count')

def parse_codex(path):
    totals=[0,0,0]; found=False
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        if not line.strip(): continue
        e=json.loads(line)
        if e.get('type')=='turn.completed':
            u=e['usage']; i=count(u['input_tokens']); o=count(u['output_tokens']); c=count(u.get('cached_input_tokens',0))
            if c>i: raise ValueError('Cached tokens exceed input')
            totals=[a+b for a,b in zip(totals,(i,o,c))]; found=True
    if not found: raise ValueError('No completed Codex turn with usage; use close to mark unknown')
    return (*totals,totals[0]+totals[1])

def parse_gemini(path):
    e=json.loads(path.read_text(encoding='utf-8-sig')); models=e['stats']['models']
    if not models: raise ValueError('No Gemini model stats')
    i=o=c=t=0
    for v in models.values():
        u=v['tokens']; i+=count(u['prompt']); o+=count(u['candidates']); c+=count(u.get('cached',0)); t+=count(u['total'])
    return i,o,c,t

def finish(db, task, status, counts=None, note=None):
    if counts is None: counts=(None,)*4
    with db:
        row=db.execute("UPDATE tasks SET status=?,finished=?,input_tokens=?,output_tokens=?,cached_tokens=?,total_tokens=?,note=? WHERE id=? AND status='RESERVED'",(status,stamp(),*counts,note,task))
        if row.rowcount!=1: raise ValueError('Unknown task or task is not RESERVED')
        # Require a new quota reading after every cloud execution/closure.
        db.execute('DELETE FROM quota WHERE provider=(SELECT provider FROM tasks WHERE id=?)',(task,))

def local_generate(prompt):
    payload={'model':'qwen2.5-coder:7b','prompt':prompt,'stream':False,'options':{'num_predict':512,'num_ctx':4096},'keep_alive':0}
    # Explicitly bypass environment proxies; fixed loopback URL.
    req=urllib.request.Request('http://127.0.0.1:11434/api/generate',data=json.dumps(payload).encode(),headers={'Content-Type':'application/json'})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req,timeout=120) as r: data=json.load(r)
    if data.get('done') is not True: raise ValueError('Ollama response incomplete')
    i=count(data['prompt_eval_count']); o=count(data['eval_count'])
    return data.get('response',''),(i,o,count(data.get('prompt_eval_cached_count',0)),i+o)

def main():
    p=argparse.ArgumentParser(description=__doc__); sub=p.add_subparsers(dest='cmd',required=True)
    sub.add_parser('preflight'); sub.add_parser('status')
    q=sub.add_parser('quota'); q.add_argument('provider',choices=PROVIDERS[:2]); q.add_argument('remaining',type=bounded); q.add_argument('--long',type=bounded)
    for name in ('plan','reserve'):
        a=sub.add_parser(name); a.add_argument('kind',choices=['simple','docs','research','normal','critical']);
        if name=='reserve': a.add_argument('id')
    a=sub.add_parser('local'); a.add_argument('id'); a.add_argument('prompt_file',type=pathlib.Path)
    a=sub.add_parser('import'); a.add_argument('id'); a.add_argument('trace',type=pathlib.Path); a.add_argument('--failed',action='store_true')
    a=sub.add_parser('close'); a.add_argument('id'); a.add_argument('--note',default='Usage unavailable or task cancelled')
    a=p.parse_args(); db=connect()
    if a.cmd=='preflight':
        for x in ('git','node','npm','codex','gemini','ollama','cmux'): print(f'{x}: {shutil.which(x) or "NOT FOUND"}')
        try:
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open('http://127.0.0.1:11434/api/tags',timeout=3) as r: print('Ollama models:',', '.join(m['name'] for m in json.load(r)['models']))
        except Exception as e: print('Ollama local API unavailable:',type(e).__name__)
        print('No cloud request sent. No install attempted.'); return
    if a.cmd=='status':
        for x in PROVIDERS[:2]: print(x,quota_remaining(db,x))
        print('Ledger totals (unknown usage excluded, totals are provider-specific):')
        for r in db.execute('SELECT provider,status,count(*) tasks,sum(total_tokens) tokens FROM tasks GROUP BY provider,status'): print(dict(r))
        print('Reserved tasks:',[dict(r) for r in db.execute("SELECT id,provider,kind,created FROM tasks WHERE status='RESERVED'")]); return
    if a.cmd=='quota':
        with db: db.execute('INSERT OR REPLACE INTO quota VALUES (?,?,?,?)',(a.provider,a.remaining,a.long,stamp()))
        print('QUOTA_SNAPSHOT_SAVED (manual, expires in 30 minutes)'); return
    if a.cmd in ('plan','reserve'):
        db.execute('BEGIN IMMEDIATE'); provider,reason=decide(db,a.kind)
        if a.cmd=='reserve' and provider in PROVIDERS[:2]:
            db.execute('INSERT INTO tasks(id,provider,kind,status,created) VALUES (?,?,?,?,?)',(a.id,provider,a.kind,'RESERVED',stamp()))
        db.commit(); print(json.dumps({'provider':provider,'reason':reason,'reserved':a.cmd=='reserve' and provider in PROVIDERS[:2]})); return
    if a.cmd=='local':
        prompt=a.prompt_file.read_text(encoding='utf-8-sig');
        if not prompt.strip() or len(prompt.encode('utf-8'))>6000: raise ValueError('Prompt must contain 1..6000 UTF-8 bytes')
        db.execute('BEGIN IMMEDIATE')
        if db.execute("SELECT 1 FROM tasks WHERE provider='ollama' AND status='RESERVED'").fetchone(): raise ValueError('Local task already reserved')
        db.execute('INSERT INTO tasks(id,provider,kind,status,created,prompt_hash) VALUES (?,?,?,?,?,?)',(a.id,'ollama','simple','RESERVED',stamp(),hashlib.sha256(prompt.encode()).hexdigest())); db.commit()
        try: response,counts=local_generate(prompt)
        except Exception as e: finish(db,a.id,'UNKNOWN',note=type(e).__name__); raise
        finish(db,a.id,'REPORTED',counts); print(response); print('USAGE:',counts); return
    if a.cmd=='import':
        row=db.execute("SELECT provider FROM tasks WHERE id=? AND status='RESERVED'",(a.id,)).fetchone()
        if not row or row['provider'] not in PROVIDERS[:2]: raise ValueError('No reserved cloud task')
        counts=(parse_codex if row['provider']=='codex' else parse_gemini)(a.trace)
        finish(db,a.id,'FAILED_REPORTED' if a.failed else 'REPORTED',counts); print('USAGE_RECORDED:',counts); return
    if a.cmd=='close': finish(db,a.id,'UNKNOWN',note=a.note); print('CLOSED_WITH_UNKNOWN_USAGE'); return

if __name__=='__main__':
    try: main()
    except (ValueError, KeyError, OSError, sqlite3.Error) as e: print('ERROR:',e,file=sys.stderr); sys.exit(1)
