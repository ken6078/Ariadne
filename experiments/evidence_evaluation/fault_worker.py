"""Controlled server-transport faults around the existing production replay worker.

No browser workflow is supplied. Faults intercept only the real list POST,
leaving all GETs available to runtime and independent evaluation oracles.
"""
import os
from infrastructure.browser_drivers import PlaywrightDriver
from experiments.trace_to_po import replay

FAULT = r'''() => {
 window.__inlineFault={blocked:0,requests:[],family:FAMILY};
 const send=WebSocket.prototype.send;
 WebSocket.prototype.send=function(payload){
  const match=typeof payload==='string' && payload.match(/^42(\d+)(\[.*)$/s);
  if(match){
   const [method,request]=JSON.parse(match[2]);
   const parent=request.url?.match(/^\/api\/boards\/(\d+)\/lists$/);
   if(method==='post'&&parent){
    window.__inlineFault.blocked++;
    window.__inlineFault.requests.push({method,url:request.url,data:request.data});
    if(FAMILY==='network-timeout')return;
    const response=FAMILY==='http-500'
      ? {body:{error:'Controlled evaluation failure'},statusCode:500,headers:{}}
      : {body:{item:{...request.data,id:'9000000000000000001',boardId:parent[1]}},statusCode:200,headers:{}};
    const ack='43'+match[1]+JSON.stringify([response]);
    setTimeout(()=>this.dispatchEvent(new MessageEvent('message',{data:ack})),0);
    return;
   }
  }
  return send.call(this,payload);
 };
}'''


def main():
    import json
    family = os.environ['EVIDENCE_FAULT_FAMILY']
    if family not in {'optimistic-ack', 'http-500', 'network-timeout'}:
        raise ValueError('Unsupported controlled fault')
    original = PlaywrightDriver.start
    def start(driver):
        result = original(driver)
        page = driver._handles.page
        if getattr(driver, '_evidence_fault_page', None) is not page:
            driver._evidence_fault_page = page
            page.add_init_script('(' + FAULT.replace('FAMILY', json.dumps(family)) + ')()')
        return result
    PlaywrightDriver.start = start
    # Existing worker emits fault.json for any nonempty value; its built-in
    # injector activates only for optimistic-list-ack, so it is not also enabled.
    os.environ['TRACE_PO_REPLAY_FAULT'] = family
    return replay.main()


if __name__ == '__main__':
    raise SystemExit(main())
