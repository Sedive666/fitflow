"""Измерение SQL без сохранения текста запросов и их параметров."""
import json
import re
import threading
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

class QueryMonitor:
    def __init__(self, path=None):
        self.path=Path(path) if path else None
        self.lock=threading.Lock()
        self.total=0; self.elapsed_ms=0.0; self.history=deque(maxlen=100)
        self.threshold=500
        if self.path:
            try:
                value=json.loads(self.path.read_text(encoding='utf-8')).get('slow_ms')
                if type(value) is int and 1<=value<=60000: self.threshold=value
            except (OSError,ValueError,TypeError): pass
            try:
                for line in self.path.with_suffix('.jsonl').read_text(encoding='utf-8').splitlines()[-100:]:
                    event=json.loads(line)
                    if set(event)=={'time','kind','ms','threshold'}: self.history.append(event)
            except (OSError,ValueError,TypeError): pass

    def set_threshold(self, value):
        if type(value) is not int or not 1<=value<=60000: raise ValueError('Порог должен быть от 1 до 60000 мс.')
        with self.lock:
            if self.path:
                self.path.parent.mkdir(parents=True,exist_ok=True)
                temporary=self.path.with_suffix('.tmp')
                temporary.write_text(json.dumps({'slow_ms':value}),encoding='utf-8')
                temporary.replace(self.path)
            self.threshold=value

    def record(self, statement, elapsed):
        match=re.match(r'\s*(SELECT|INSERT|UPDATE|DELETE|WITH|CALL|SET)',str(statement),re.I)
        kind=match.group(1).upper() if match else 'SQL'
        ms=round(elapsed*1000,2)
        with self.lock:
            self.total+=1; self.elapsed_ms+=ms
            if ms < self.threshold: return
            event={'time':datetime.now(timezone.utc).isoformat(timespec='seconds'),
                   'kind':kind,'ms':ms,'threshold':self.threshold}
            self.history.append(event)
            if self.path:
                try:
                    self.path.parent.mkdir(parents=True,exist_ok=True)
                    with self.path.with_suffix('.jsonl').open('a',encoding='utf-8') as out:
                        out.write(json.dumps(event,ensure_ascii=False)+'\n')
                except OSError: pass

    def snapshot(self):
        with self.lock:
            return {'total':self.total,'elapsed_ms':round(self.elapsed_ms,2),
                    'threshold':self.threshold,'history':list(reversed(self.history))}

class PersonalDataCursor:
    def __init__(self,cursor,cipher): self.cursor=cursor; self.cipher=cipher
    def decode(self,row):
        if not isinstance(row,dict) or not self.cipher: return row
        for field in ('full_name','email','phone','trainer'):
            value=row.get(field)
            if value is not None:
                row[field]=self.cipher.decrypt(value)
        return row
    def fetchone(self): return self.decode(self.cursor.fetchone())
    def fetchall(self): return [self.decode(row) for row in self.cursor.fetchall()]
    def fetchmany(self,*args): return [self.decode(row) for row in self.cursor.fetchmany(*args)]
    def __iter__(self): return (self.decode(row) for row in self.cursor)
    def __getattr__(self,name): return getattr(self.cursor,name)

class MonitoredCursor:
    def __init__(self,cursor,monitor): self.cursor=cursor; self.monitor=monitor
    def __enter__(self): self.cursor.__enter__(); return self
    def __exit__(self,*args): return self.cursor.__exit__(*args)
    def execute(self,statement,*args,**kwargs):
        started=time.perf_counter()
        try: return self.cursor.execute(statement,*args,**kwargs)
        finally: self.monitor.record(statement,time.perf_counter()-started)
    def executemany(self,statement,*args,**kwargs):
        started=time.perf_counter()
        try: return self.cursor.executemany(statement,*args,**kwargs)
        finally: self.monitor.record('BATCH',time.perf_counter()-started)
    def __getattr__(self,name): return getattr(self.cursor,name)

class MonitoredConnection:
    def __init__(self,conn,monitor,cipher=None): self.conn=conn; self.monitor=monitor; self.cipher=cipher
    def execute(self, statement, *args, **kwargs):
        started=time.perf_counter()
        try: return PersonalDataCursor(self.conn.execute(statement,*args,**kwargs),self.cipher)
        finally: self.monitor.record(statement,time.perf_counter()-started)
    def cursor(self,*args,**kwargs): return MonitoredCursor(self.conn.cursor(*args,**kwargs),self.monitor)
    def __getattr__(self, name): return getattr(self.conn,name)
