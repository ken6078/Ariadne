"""Capture synchronous browser actions selected by ordinary strategies.

Hooks are installed once, but act only on an opted-in page's current runtime.
Nested driver/browser calls are suppressed, so actions execute and record once.
"""
from contextvars import ContextVar
from functools import wraps
import uuid

from agent_framework import ActionCommand, ActionResult

_DEPTH = ContextVar('workflow_browser_capture_depth', default=0)
_INSTALLED = False


def current(obj):
    impl = obj._impl_obj
    frame = getattr(impl, '_frame', None)
    page = getattr(frame or impl, '_page', impl)
    api = getattr(page, '_pw_api_instance_', None)
    return getattr(api, '_automatic_workflow_runtime', None)


def install():
    global _INSTALLED
    if _INSTALLED:
        return
    _INSTALLED = True
    from playwright.sync_api import Page, Frame, Locator, ElementHandle, Keyboard, Mouse
    for cls in (Page, Frame, Locator, ElementHandle, Keyboard, Mouse):
        for name in ('click', 'fill', 'press', 'select_option', 'dblclick', 'check',
                     'uncheck', 'goto', 'go_back', 'go_forward', 'reload', 'hover',
                     'type', 'press_sequentially', 'set_input_files', 'drag_to', 'evaluate', 'evaluate_all', 'evaluate_handle', 'eval_on_selector', 'eval_on_selector_all', 'dispatch_event', 'insert_text'):
            if not hasattr(cls, name):
                continue
            original = getattr(cls, name)

            @wraps(original)
            def call(obj, *args, _original=original, _name=name, _cls=cls, **kwargs):
                runtime = current(obj)
                if runtime is None or _DEPTH.get() or runtime.capture_suspended():
                    return _original(obj, *args, **kwargs)
                token = _DEPTH.set(_DEPTH.get() + 1)
                try:
                    frame=getattr(obj._impl_obj,'_frame',None)
                    if _cls is Frame: frame=obj._impl_obj
                    if frame is not None and frame is not runtime.page.main_frame._impl_obj:
                        runtime.abandon('unsupported-frame-boundary')
                        return _original(obj,*args,**kwargs)
                    if _name in {'evaluate','evaluate_all','evaluate_handle','eval_on_selector','eval_on_selector_all','dispatch_event'}:
                        return runtime.capture_evaluation(lambda: _original(obj, *args, **kwargs))
                    if _name not in {'click', 'fill', 'press', 'select_option'}:
                        runtime.flush()
                        runtime.abandon('browser-' + _name + '-boundary')
                        return _original(obj, *args, **kwargs)
                    if _cls in (Keyboard, Mouse):
                        pin = uuid.uuid4().hex
                        coords = list(args[:2]) if _cls is Mouse else None
                        if _cls is Mouse and len(coords)!=2:
                            coords=[kwargs.get('x'),kwargs.get('y')]
                        runtime.page.evaluate('''({pin,coords})=>{
                          let e=coords?document.elementFromPoint(...coords):document.activeElement;
                          if(coords)e=e?.closest('button,a,input,textarea,select,[role=button],[role=option]')||e;
                          e?.setAttribute('data-auto-target',pin);
                        }''',dict(pin=pin,coords=coords))
                        target=runtime.page.locator('[data-auto-target="'+pin+'"]')
                        values=args
                    elif _cls in (Page, Frame):
                        selector = args[0] if args else kwargs.get('selector', '')
                        target = obj.locator(selector)
                        # Deprecated Page/Frame APIs choose the first DOM match
                        # unless strict=True; observe the same actual target.
                        if not kwargs.get('strict',False): target=target.first
                        values = args[1:]
                    else:
                        target = obj
                        values = args
                    if _cls is ElementHandle:
                        pin = uuid.uuid4().hex
                        try:
                            target.evaluate('(e,t)=>e.setAttribute("data-auto-target",t)', pin)
                            target = runtime.page.locator('[data-auto-target="'+pin+'"]')
                        except Exception:
                            runtime.abandon('unresolved-browser-handle')
                            return _original(obj, *args, **kwargs)
                    params = {}
                    if _name == 'press':
                        params['key'] = values[0] if values else kwargs.get('key')
                    if _name == 'fill':
                        params['value'] = values[0] if values else kwargs.get('value')
                    if _name == 'select_option':
                        params['value'] = values[0] if values else kwargs.get('value')
                    command = ActionCommand('browser-observed', _name, params)
                    returned = []
                    def execute(command):
                        returned.append(_original(obj, *args, **kwargs))
                        return ActionResult(success=True, observation='browser-action-completed')
                    runtime.execute(command, execute, locator=target)
                    return returned[0] if returned else None
                finally:
                    _DEPTH.reset(token)
            setattr(cls, name, call)
