"""R08A: local-only task ledger and cloud preflight. Never submits model prompts."""
import argparse
import contextlib
import json
import pathlib
import re
import sqlite3
import sys
import controller
import runtime

VERSION = '0.2.1-r08a'
ROOT = pathlib.Path(__file__).resolve().parent
REGISTRY = ROOT.parent / 'AI-TM-v0.2.1-rc2' / 'registry.sqlite3'
LEDGER = ROOT / 'tasks.sqlite3'


def open_ledger(path=LEDGER):
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute('''CREATE TABLE IF NOT EXISTS tasks(
        task_id TEXT PRIMARY KEY, workspace TEXT NOT NULL,
        state TEXT NOT NULL, created TEXT NOT NULL, updated TEXT NOT NULL,
        evidence TEXT NOT NULL)''')
    db.commit()
    return db


def get_task(db, task_id):
    row = db.execute('SELECT * FROM tasks WHERE task_id=?', (task_id,)).fetchone()
    return dict(row) if row else None


def plan(name, kind='normal', registry=REGISTRY, call=runtime.fixed_call, gate=runtime.quota_plan):
    registry = pathlib.Path(registry)
    if not registry.is_file():
        raise runtime.RuntimeErrorReport('RC2 registry missing')
    with contextlib.closing(sqlite3.connect(registry.resolve().as_uri()+'?mode=ro', uri=True)) as db:
        db.row_factory = sqlite3.Row
        a = controller.get(db, name)
    obs = controller.probe(a['terminal_id'], a['generation'], call, a['profile'])
    policy = gate(a['profile'], kind)
    eligible = (obs['state'] in ('RUNNING','RUNNING_UNCLASSIFIED')
                and policy.get('manual_approval_eligible') is True)
    return {'agent':name,'profile':a['profile'],'observation':obs,'quota':policy,
            'eligible_for_manual_review':eligible,'dispatch_allowed':False,
            'reason':'CLOUD_DISPATCH_NOT_IMPLEMENTED'}


def run_local(db, task_id, workspace, approved=False, smoke=runtime.smoke):
    if not approved:
        raise runtime.RuntimeErrorReport('Explicit local task approval required')
    if not isinstance(task_id,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,63}',task_id):
        raise runtime.RuntimeErrorReport('Invalid task ID')
    if not runtime.valid_id(workspace,'ws'):
        raise runtime.RuntimeErrorReport('Invalid workspace ID')
    at = controller.timestamp()
    with db:
        db.execute('BEGIN IMMEDIATE')
        old = get_task(db,task_id)
        if old is not None:
            raise runtime.RuntimeErrorReport('Task ID already recorded; inspect, never retry automatically')
        db.execute('INSERT INTO tasks VALUES(?,?,?,?,?,?)',
                   (task_id,workspace,'IN_FLIGHT',at,at,'{}'))
    # Durable intent precedes the only external mutation. A crash leaves IN_FLIGHT.
    try:
        result = smoke(workspace)
        if not (isinstance(result,dict) and result.get('ok') is True
                and result.get('mode')=='LOCAL_ONLY'
                and type(result.get('exit_code')) is int and result['exit_code']==0
                and result.get('text')==runtime.MARKER
                and runtime.valid_id(result.get('terminal_id'),'term')):
            raise runtime.RuntimeErrorReport('Incomplete local evidence')
        evidence = {k:result[k] for k in ('terminal_id','exit_code','text','mode')}
        state = 'SUCCEEDED_LOCAL'
    except Exception as exc:
        # Failure may be after external dispatch. Never claim nothing happened.
        state = 'UNCERTAIN'
        evidence = {'error_type':type(exc).__name__,'retry_allowed':False}
    with db:
        db.execute('UPDATE tasks SET state=?,updated=?,evidence=? WHERE task_id=?',
                   (state,controller.timestamp(),json.dumps(evidence),task_id))
    return get_task(db,task_id)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--version',action='version',version=VERSION)
    s=p.add_subparsers(dest='command',required=True)
    a=s.add_parser('plan'); a.add_argument('--agent',required=True); a.add_argument('--kind',choices=runtime.KINDS,default='normal')
    a=s.add_parser('run-local'); a.add_argument('--task-id',required=True); a.add_argument('--workspace',required=True); a.add_argument('--approve-local',action='store_true',required=True)
    s.add_parser('list')
    args=p.parse_args()
    base={'version':VERSION,'cloud_execution_enabled':False,'token_usage':None}
    try:
        if args.command=='plan': data=plan(args.agent,args.kind); ok=True
        else:
            with contextlib.closing(open_ledger()) as db:
                if args.command=='list': data=[dict(r) for r in db.execute('SELECT * FROM tasks ORDER BY created')]; ok=True
                else:
                    data=run_local(db,args.task_id,args.workspace,args.approve_local)
                    ok=data['state']=='SUCCEEDED_LOCAL'
        print(json.dumps({**base,'ok':ok,'data':data},indent=2)); return 0 if ok else 2
    except (runtime.RuntimeErrorReport,sqlite3.Error,OSError,UnicodeError) as exc:
        print(json.dumps({**base,'ok':False,'error':str(exc) if isinstance(exc,runtime.RuntimeErrorReport) else type(exc).__name__})); return 2

if __name__=='__main__': sys.exit(main())
