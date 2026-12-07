"""Discover creation evidence from observed JSON reads and correlated writes.

HTTP and Socket.IO/Sails are transport adapters, not business-function adapters.
Only observed same-origin GETs may be independently repeated; queries are denied
except the Socket.IO/Sails boolean subscription flag, preserved exactly.
Bodies, headers, URLs and submitted values remain in bounded process memory.
"""
from __future__ import annotations
import copy
import json
import re
import time
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit, parse_qs

from core.page_objects import _SECRET
from core.workflow_objects import digest

MAX_BODY = 262144
DENIED = re.compile(r'(?:^|/)(?:users?|accounts?|auth|login|logout|access-tokens|password|reset|import[^/]*|delete|trigger|execute|start|stop)(?:/|$)', re.I)


def origin(url):
    u = urlsplit(url)
    return u.scheme + '://' + u.netloc


def safe_url(base, url):
    full = urljoin(base, url)
    u = urlsplit(full)
    query=parse_qs(u.query,keep_blank_values=True)
    safe_query=not u.query or query in ({'subscribe':['true']},{'subscribe':['false']})
    if (u.scheme not in {'http','https'} or origin(full) != origin(base) or u.username or u.password
            or not safe_query or u.fragment or DENIED.search(u.path)):
        return None
    return full


def flat(data):
    if not isinstance(data, dict) or len(data) > 64:
        return None
    result = {}
    for key, value in data.items():
        if not isinstance(key,str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,47}',key): return None
        if _SECRET.search(key): continue
        if value is None or type(value) in (str,int,float,bool):
            if isinstance(value,str) and len(value)>2048: continue
            result[key]=value
    return result


def identity(record):
    value = record.get('id') if isinstance(record,dict) else None
    return str(value) if type(value) in (str,int) and 0<len(str(value))<=128 else None


def arrays(body, path=(), depth=0):
    if depth > 4: return
    if isinstance(body,list):
        if len(body)<=256 and all(isinstance(r,dict) and identity(r) is not None for r in body):
            rows=[flat(r) for r in body]
            if all(r is not None for r in rows) and len({identity(r) for r in rows})==len(rows):
                yield path,rows
    elif isinstance(body,dict):
        for key,value in body.items():
            if isinstance(key,str) and re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,47}',key) and not _SECRET.search(key) and key.lower() not in {'users','user'}:
                yield from arrays(value,path+(key,),depth+1)


def at_path(body,path):
    for part in path:
        if not isinstance(body,dict) or part not in body: return None
        body=body[part]
    return body


def collection_name(url,path):
    # A structural label from the observed collection, never a configured function.
    label=path[-1] if path and path[-1] not in {'items','data','records'} else urlsplit(url).path.rstrip('/').split('/')[-1]
    label=label.lower()
    return label if re.fullmatch(r'[a-z][a-z0-9_]{0,30}',label) and not _SECRET.search(label) else None


@dataclass
class Read:
    url: str
    headers: dict
    path: tuple
    rows: list
    collection: str


class ObservedNetwork:
    def __init__(self,page):
        previous=getattr(page,"_po_observed_network",None)
        if previous is not None: previous.detach()
        self.page=page
        self._origin=origin(page.url)
        page._po_observed_network=self
        self.sockets=[]
        self.reads={}
        self.writes=[]
        self.sequence=0
        self.pending={}
        self.responses=[]
        self.read_calls=0
        self._socket_sequence=0
        self.diagnostics={}
        page.on('response',self.queue_response)
        page.on('websocket',self.websocket)
        page.on('framenavigated',self.navigation)

    def detach(self):
        for event,callback in (("response",self.queue_response),("websocket",self.websocket),("framenavigated",self.navigation)):
            try:self.page.remove_listener(event,callback)
            except Exception:pass
        for ws,sent,received in self.sockets:
            try:
                ws.remove_listener("framesent",sent);ws.remove_listener("framereceived",received)
            except Exception:pass
        self.pending.clear();self.reads.clear();self.responses.clear();self.writes.clear()

    def queue_response(self,response):
        self.responses.append(response)
        self.responses=self.responses[-64:]

    def navigation(self,frame):
        if frame==self.page.main_frame:
            current=origin(self.page.url)
            if current!=self._origin:
                self.reads.clear();self.pending.clear();self.writes.clear()
                self._origin=current

    def headers(self,headers):
        return {k:v for k,v in (headers or {}).items() if k.lower() in {'authorization','accept'}}

    def observe(self,method,url,data,body,status,headers=None,transport='http'):
        full=safe_url(self.page.url,url)
        if full is None: return
        method=method.upper()
        if method=='GET' and 200<=status<300:
            for path,rows in arrays(body):
                label=collection_name(full,path)
                if not label: continue
                key=digest([full,path])
                self.reads[key]=Read(full,self.headers(headers),path,rows,label)
                while len(self.reads)>16: self.reads.pop(next(iter(self.reads)))
        elif method in {'POST','PUT','PATCH','DELETE'}:
            self.sequence+=1
            payload=flat(data) if isinstance(data,dict) and not any(_SECRET.search(str(k)) for k in data) and all(v is None or type(v) in (str,int,float,bool) for v in data.values()) else None
            item=body.get('item',body) if isinstance(body,dict) else None
            item=flat(item)
            self.writes.append(dict(sequence=self.sequence,method=method,data=payload,item=item,
                ok=200<=status<300,transport=transport,collection=collection_name(full,())))
            self.writes=self.writes[-32:]

    def drain(self):
        queued,self.responses=self.responses,[]
        for response in queued[-64:]:
            try:
                request=response.request
                full=safe_url(self.page.url,request.url)
                if not full or request.resource_type not in {'xhr','fetch'}: continue
                content=response.headers.get('content-type','')
                if 'json' not in content:
                    if request.method!='GET': self.observe(request.method,full,None,None,response.status,request.headers)
                    continue
                raw=response.body()
                if len(raw)>MAX_BODY: continue
                body=json.loads(raw)
                data=None
                if request.method!='GET':
                    raw_data=request.post_data or ''
                    if len(raw_data)>MAX_BODY: continue
                    try: data=json.loads(raw_data)
                    except ValueError:
                        parsed=parse_qs(raw_data)
                        data={k:v[0] for k,v in parsed.items()} if all(len(v)==1 for v in parsed.values()) else None
                self.observe(request.method,full,data,body,response.status,request.headers)
            except Exception: continue

    def websocket(self,ws):
        endpoint=urlsplit(getattr(ws,"url",""))
        scheme={"ws":"http","wss":"https"}.get(endpoint.scheme)
        if scheme is None or scheme+"://"+endpoint.netloc!=origin(self.page.url): return
        self._socket_sequence+=1
        connection=self._socket_sequence
        def sent(payload):
            if not isinstance(payload,str) or len(payload)>MAX_BODY: return
            match=re.match(r'^42(\d+)(\[.*)$',payload)
            if not match: return
            try:
                method,request=json.loads(match[2])
                full=safe_url(self.page.url,request.get('url',''))
                if not full or method.lower() not in {'get','post','put','patch','delete'}: return
                data=request.get('data')
                if isinstance(data,dict) and any(_SECRET.search(str(k)) for k in data): data=None
                self.pending[(connection,match[1])]=(method,full,data,self.headers(request.get('headers')))
                while len(self.pending)>64: self.pending.pop(next(iter(self.pending)))
            except Exception: return
        def received(payload):
            if not isinstance(payload,str) or len(payload)>MAX_BODY: return
            match=re.match(r'^43(\d+)(\[.*)$',payload)
            if not match: return
            request=self.pending.pop((connection,match[1]),None)
            if request is None: return
            try:
                replies=json.loads(match[2])
                if not isinstance(replies,list) or len(replies)!=1 or not isinstance(replies[0],dict): return
                reply=replies[0]
                method,url,data,headers=request
                self.observe(method,url,data,reply.get('body'),int(reply.get('statusCode',0)),headers,'socket.io')
            except Exception: return
        self.sockets.append((ws,sent,received))
        if len(self.sockets)>8:
            old,old_sent,old_received=self.sockets.pop(0)
            old.remove_listener('framesent',old_sent);old.remove_listener('framereceived',old_received)
        ws.on('framesent',sent)
        ws.on('framereceived',received)

    def wait_for_write(self,since,timeout=1.0):
        deadline=time.monotonic()+timeout
        while True:
            self.drain()
            if self.sequence>since or time.monotonic()>=deadline: return
            self.page.wait_for_timeout(25)

    def snapshot(self,refresh=False):
        self.drain()
        reads=copy.deepcopy(list(self.reads.values()))
        if not refresh: return reads
        self.read_calls=0
        self._fresh_cache={}
        result=[]
        try:
            for read in reversed(reads):
                rows=self.fresh(read)
                if rows is not None:
                    read.rows=rows;result.append(read)
            return result
        finally:
            self._fresh_cache=None

    def fresh(self,read):
        # Redirects cannot forward captured authorization outside the observed origin.
        if safe_url(self.page.url,read.url) is None: return None
        cache=getattr(self,'_fresh_cache',None)
        key=digest([read.url,read.headers])
        try:
            if cache is not None and key in cache:
                body=cache[key]
            else:
                if self.read_calls>=4: return None
                self.read_calls+=1
                response=self.page.context.request.get(read.url,headers=dict(read.headers,**{'Cache-Control':'no-cache'}),
                    timeout=2000,max_redirects=0)
                if not response.ok or len(response.body())>MAX_BODY: return None
                body=response.json()
                if cache is not None: cache[key]=body
            rows=at_path(body,read.path)
            if not isinstance(rows,list) or len(rows)>256: return None
            if not all(isinstance(r,dict) and identity(r) is not None for r in rows): return None
            projected=[flat(r) for r in rows]
            if any(r is None for r in projected) or len({identity(r) for r in projected})!=len(rows): return None
            return projected
        except Exception: return None

    def creation(self,baseline,since,parameters,contract=None):
        """One acknowledged create + unique new independent row matching all inputs."""
        self.drain()
        self.diagnostics=dict(baseline_reads=len(baseline),fresh_failures=0,field_missing=0,field_mismatch=0,parameter_mismatch=0,new_rows=0,missing_fields=[])
        writes=[w for w in self.writes if w['sequence']>since]
        self.diagnostics['mutations']=len(writes)
        self.diagnostics['methods']=[w['method'] for w in writes]
        if len(writes)!=1: return None,'missing-or-multiple-mutations'
        write=writes[0]
        if write['method']!='POST' or not write['ok'] or not write['data'] or identity(write['item']) is None:
            return None,'unsupported-or-failed-mutation'
        payload=write['data']; ack=write['item']; new_id=identity(ack)
        mapping={}
        for ref,value in parameters.items():
            matches=[k for k,v in payload.items() if type(v) is str and v==value]
            if len(matches)!=1: return None,'uncorrelated-parameters'
            mapping[ref]=matches[0]
        if not mapping: return None,'missing-parameters'
        if contract and mapping!=contract['parameter_fields']: return None,'changed-parameter-contract'
        proofs=[]
        self.read_calls=0
        # Prefer the observed REST collection label, including embedded arrays in
        # a parent's GET. No new endpoint is derived from the mutation route.
        related=[r for r in baseline if r.collection==write['collection']]
        candidates=related if related else baseline
        for read in candidates:
            if contract and (read.collection!=contract['collection'] or list(read.path)!=contract['record_path']): continue
            if new_id in {identity(r) for r in read.rows}: continue
            if read.rows and not all(k in read.rows[0] for k in mapping.values()): continue
            rows=self.fresh(read)
            if rows is None:
                self.diagnostics["fresh_failures"]+=1
                continue
            # All acknowledged/requested scalar fields that can be read back must
            # agree. Parent ownership fields from the ack cannot silently differ.
            fields=dict(payload,**{k:v for k,v in ack.items() if k.lower().endswith('id')})
            old_ids={identity(r) for r in read.rows}
            for r in rows:
                if identity(r) in old_ids: continue
                self.diagnostics['new_rows']+=1
                self.diagnostics['field_missing']+=sum(k not in r for k in fields if k!='id')
                self.diagnostics['missing_fields']=sorted(set(self.diagnostics['missing_fields'])|{k for k in fields if k!='id' and k not in r})
                self.diagnostics['field_mismatch']+=sum(k in r and str(r[k])!=str(v) for k,v in fields.items() if k!='id')
                self.diagnostics['parameter_mismatch']+=sum(k not in r or r[k]!=payload[k] for k in mapping.values())
            found=[r for r in rows if identity(r) not in old_ids and all(k in r and type(r[k]) is str and r[k]==payload[k] for k in mapping.values())
                   and all(k in r and ((str(r[k])==str(v)) if k.lower().endswith('id') else (type(r[k]) is type(v) and r[k]==v)) for k,v in fields.items() if k!='id')]
            if len(found)==1 and identity(found[0])==new_id:
                proofs.append(dict(collection=read.collection,record_path=list(read.path),parameter_fields=mapping,
                    fact=read.collection+'_created',read=read,receipt=dict(transport=write['transport'],
                    acknowledged_id_matches=True,acknowledged_id_digest=digest(new_id),new_record_count=1,parameter_matches=len(mapping),fresh_read=True)))
        if len(proofs)!=1: return None,'missing-or-ambiguous-readback'
        return proofs[0],'independent-readback-passed'
