"""AI-TM 0.1.2: manual quota gate, no cloud dispatch or automatic account switching."""
import argparse, datetime as dt, json, math, pathlib, platform, shutil, sqlite3, subprocess, sys
from legacy_manager import parse_codex, local_generate, stamp, now
ROOT = pathlib.Path(__file__).resolve().parent
PROFILES = {'codex-01': ('openai','01','codex'), 'codex-02': ('openai','02','codex'), 'agy-gemini': ('google','01','gemini'), 'agy-claude': ('google','01','claude-gpt')}
KINDS = ('normal','critical','research','simple','docs')
DEFAULT = {'normal':'codex-01','critical':'codex-01','research':'agy-gemini','simple':'ollama','docs':'ollama'}

def connect(path=None):
    db = sqlite3.connect(path or ROOT/'usage-v011.sqlite3', timeout=10)
    db.row_factory = sqlite3.Row
    db.executescript('''CREATE TABLE IF NOT EXISTS quota(profile TEXT PRIMARY KEY, short REAL NOT NULL, weekly REAL NOT NULL, checked TEXT NOT NULL, short_reset TEXT, weekly_reset TEXT);
    CREATE TABLE IF NOT EXISTS tasks(id TEXT PRIMARY KEY, profile TEXT NOT NULL, kind TEXT NOT NULL, status TEXT NOT NULL, created TEXT NOT NULL, finished TEXT, input_tokens INTEGER, output_tokens INTEGER, cached_tokens INTEGER, total_tokens INTEGER, note TEXT);
    CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, time TEXT NOT NULL, event TEXT NOT NULL, profile TEXT NOT NULL, detail TEXT NOT NULL);''')
    return db

def percentage(value):
    try: n=float(value.replace(',','.')) if isinstance(value,str) else float(value)
    except (ValueError,TypeError): raise ValueError('Invalid percentage')
    if not math.isfinite(n) or not 0<=n<=100: raise ValueError('Percentage must be 0..100')
    return n

def reset_time(value):
    if value is None: return None
    t=dt.datetime.fromisoformat(value)
    if t.tzinfo is None: raise ValueError('Reset requires explicit timezone offset')
    return t.isoformat()

def log(db,event,profile,detail):
    db.execute('INSERT INTO events(time,event,profile,detail) VALUES(?,?,?,?)',(stamp(),event,profile,json.dumps(detail,ensure_ascii=False)))

def save_quota(db,profile,short,weekly,short_reset=None,weekly_reset=None):
    if profile not in PROFILES or profile=='codex-02': raise ValueError('Profile unavailable in this pilot')
    s,w=percentage(short),percentage(weekly); sr,wr=reset_time(short_reset),reset_time(weekly_reset)
    with db:
        db.execute('INSERT OR REPLACE INTO quota VALUES(?,?,?,?,?,?)',(profile,s,w,stamp(),sr,wr))
        log(db,'MANUAL_QUOTA',profile,{'short':s,'weekly':w,'short_reset':sr,'weekly_reset':wr})

def quota_remaining(db,profile,at=None):
    if profile=='codex-02': return None,'PROFILE_DISABLED'
    q=db.execute('SELECT * FROM quota WHERE profile=?',(profile,)).fetchone()
    if not q: return None,'NO_QUOTA_SNAPSHOT'
    at=at or now(); age=(at-dt.datetime.fromisoformat(q['checked'])).total_seconds()
    if age<0 or age>1800: return None,'STALE_QUOTA_SNAPSHOT'
    for col in ('short_reset','weekly_reset'):
        if q[col] and at>=dt.datetime.fromisoformat(q[col]): return None,'RESET_PASSED_REFRESH_REQUIRED'
    return min(q['short'],q['weekly']),'OK'

def decide(db,kind,profile=None):
    profile=profile or DEFAULT[kind]
    if profile=='codex-02': return None,'PROFILE_DISABLED'
    if profile=='ollama': return ('ollama','LOCAL_FIRST') if kind in ('simple','docs') else (None,'LOCAL_KIND_NOT_ALLOWED')
    if profile not in PROFILES: return None,'UNKNOWN_PROFILE'
    if db.execute("SELECT 1 FROM tasks WHERE profile!='ollama' AND status='RESERVED'").fetchone(): return None,'CLOUD_TASK_ALREADY_RESERVED'
    q,reason=quota_remaining(db,profile)
    if q is None: return None,reason
    if q<=20: return None,'RESERVE_20_PERCENT'
    if q<=40 and kind!='critical': return None,'CRITICAL_ONLY'
    return profile,'MANUAL_CLOUD_APPROVAL_REQUIRED'

def reserve(db,kind,task,profile=None):
    with db:
        db.execute('BEGIN IMMEDIATE')
        p,r=decide(db,kind,profile)
        if p in PROFILES:
            db.execute('INSERT INTO tasks(id,profile,kind,status,created) VALUES(?,?,?,?,?)',(task,p,kind,'RESERVED',stamp()))
            log(db,'RESERVED',p,{'id':task,'kind':kind})
    return {'profile':p,'reason':r,'reserved':p in PROFILES}

def finish(db,task,status,counts=None,note=None):
    with db:
        db.execute('BEGIN IMMEDIATE')
        row=db.execute("SELECT profile FROM tasks WHERE id=? AND status='RESERVED'",(task,)).fetchone()
        if not row: raise ValueError('No reserved task')
        db.execute('UPDATE tasks SET status=?,finished=?,input_tokens=?,output_tokens=?,cached_tokens=?,total_tokens=?,note=? WHERE id=?',(status,stamp(),*(counts or (None,)*4),note,task))
        # Conservative: closing a cloud task invalidates all cloud snapshots.
        if row['profile']!='ollama': db.execute('DELETE FROM quota')
        log(db,'CLOSED',row['profile'],{'id':task,'status':status})

WSL_TOOLS = ('cmux','codex','agy','node','npm','python3','git','ollama')
WSL_REQUIRED = set(WSL_TOOLS) - {'ollama'}
# Send the script over stdin, never as a Windows command-line string.
WSL_SCRIPT = r'''export PATH="$HOME/.cmux/bin:$HOME/.local/bin:$PATH"
export NVM_DIR="$HOME/.nvm"
if [ -s "$NVM_DIR/nvm.sh" ]; then
    . "$NVM_DIR/nvm.sh"
    nvm use --silent default >/dev/null 2>&1 || true
fi
# If NVM has no default and only one installation exists, use that installation.
if ! command -v node >/dev/null 2>&1 || ! command -v codex >/dev/null 2>&1; then
    candidates=("$NVM_DIR"/versions/node/*/bin)
    if [ "${#candidates[@]}" -eq 1 ] && [ -x "${candidates[0]}/node" ]; then
        export PATH="${candidates[0]}:$PATH"
    fi
fi
for t in cmux codex agy node npm python3 git ollama; do
    p=$(command -v "$t" 2>/dev/null) || p=NOT_FOUND
    printf 'AI_TM_PROBE\t%s\t%s\n' "$t" "$p"
done
'''

def parse_wsl_probe(output):
    found = {}
    for line in output.splitlines():
        if not line.startswith('AI_TM_PROBE\t'): continue
        parts = line.split('\t')
        if len(parts)!=3 or parts[1] not in WSL_TOOLS or parts[1] in found or not parts[2]:
            raise ValueError('Invalid WSL probe record')
        found[parts[1]]=parts[2]
    if set(found)!=set(WSL_TOOLS): raise ValueError('Incomplete WSL probe records')
    return found

def probe_wsl():
    result=subprocess.run(['wsl.exe','-d','Ubuntu','--exec','/bin/bash','-s'],input=WSL_SCRIPT.encode('utf-8'),capture_output=True,timeout=45)
    if result.returncode != 0: raise ValueError('WSL probe exit: '+str(result.returncode))
    return parse_wsl_probe(result.stdout.decode('utf-8',errors='replace'))

def preflight():
    print('Host:',platform.system())
    for name in ('git','node','npm','codex','agy','ollama','cmux'): print('HOST',name,shutil.which(name) or 'NOT FOUND')
    ok=True
    if platform.system()=='Windows':
        try:
            found=probe_wsl()
            for name in WSL_TOOLS: print('WSL',name,found[name])
            missing=sorted(name for name in WSL_REQUIRED if found[name]=='NOT_FOUND')
            if missing:
                print('WSL_REQUIRED_MISSING:',', '.join(missing)); ok=False
            else: print('WSL_PROBE_PASS')
            if found['ollama']=='NOT_FOUND': print('WSL_OPTIONAL_MISSING: ollama')
        except (OSError,subprocess.TimeoutExpired,ValueError) as exc:
            print('WSL_PROBE_FAIL:',str(exc)); ok=False
    print('No model calls or installations; PATH discovery does not prove authentication.')
    return ok

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--version',action='version',version='AI-TM 0.1.2'); sub=p.add_subparsers(dest='cmd',required=True)
    for x in ('preflight','status'): sub.add_parser(x)
    q=sub.add_parser('quota'); q.add_argument('profile',choices=PROFILES); q.add_argument('short'); q.add_argument('--weekly',required=True); q.add_argument('--short-reset'); q.add_argument('--weekly-reset')
    for x in ('plan','reserve'):
        a=sub.add_parser(x); a.add_argument('kind',choices=KINDS); a.add_argument('--profile',choices=(*PROFILES,'ollama'))
        if x=='reserve': a.add_argument('id')
    a=sub.add_parser('close'); a.add_argument('id'); a.add_argument('--note',default='Usage unknown')
    a=sub.add_parser('import-codex'); a.add_argument('id'); a.add_argument('trace',type=pathlib.Path); a.add_argument('--failed',action='store_true')
    a=sub.add_parser('local'); a.add_argument('id'); a.add_argument('prompt_file',type=pathlib.Path)
    args=p.parse_args()
    if args.cmd=='preflight':
        if not preflight(): sys.exit(2)
        return
    db=connect()
    if args.cmd=='quota': save_quota(db,args.profile,args.short,args.weekly,args.short_reset,args.weekly_reset); print('MANUAL_SNAPSHOT_SAVED; expires in 30 minutes or at reset'); return
    if args.cmd=='status':
        for profile in PROFILES:
            row=db.execute('SELECT * FROM quota WHERE profile=?',(profile,)).fetchone(); q,r=quota_remaining(db,profile); print(json.dumps({'profile':profile,'remaining':q,'status':r,'snapshot':dict(row) if row else None}))
        print('Ledger:',[dict(r) for r in db.execute('SELECT profile,status,count(*) tasks,sum(total_tokens) tokens FROM tasks GROUP BY profile,status')]); print('Reserved:',[dict(r) for r in db.execute("SELECT id,profile,kind FROM tasks WHERE status='RESERVED'")]); return
    if args.cmd=='plan':
        a,b=decide(db,args.kind,args.profile); print(json.dumps({'profile':a,'reason':b,'reserved':False})); return
    if args.cmd=='reserve': print(json.dumps(reserve(db,args.kind,args.id,args.profile))); return
    if args.cmd=='close': finish(db,args.id,'UNKNOWN',note=args.note); print('CLOSED_UNKNOWN'); return
    if args.cmd=='import-codex':
        row=db.execute("SELECT profile FROM tasks WHERE id=? AND status='RESERVED'",(args.id,)).fetchone()
        if not row or row['profile']!='codex-01': raise ValueError('No reserved Codex-01 task')
        counts=parse_codex(args.trace); finish(db,args.id,'FAILED_REPORTED' if args.failed else 'REPORTED',counts); print('USAGE_RECORDED',counts); return
    if args.cmd=='local':
        prompt=args.prompt_file.read_text(encoding='utf-8-sig')
        if not prompt.strip() or len(prompt.encode())>6000: raise ValueError('Prompt must be 1..6000 UTF-8 bytes')
        with db:
            db.execute('BEGIN IMMEDIATE')
            if db.execute("SELECT 1 FROM tasks WHERE profile='ollama' AND status='RESERVED'").fetchone(): raise ValueError('Local task already reserved')
            db.execute('INSERT INTO tasks(id,profile,kind,status,created) VALUES(?,?,?,?,?)',(args.id,'ollama','simple','RESERVED',stamp()))
        try: response,counts=local_generate(prompt)
        except Exception as exc: finish(db,args.id,'UNKNOWN',note=type(exc).__name__); raise
        finish(db,args.id,'REPORTED',counts); print(response); print('USAGE',counts)
if __name__=='__main__':
    try: main()
    except (ValueError,KeyError,OSError,sqlite3.Error) as exc: print('ERROR:',exc,file=sys.stderr); sys.exit(1)
