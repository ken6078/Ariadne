"""Disposable HTTP browser fixtures and independent AUT evidence adapters.

Test-only mock model; browser operations, HTTP persistence and auth checks are real.
No passwords, cookies, request bodies or exception text are written to disk.
"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import secrets
import threading
from urllib.parse import urlsplit


HTML = '''<!doctype html><meta charset="utf-8"><title>Isolated workflow fixture</title>
<form id="create"><input aria-label="Title" name="title"><select aria-label="Category" name="category">
<option value="a">A</option><option value="b">B</option></select><input aria-label="Date" name="date" type="date">
<button>Create</button></form>
<form id="login"><input aria-label="Username" name="username" autocomplete="username">
<input aria-label="Password" name="password" type="password"><button>Sign in</button></form>
<button id="settings" onclick="document.querySelector('#change').hidden=false">Settings</button>
<form id="change" hidden><input aria-label="Old password" name="old_password" type="password">
<input aria-label="New password" name="new_password" type="password"><button>Change password</button></form>
<output id="status">idle</output>
<script>
for(const f of document.forms) f.onsubmit=async event=>{
 event.preventDefault(); const data=Object.fromEntries(new FormData(f));
 const response=await fetch('/'+f.id,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
 document.querySelector('#status').textContent=response.ok?'done':'failed';
};
</script>'''


class FixtureServer:
    def __init__(self):
        self.username=secrets.token_hex(12)
        self.password=secrets.token_urlsafe(24)
        self.records=[];self.sessions=set()
        owner=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def reply(self,code,data,cookie=None):
                content=json.dumps(data).encode()
                self.send_response(code);self.send_header('Content-Type','application/json')
                if cookie:self.send_header('Set-Cookie','session='+cookie+'; HttpOnly; Path=/; SameSite=Strict')
                self.end_headers();self.wfile.write(content)
            def authenticated(self):
                return any('session='+s in self.headers.get('Cookie','') for s in owner.sessions)
            def do_GET(self):
                route=urlsplit(self.path).path
                if route=='/records':return self.reply(200,owner.records)
                if route=='/identity':return self.reply(200,{'id':'isolated-account' if self.authenticated() else None})
                self.send_response(200);self.send_header('Content-Type','text/html');self.end_headers();self.wfile.write(HTML.encode())
            def do_POST(self):
                data=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                if self.path=='/create':
                    owner.records.append(dict(id=len(owner.records)+1,**data));return self.reply(201,{'accepted':True})
                if self.path=='/login':
                    if data.get('username')==owner.username and data.get('password')==owner.password:
                        session=secrets.token_hex(24);owner.sessions.add(session);return self.reply(200,{'accepted':True},session)
                    return self.reply(401,{'accepted':False})
                if self.path=='/change' and self.authenticated() and data.get('old_password')==owner.password:
                    owner.password=data['new_password'];return self.reply(200,{'accepted':True})
                self.reply(403,{'accepted':False})
        self.server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        self.base='http://127.0.0.1:'+str(self.server.server_port)
        self.worker=threading.Thread(target=self.server.serve_forever,daemon=True)
    def __enter__(self):self.worker.start();return self
    def __exit__(self,*exc):self.server.shutdown();self.server.server_close();self.worker.join()


class FixtureEvidence:
    """Read persisted records/session identity, or independently authenticate.

    Password verification uses two fresh detached API contexts and checks actual
    identity plus rejection of the old credential. The test account/server is
    discarded after each case. UI status is a separate, weaker observation.
    """
    def __init__(self,driver,server,kind,values):
        self.driver=driver;self.server=server;self.kind=kind;self.values=values
        self.result_fact={'create':'record_created','login':'authenticated_identity','change':'credential_rotated'}[kind]
        self.facts={'ready':'precondition','ui_changed':'ui',self.result_fact:'business'}
    def before(self):
        self.initial=self.driver.page.context.request.get(self.server.base+'/records').json()
        self.was_authenticated=self.driver.page.context.request.get(self.server.base+'/identity').json()['id'] is not None
        return {'ready':True,'ui_changed':False,self.result_fact:False}
    def authenticate(self,password):
        # A fresh request context cannot replace cookies in the browser session.
        # Detached HTTP cookie jars never mutate the active browser session.
        import urllib.request
        import urllib.error
        import http.cookiejar
        opener=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        req=urllib.request.Request(self.server.base+'/login',data=json.dumps({'username':self.server.username,'password':password}).encode(),headers={'Content-Type':'application/json'})
        try:
            with opener.open(req,timeout=3) as r:accepted=r.status==200
            with opener.open(self.server.base+'/identity',timeout=3) as r:identity=json.load(r)['id']
            return accepted and identity=='isolated-account'
        except urllib.error.HTTPError:return False
    def after(self):
        self.driver.page.wait_for_function("document.querySelector('#status').textContent!=='idle'",timeout=3000)
        if self.kind=='create':
            initial={r['id'] for r in self.initial}
            rows=self.driver.page.context.request.get(self.server.base+'/records').json()
            result=len([r for r in rows if r['id'] not in initial and all(r.get(k)==v for k,v in self.values.items())])==1
        elif self.kind=='login':
            result=not self.was_authenticated and self.driver.page.context.request.get(self.server.base+'/identity').json()['id']=='isolated-account'
        else:
            result=self.was_authenticated and self.authenticate(self.values['new_password']) and not self.authenticate(self.values['old_password'])
        return {'ready':True,'ui_changed':self.driver.page.locator('#status').inner_text()=='done',self.result_fact:bool(result)}


class ReferenceBackend:
    """An offline model substitute that references any supplied linear trace."""
    def __init__(self):self.inputs=[]
    def chat(self,system,user,**kwargs):
        self.inputs.append((system,user))
        source=json.loads(user)
        business=[e for e in source['evidence'] if e['kind']=='business' and e['phase']=='after' and e['value']]
        if not business:return json.dumps({'candidates':[],'abstain':'No independent outcome evidence'})
        p=dict(name=business[0]['fact'],description='Replay the observed linear operation with independent outcome readback.',
            parameters=[{'ref':ref,'purpose':'Runtime input for the observed operation'} for ref in source['parameters']],
            steps=[dict(action_ref=a['id'],target_ref=a['target_ref'],**({'parameter_ref':a['parameter_ref']} if 'parameter_ref' in a else {})) for a in source['actions']],
            preconditions=[{'evidence_ref':e['id'],'predicate':'is_true'} for e in source['evidence'] if e['kind']=='precondition' and e['phase']=='before' and e['value']],
            postconditions=[{'evidence_ref':e['id'],'predicate':'is_true'} for e in source['evidence'] if e['kind'] in {'business','ui'} and e['phase']=='after' and e['value']])
        return json.dumps({'candidates':[p],'abstain':''})
