"""AI-TM 0.2.1-rc2: persistent observation, no cloud dispatch."""
import argparse
import contextlib
import datetime as dt
import json
import pathlib
import re
import sqlite3
import sys

import runtime

VERSION = '0.2.1-rc2'
ROOT = pathlib.Path(__file__).resolve().parent
# Explicit allowlist of the two observed dedicated pilots. Profile is an operator label.
PROFILE = 'agy-claude'
CWD = '/home/bilgehan/agy-pilot'
EXE = '/home/bilgehan/.local/bin/agy'
CODEX_CWD = '/home/bilgehan/codex-pilot'
CODEX_EXE = '/home/bilgehan/.nvm/versions/node/v26.13.1/lib/node_modules/@openai/codex/node_modules/@openai/codex-linux-x64/vendor/x86_64-unknown-linux-musl/bin/codex'
PILOTS = {PROFILE: (CWD, EXE), 'codex-01': (CODEX_CWD, CODEX_EXE)}
HOOK_STATES = {'working', 'blocked', 'done', 'idle', 'unknown', 'ended'}


def fail(message):
    raise runtime.RuntimeErrorReport(message)


def timestamp():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def connect(path=ROOT / 'registry.sqlite3'):
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.executescript('''
      CREATE TABLE IF NOT EXISTS agents(
        name TEXT PRIMARY KEY, profile TEXT NOT NULL,
        terminal_id TEXT NOT NULL UNIQUE, generation TEXT NOT NULL,
        created TEXT NOT NULL, updated TEXT NOT NULL,
        state TEXT NOT NULL, task_state TEXT NOT NULL,
        source TEXT NOT NULL, stream_revision TEXT,
        reason TEXT NOT NULL);
      CREATE TABLE IF NOT EXISTS observations(
        id INTEGER PRIMARY KEY, name TEXT NOT NULL, observed_at TEXT NOT NULL,
        state TEXT NOT NULL, task_state TEXT NOT NULL, source TEXT NOT NULL,
        reason TEXT NOT NULL);
    ''')
    return db


def server(call):
    s = call(['server', 'status'])
    if (not isinstance(s, dict) or s.get('session') != runtime.SESSION
            or s.get('status') != 'running' or not isinstance(s.get('generation'), str)
            or not s['generation']):
        fail('Named running server with generation required')
    return s['generation']


def rows(call, command):
    result = call(command)
    if not isinstance(result, list) or not all(isinstance(x, dict) for x in result):
        fail('Invalid list schema')
    return result


def by_terminal(records, tid, key):
    matches = [x for x in records if x.get(key) == tid]
    if len(matches) > 1:
        fail('Ambiguous terminal identity')
    return matches[0] if matches else None


def observation(state, reason, task='UNKNOWN', source='TERMINAL', rev=None):
    return dict(state=state, task_state=task, source=source,
                stream_revision=rev, reason=reason)


def probe(tid, generation, call=runtime.fixed_call, profile=PROFILE):
    """Read only. No state claim derived solely from TUI text or process uptime."""
    if not runtime.valid_id(tid, 'term'):
        fail('Invalid terminal ID')
    if profile not in PILOTS:
        fail('Unsupported pilot profile')
    cwd, exe = PILOTS[profile]
    try:
        before = server(call)
        if before != generation:
            return observation('STALE_GENERATION', 'SERVER_GENERATION_CHANGED', source='SERVER')
        terminal = by_terminal(rows(call, ['terminal', 'list']), tid, 'id')
        if terminal is None:
            result = observation('MISSING', 'TERMINAL_NOT_FOUND')
        elif terminal.get('lifecycle') == 'exited' and terminal.get('running') is False:
            result = observation('EXITED', 'PROCESS_EXITED_NOT_TASK_COMPLETION')
        elif terminal.get('lifecycle') != 'running' or terminal.get('running') is not True:
            result = observation('UNKNOWN', 'UNVERIFIED_TERMINAL_STATE')
        else:
            rev = terminal.get('stream_revision')
            rev = rev if isinstance(rev, str) and rev.isdecimal() else None
            process = call(['terminal', tid, 'process', 'show'])
            if (not isinstance(process, dict) or terminal.get('cwd') != cwd
                    or process.get('foreground_cwd') != cwd
                    or process.get('foreground_executable') != exe):
                result = observation('IDENTITY_MISMATCH', 'PILOT_PROCESS_OR_CWD_NOT_VERIFIED', rev=rev)
            else:
                # Registry is supplementary. Absence/failure does not turn running into done.
                try:
                    native = by_terminal(rows(call, ['agent', 'list']), tid, 'terminal_id')
                    state = native.get('state') if native else None
                    if isinstance(state, str) and state in HOOK_STATES:
                        result = observation('RUNNING', 'NATIVE_STATE_OBSERVED_UNCORRELATED',
                                             task='UNKNOWN', source='NATIVE_HOOK', rev=rev)
                        result['reason'] += ':' + state.upper()
                    else:
                        result = observation('RUNNING_UNCLASSIFIED', 'NO_NATIVE_STATE', rev=rev)
                except runtime.RuntimeErrorReport:
                    result = observation('RUNNING_UNCLASSIFIED', 'NATIVE_REGISTRY_UNAVAILABLE', rev=rev)
        if server(call) != generation:
            return observation('STALE_GENERATION', 'SERVER_GENERATION_CHANGED', source='SERVER')
        return result
    except runtime.RuntimeErrorReport:
        return observation('UNKNOWN', 'READ_FAILED_NO_RETRY', source='RUNTIME')


def append_event(db, name, obs, at):
    db.execute('INSERT INTO observations(name,observed_at,state,task_state,source,reason) VALUES(?,?,?,?,?,?)',
               (name, at, obs['state'], obs['task_state'], obs['source'], obs['reason']))


def adopt(db, name, tid, call=runtime.fixed_call, profile=PROFILE):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,63}', name):
        fail('Invalid agent name')
    if not runtime.valid_id(tid, 'term'):
        fail('Invalid terminal ID')
    if profile not in PILOTS:
        fail('Unsupported pilot profile')
    generation = server(call)
    obs = probe(tid, generation, call, profile)
    if obs['state'] not in ('RUNNING', 'RUNNING_UNCLASSIFIED'):
        fail('Adoption refused: ' + obs['reason'])
    at = timestamp()
    with db:
        db.execute('BEGIN IMMEDIATE')
        if db.execute('SELECT 1 FROM agents WHERE name=? OR terminal_id=?', (name, tid)).fetchone():
            fail('Agent name or terminal already registered; no automatic rebinding')
        db.execute('INSERT INTO agents VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                   (name, profile, tid, generation, at, at, obs['state'], obs['task_state'],
                    obs['source'], obs['stream_revision'], obs['reason']))
        append_event(db, name, obs, at)
    return get(db, name)


def get(db, name):
    row = db.execute('SELECT * FROM agents WHERE name=?', (name,)).fetchone()
    if row is None:
        fail('Agent not registered')
    return dict(row)


def refresh(db, name, call=runtime.fixed_call):
    old = get(db, name)
    obs = probe(old['terminal_id'], old['generation'], call, old['profile'])
    at = timestamp()
    with db:
        db.execute('BEGIN IMMEDIATE')
        current = get(db, name)
        if current != old:
            fail('Concurrent observation changed registry; retry read only')
        # Record transitions; stream revisions alone are not task transitions.
        if any(current[k] != obs[k] for k in ('state', 'task_state', 'source', 'reason')):
            append_event(db, name, obs, at)
        db.execute('UPDATE agents SET updated=?,state=?,task_state=?,source=?,stream_revision=?,reason=? WHERE name=?',
                   (at, obs['state'], obs['task_state'], obs['source'], obs['stream_revision'], obs['reason'], name))
    return get(db, name)


def recover_server(call=runtime.fixed_call):
    """Explicit operation; ensure only, never kill, restart or launch an agent."""
    try:
        before = server(call)
    except runtime.RuntimeErrorReport:
        before = None
    if before is not None:
        return {'generation': before, 'action': 'ALREADY_RUNNING'}
    result = call(['server', 'ensure'])
    # Check actual status, not an assumed ensure-response schema.
    after = server(call)
    return {'generation': after, 'action': 'ENSURE_VERIFIED', 'agents_restarted': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version', action='version', version='AI-TM Controller ' + VERSION)
    sub = parser.add_subparsers(dest='command', required=True)
    a = sub.add_parser('adopt'); a.add_argument('--name', required=True); a.add_argument('--terminal', required=True)
    a.add_argument('--profile', choices=tuple(PILOTS), default=PROFILE)
    a.add_argument('--confirm-pilot', action='store_true', required=True,
                   help='Confirm this is the existing dedicated provider pilot; not account verification')
    a = sub.add_parser('observe'); a.add_argument('--name', required=True)
    a = sub.add_parser('history'); a.add_argument('--name', required=True)
    sub.add_parser('list'); sub.add_parser('inspect')
    a = sub.add_parser('recover-server'); a.add_argument('--confirm', action='store_true', required=True)
    a = sub.add_parser('gate'); a.add_argument('--profile', choices=runtime.PROFILES, required=True)
    a.add_argument('--kind', choices=runtime.KINDS, default='normal')
    args = parser.parse_args()
    base = {'version': VERSION, 'cloud_execution_enabled': False, 'token_usage': None}
    try:
        if args.command == 'inspect':
            data = runtime.inspect(); ok = data['ok']
        elif args.command == 'gate':
            data = runtime.quota_plan(args.profile, args.kind); ok = True
        elif args.command == 'recover-server':
            data = recover_server(); ok = True
        else:
            with contextlib.closing(connect()) as db:
                if args.command == 'adopt': data = adopt(db, args.name, args.terminal, profile=args.profile)
                elif args.command == 'observe': data = refresh(db, args.name)
                elif args.command == 'list': data = [dict(x) for x in db.execute('SELECT * FROM agents ORDER BY name')]
                else:
                    get(db, args.name)
                    data = [dict(x) for x in db.execute('SELECT * FROM observations WHERE name=? ORDER BY id', (args.name,))]
            ok = args.command != 'observe' or data['state'] in ('RUNNING', 'RUNNING_UNCLASSIFIED')
        print(json.dumps({**base, 'ok': ok, 'data': data}, indent=2, ensure_ascii=True))
        return 0 if ok else 2
    except (runtime.RuntimeErrorReport, sqlite3.Error, OSError, UnicodeError) as exc:
        # Never print subprocess stderr or screen contents.
        print(json.dumps({**base, 'ok': False, 'error': str(exc) if isinstance(exc, runtime.RuntimeErrorReport) else type(exc).__name__}))
        return 2

if __name__ == '__main__':
    sys.exit(main())
