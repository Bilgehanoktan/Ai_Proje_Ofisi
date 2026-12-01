"""AI-TM cmux adapter: inspection, fixed local smoke and read-only quota planning."""
import argparse
import json
import platform
import subprocess
import sys
import pathlib
import re
import time
import shlex

SESSION = 'ai-tm-pilot'
# Fixed commands; no caller-controlled shell text. Same distribution as accepted v0.1.2.
SCRIPT = r'''export PATH="$HOME/.cmux/bin:$HOME/.local/bin:$PATH"
exec "$HOME/.cmux/bin/cmux" --session ai-tm-pilot --json COMMAND_HERE
'''
COMMANDS = {'server': 'server status', 'workspaces': 'workspace list', 'agents': 'agent list', 'terminals': 'terminal list'}

class RuntimeErrorReport(Exception):
    pass

def read_section(section, runner=subprocess.run, system=None):
    if section not in COMMANDS:
        raise RuntimeErrorReport('Unknown read-only section')
    script = SCRIPT.replace('COMMAND_HERE', COMMANDS[section]).encode('utf-8')
    system = system or platform.system()
    if system == 'Windows':
        argv = ['wsl.exe', '-d', 'Ubuntu', '--exec', '/bin/bash', '-s']
    elif system == 'Linux':
        argv = ['/bin/bash', '-s']
    else:
        raise RuntimeErrorReport('Unsupported host')
    try:
        proc = runner(argv, input=script, capture_output=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeErrorReport(type(exc).__name__) from exc
    if proc.returncode != 0:
        # Do not print arbitrary stderr (could contain private terminal information).
        raise RuntimeErrorReport(f'cmux exit {proc.returncode}')
    try:
        result = json.loads(proc.stdout.decode('utf-8-sig'))
    except (UnicodeError, ValueError) as exc:
        raise RuntimeErrorReport('Invalid JSON response') from exc
    if not isinstance(result, (dict, list)):
        raise RuntimeErrorReport('Expected JSON object or array')
    if isinstance(result, dict) and (result.get('error') or result.get('ok') is False):
        raise RuntimeErrorReport('cmux returned an error record')
    if section == 'server' and (not isinstance(result, dict) or result.get('status') != 'running' or result.get('session') != SESSION):
        raise RuntimeErrorReport('Expected running named server; JSON schema unverified or server stopped')
    return result

def inspect(reader=read_section):
    report = {'version': '0.2.0-beta', 'session': SESSION, 'mode': 'READ_ONLY', 'sections': {}}
    for section in COMMANDS:
        try:
            report['sections'][section] = {'ok': True, 'data': reader(section)}
        except RuntimeErrorReport as exc:
            report['sections'][section] = {'ok': False, 'error': str(exc)}
            if section == 'server':
                break
    report['ok'] = len(report['sections']) == len(COMMANDS) and all(s['ok'] for s in report['sections'].values())
    return report

# No arbitrary command or prompt input. Use UTF-8 LF bytes to preserve argv.
MARKER = 'AI_TM_BETA_RUNTIME_OK'
PROFILES = ('codex-01', 'codex-02', 'agy-gemini', 'agy-claude')
KINDS = ('normal', 'critical', 'research', 'simple', 'docs')

def valid_id(value, prefix):
    return isinstance(value, str) and re.fullmatch(prefix + r'_[a-zA-Z0-9]+', value) is not None

def fixed_call(parts, runner=subprocess.run, system=None):
    script = SCRIPT.replace('COMMAND_HERE', shlex.join(parts)).encode('utf-8')
    system = system or platform.system()
    if system == 'Windows': argv = ['wsl.exe', '-d', 'Ubuntu', '--exec', '/bin/bash', '-s']
    elif system == 'Linux': argv = ['/bin/bash', '-s']
    else: raise RuntimeErrorReport('Unsupported host')
    try:
        p = runner(argv, input=script, capture_output=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeErrorReport(type(exc).__name__ + '; inspect before retrying') from exc
    if p.returncode != 0: raise RuntimeErrorReport(f'cmux exit {p.returncode}; inspect before retrying')
    try: r = json.loads(p.stdout.decode('utf-8-sig'))
    except (UnicodeError, ValueError) as exc: raise RuntimeErrorReport('Invalid JSON; inspect before retrying') from exc
    if not isinstance(r, (dict, list)) or (isinstance(r, dict) and (r.get('error') or r.get('code') or r.get('ok') is False)):
        raise RuntimeErrorReport('Invalid cmux result; inspect before retrying')
    return r

def smoke(workspace, call=fixed_call, sleep=time.sleep, attempts=15):
    if not valid_id(workspace, 'ws'): raise RuntimeErrorReport('Invalid workspace ID')
    server = call(['server','status'])
    if not isinstance(server, dict) or server.get('session') != SESSION or server.get('status') != 'running' or not server.get('generation'):
        raise RuntimeErrorReport('Named server not verified')
    rows = call(['workspace','list'])
    if not isinstance(rows,list) or sum(isinstance(x,dict) and x.get('id') == workspace and x.get('name') == 'ai-tm-smoke' for x in rows) != 1:
        raise RuntimeErrorReport('Dedicated ai-tm-smoke workspace not verified')
    result = call(['workspace', workspace, 'run', '--on-exit','keep','--','/bin/echo',MARKER])
    v = result.get('value') if isinstance(result,dict) else None
    if not isinstance(v,dict) or result.get('generation') != server['generation'] or v.get('workspace_id') != workspace or not valid_id(v.get('terminal_id'),'term'):
        raise RuntimeErrorReport('Unexpected run response; inspect before retrying')
    tid = v['terminal_id']
    # Emit ID immediately; never retry the mutation automatically.
    print('CREATED_TERMINAL: '+tid, file=sys.stderr)
    for _ in range(attempts):
        rows = call(['terminal','list'])
        if not isinstance(rows,list): raise RuntimeErrorReport('Invalid terminal list')
        matches = [x for x in rows if isinstance(x,dict) and x.get('id') == tid]
        if len(matches) != 1: raise RuntimeErrorReport('Created terminal not uniquely found')
        t = matches[0]
        if t.get('lifecycle') == 'exited':
            outcome = t.get('exit',{}).get('outcome',{})
            if outcome.get('kind') != 'exit' or type(outcome.get('code')) is not int or outcome['code'] != 0:
                raise RuntimeErrorReport('Local process did not exit successfully')
            break
        sleep(.5)
    else: raise RuntimeErrorReport('Local wait expired; inspect terminal before retrying')
    output = call(['terminal',tid,'output','read'])
    if not isinstance(output,dict) or output.get('complete') is not True or not isinstance(output.get('text'),str) or output['text'].rstrip('\r\n') != MARKER:
        raise RuntimeErrorReport('Output marker missing or incomplete')
    end = call(['server','status'])
    if not isinstance(end,dict) or end.get('generation') != server['generation'] or end.get('status') != 'running' or end.get('session') != SESSION:
        raise RuntimeErrorReport('Server generation changed')
    return {'ok':True,'mode':'LOCAL_ONLY','terminal_id':tid,'exit_code':0,'text':MARKER}

def quota_plan(profile, kind, manager_dir=None, runner=subprocess.run):
    if profile not in PROFILES or kind not in KINDS: raise RuntimeErrorReport('Unknown profile or kind')
    root = pathlib.Path(manager_dir) if manager_dir else pathlib.Path(__file__).resolve().parent.parent / 'AI-TM-v0.1.1'
    if not (root/'manager.py').is_file() or not (root/'usage-v011.sqlite3').is_file(): raise RuntimeErrorReport('Existing manager and database required')
    def run(args):
        try: p = runner([sys.executable, str(root/'manager.py'),*args],cwd=str(root),capture_output=True,timeout=30)
        except (OSError,subprocess.TimeoutExpired) as exc: raise RuntimeErrorReport(type(exc).__name__) from exc
        if p.returncode != 0: raise RuntimeErrorReport('Manager command failed')
        return p.stdout.decode('utf-8-sig').strip()
    if run(['--version']) != 'AI-TM 0.1.2': raise RuntimeErrorReport('Expected manager v0.1.2')
    try: r=json.loads(run(['plan',kind,'--profile',profile]))
    except (ValueError,UnicodeError) as exc: raise RuntimeErrorReport('Invalid manager plan') from exc
    if not isinstance(r,dict) or r.get('reserved') is not False or r.get('profile') not in (None,profile) or not isinstance(r.get('reason'),str): raise RuntimeErrorReport('Invalid manager decision')
    eligible = r.get('profile') == profile and r['reason']=='MANUAL_CLOUD_APPROVAL_REQUIRED'
    return {'profile':profile,'kind':kind,'decision':r,'manual_approval_eligible':eligible,'cloud_execution_enabled':False}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version', action='version', version='AI-TM Runtime 0.2.0-beta')
    sub=parser.add_subparsers(dest='command',required=True)
    sub.add_parser('inspect')
    a=sub.add_parser('smoke'); a.add_argument('--workspace',required=True)
    a=sub.add_parser('gate'); a.add_argument('--profile',choices=PROFILES,required=True); a.add_argument('--kind',choices=KINDS,default='normal')
    args=parser.parse_args()
    try:
        if args.command=='inspect': report=inspect()
        elif args.command=='smoke': report=smoke(args.workspace)
        else: report=quota_plan(args.profile,args.kind)
    except RuntimeErrorReport as exc:
        print(json.dumps({'ok':False,'error':str(exc)})); return 2
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return 0 if report.get('ok',True) else 2

if __name__ == '__main__':
    sys.exit(main())
