"""Shared synchronous provider gateway; rate limit is per process."""
import os,time,threading,random
from collections import deque
from contextvars import ContextVar
from functools import lru_cache
telemetry=ContextVar('telemetry',default=None)
_lock=threading.Lock(); _calls=deque()
@lru_cache(maxsize=1)
def client():
    import cohere
    return cohere.ClientV2(api_key=os.environ['COHERE_API_KEY'],timeout=float(os.getenv('COHERE_TIMEOUT','8')))
def transient_error(exc):
    import httpx
    return isinstance(exc, (httpx.TimeoutException, httpx.NetworkError)) or getattr(exc, 'status_code', None) in (429,500,502,503,504)

def call(operation,**kwargs):
    limit=int(os.getenv('COHERE_CALLS_PER_MINUTE','18'))
    if limit<1: raise ValueError('Invalid rate limit')
    for attempt in range(1,3):
        start=time.monotonic()
        with _lock:
            while True:
                now=time.monotonic()
                while _calls and now-_calls[0]>=60: _calls.popleft()
                if len(_calls)<limit: _calls.append(now); break
                time.sleep(max(.01,60-(now-_calls[0])))
        sent=time.monotonic(); status='ok'; retry=False
        try:
            return getattr(client(),operation)(**kwargs)
        except Exception as exc:
            status=getattr(exc,'status_code',None) or type(exc).__name__
            retry=transient_error(exc)
            if not retry or attempt==2: raise
        finally:
            events=telemetry.get()
            if events is not None: events.append(dict(operation=operation,attempt=attempt,status=status,wait_ms=(sent-start)*1000,request_ms=(time.monotonic()-sent)*1000))
        time.sleep(1+random.random())
