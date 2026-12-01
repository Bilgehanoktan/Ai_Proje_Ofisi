"""R10A: personal, local Codex account quota probe; no turns, writes or credit operations."""
import argparse
import datetime as dt
import getpass
import json
import math
import queue
import subprocess
import sys
import threading
import time
import unittest

VERSION = '0.3.0-r10a-probe1'
BIN = '/home/bilgehan/.nvm/versions/node/v26.13.1/bin'
CMD = ['wsl.exe','-d','Ubuntu','--cd','/home/bilgehan/codex-pilot','--exec',
       '/usr/bin/timeout','--kill-after=3s','55s','/usr/bin/env',
       '-u','OPENAI_API_KEY','-u','CODEX_API_KEY','-u','CODEX_ACCESS_TOKEN',
       'PATH='+BIN+':/usr/local/bin:/usr/bin:/bin',BIN+'/codex','app-server','--listen','stdio://']
UTC = dt.timezone.utc
TR = dt.timezone(dt.timedelta(hours=3))

class Blocked(Exception):
    pass

def require(ok, reason):
    if not ok: raise Blocked(reason)

def identity(account_result, expected_email):
    account = account_result.get('account') if isinstance(account_result,dict) else None
    require(isinstance(account,dict), 'ACCOUNT_UNAVAILABLE')
    require(account.get('type') == 'chatgpt' and account.get('planType') == 'plus', 'EXPECTED_CHATGPT_PLUS_REQUIRED')
    email = account.get('email')
    require(isinstance(email,str) and email.strip().casefold() == expected_email.strip().casefold(), 'ACCOUNT_MISMATCH')


def normalize(result, now):
    require(isinstance(result,dict),'RATE_LIMIT_RESULT_INVALID')
    buckets = result.get('rateLimitsByLimitId')
    if buckets is not None:
        require(isinstance(buckets,dict) and isinstance(buckets.get('codex'),dict),'CODEX_BUCKET_UNAVAILABLE')
        bucket = buckets['codex']
    else:
        bucket = result.get('rateLimits')
    require(isinstance(bucket,dict) and bucket.get('limitId') == 'codex','CODEX_BUCKET_UNVERIFIED')
    windows = {}
    for key in ('primary','secondary'):
        w = bucket.get(key)
        require(isinstance(w,dict),'QUOTA_WINDOW_MISSING')
        duration, used, reset = w.get('windowDurationMins'), w.get('usedPercent'), w.get('resetsAt')
        require(type(duration) is int and duration in (300,10080) and duration not in windows,'UNEXPECTED_WINDOW_DURATION')
        require(type(used) in (int,float) and math.isfinite(used) and 0 <= used <= 100,'INVALID_USED_PERCENT')
        require(type(reset) is int,'INVALID_RESET')
        try: when = dt.datetime.fromtimestamp(reset,UTC)
        except (ValueError,OverflowError,OSError): raise Blocked('INVALID_RESET')
        require(now < when <= now + dt.timedelta(minutes=duration,seconds=120),'RESET_OUTSIDE_WINDOW')
        windows[duration] = (round(100-used, 6), when.astimezone(TR).isoformat())
    require(set(windows)=={300,10080},'EXPECTED_TWO_WINDOWS')
    credits = bucket.get('credits')
    credits = credits if isinstance(credits,dict) else {}
    return {'profile':'codex-01','source':'CODEX_APP_SERVER','checked':now.isoformat(),
            'short':windows[300][0], 'weekly':windows[10080][0],
            'short_reset':windows[300][1], 'weekly_reset':windows[10080][1],
            'remaining':min(windows[300][0],windows[10080][0]),
            'rate_limit_reached_reported':bucket.get('rateLimitReachedType') is not None,
            'credits_reported': bool(credits),
            'has_credits':credits.get('hasCredits') if type(credits.get('hasCredits')) is bool else None,
            'unlimited_credits':credits.get('unlimited') if type(credits.get('unlimited')) is bool else None,
            'paid_fallback_verified':False,'cloud_execution_enabled':False,'manager_written':False}

class Rpc:
    def __init__(self, cmd):
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.q=queue.Queue(maxsize=64)
        self.deadline=time.monotonic()+45
        threading.Thread(target=self.read,daemon=True).start()
    def read(self):
        try:
            for _ in range(256):
                line=self.proc.stdout.readline(1024*1024+1)
                if not line or len(line)>1024*1024: break
                self.q.put(line,timeout=1)
        except Exception: pass
        try: self.q.put(None,timeout=1)
        except queue.Full: pass
    def send(self,msg):
        require(msg.get('method') in {'initialize','initialized','account/read','account/rateLimits/read'},'METHOD_BLOCKED')
        self.proc.stdin.write(json.dumps(msg).encode()+b'\n'); self.proc.stdin.flush()
    def call(self, method, ident, params=None):
        msg={'method':method,'id':ident}
        if params is not None: msg['params']=params
        self.send(msg)
        while True:
            remaining=self.deadline-time.monotonic()
            require(remaining>0,'RPC_TIMEOUT')
            try: line=self.q.get(timeout=remaining)
            except queue.Empty: raise Blocked('RPC_TIMEOUT')
            require(line is not None,'RPC_STREAM_ENDED')
            try: obj=json.loads(line)
            except (UnicodeError,ValueError): raise Blocked('RPC_INVALID_JSON')
            require(isinstance(obj,dict),'RPC_INVALID_MESSAGE')
            if 'method' in obj and 'id' in obj: raise Blocked('UNEXPECTED_SERVER_REQUEST')
            if obj.get('id')!=ident: continue
            require('error' not in obj and isinstance(obj.get('result'),dict),'RPC_METHOD_FAILED_'+method.replace('/','_'))
            return obj['result']
    def close(self):
        try: self.proc.stdin.close()
        except OSError: pass
        try: self.proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.proc.terminate()
            try: self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired: self.proc.kill(); self.proc.wait(timeout=2)
        self.proc.stdout.close()

def probe(cmd, expected):
    rpc=Rpc(cmd)
    try:
        rpc.call('initialize',0,{'clientInfo':{'name':'ai_tm_quota_probe','title':'AI-TM Quota Probe','version':VERSION}})
        rpc.send({'method':'initialized','params':{}})
        identity(rpc.call('account/read',1,{'refreshToken':False}),expected)
        response=rpc.call('account/rateLimits/read',2)
        identity(rpc.call('account/read',3,{'refreshToken':False}),expected)
        return normalize(response,dt.datetime.now(UTC))
    finally: rpc.close()

class Tests(unittest.TestCase):
    def setUp(self):
        self.now=dt.datetime(2026,12,1,0,0,tzinfo=UTC)
        stamp=int(self.now.timestamp())
        self.bucket={'limitId':'codex','primary':{'usedPercent':0,'windowDurationMins':300,'resetsAt':stamp+3600},'secondary':{'usedPercent':10,'windowDurationMins':10080,'resetsAt':stamp+86400}}
        self.result={'rateLimits':self.bucket}
    def test_normal(self):
        r=normalize(self.result,self.now); self.assertEqual((r['short'],r['weekly'],r['remaining']),(100,90,90)); self.assertFalse(r['manager_written'])
    def test_buckets(self):
        self.result['rateLimitsByLimitId']={'codex':self.bucket}; self.assertEqual(normalize(self.result,self.now)['remaining'],90)
    def test_other_bucket(self):
        self.result['rateLimitsByLimitId']={'other':self.bucket}; self.assertRaises(Blocked,normalize,self.result,self.now)
    def test_wrong_limit(self):
        self.bucket['limitId']='other'; self.assertRaises(Blocked,normalize,self.result,self.now)
    def test_missing_window(self):
        self.bucket['secondary']=None; self.assertRaises(Blocked,normalize,self.result,self.now)
    def test_wrong_duration(self):
        self.bucket['primary']['windowDurationMins']=60; self.assertRaises(Blocked,normalize,self.result,self.now)
    def test_bad_used(self):
        for val in (True,101,-1,float('nan'),'10'):
            self.bucket['primary']['usedPercent']=val; self.assertRaises(Blocked,normalize,self.result,self.now)
    def test_expired(self):
        self.bucket['primary']['resetsAt']=int(self.now.timestamp()); self.assertRaises(Blocked,normalize,self.result,self.now)
    def test_account(self):
        identity({'account':{'type':'chatgpt','planType':'plus','email':'test@example.com'}},'test@example.com')
    def test_account_mismatch(self):
        self.assertRaises(Blocked,identity,{'account':{'type':'chatgpt','planType':'plus','email':'other@example.com'}},'test@example.com')
    def test_api_key(self):
        self.assertRaises(Blocked,identity,{'account':{'type':'apiKey'}},'test@example.com')
    def test_credits_unknown(self):
        r=normalize(self.result,self.now); self.assertIsNone(r['has_credits']); self.assertFalse(r['paid_fallback_verified'])
    def test_mock_rpc(self):
        fake='''import sys,json,time\nfor line in sys.stdin:\n m=json.loads(line); method=m['method']; i=m.get('id')\n if method=='initialized': continue\n if method=='initialize': r={}\n elif method=='account/read': r={'account':{'type':'chatgpt','planType':'plus','email':'test@example.com'}}\n elif method=='account/rateLimits/read':\n  n=int(time.time()); r={'rateLimits':{'limitId':'codex','primary':{'usedPercent':1,'windowDurationMins':300,'resetsAt':n+300},'secondary':{'usedPercent':20,'windowDurationMins':10080,'resetsAt':n+3000}}}\n else: sys.exit(9)\n print(json.dumps({'id':i,'result':r}),flush=True)'''
        r=probe([sys.executable,'-u','-c',fake],'test@example.com'); self.assertEqual(r['remaining'],80)
    def test_method_allowlist(self):
        rpc=object.__new__(Rpc); self.assertRaises(Blocked,rpc.send,{'method':'turn/start'})

def main():
    p=argparse.ArgumentParser(description=__doc__); g=p.add_mutually_exclusive_group(required=True)
    g.add_argument('--self-test',action='store_true'); g.add_argument('--probe',action='store_true'); g.add_argument('--version',action='store_true'); args=p.parse_args()
    if args.version: print(VERSION); return 0
    if args.self_test: return 0 if unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful() else 1
    try:
        expected=getpass.getpass('Codex-01 ChatGPT account email (local verification only): ').strip()
        require('@' in expected,'ACCOUNT_CONFIRMATION_REQUIRED')
        result=probe(CMD,expected)
        print(json.dumps({'version':VERSION,'ok':True,'data':result},indent=2)); print('R10A_CODEX_READ_PASS'); return 0
    except Blocked as exc: print(json.dumps({'version':VERSION,'ok':False,'reason':str(exc),'manager_written':False})); return 1
    except (OSError,ValueError,EOFError,KeyboardInterrupt): print(json.dumps({'version':VERSION,'ok':False,'reason':'PROBE_IO_OR_CANCELLED','manager_written':False})); return 1

if __name__=='__main__': sys.exit(main())
