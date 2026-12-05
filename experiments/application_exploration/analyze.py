"""Conservative inventory and metrics from observed production browser evidence."""
import argparse
from collections import Counter,defaultdict
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import urlsplit,urljoin

ROUTES=['/','/login','/register','/projects/:id','/boards/:id','/cards/:id','/settings','/settings/profile','/settings/preferences','/settings/account','/settings/authentication','/settings/about','/settings/instance','/settings/users','/projects/:id/settings']
MODULES={'/':'Project dashboard','/login':'Local authentication','/register':'Account registration','/projects/:id':'Project / board catalogue','/boards/:id':'Kanban board, lists, cards, filters','/cards/:id':'Card detail modal, tasks, description, activity, attachments, dates and timer','/settings':'Redirect alias to profile','/settings/profile':'Name, phone, organization and avatar','/settings/preferences':'Language, default view, subscription and sidebar preferences','/settings/account':'Username and email edit popups with password confirmation','/settings/authentication':'Password edit popup with current-password confirmation','/settings/about':'Version and project links','/settings/instance':'Instance registration policy (admin)','/settings/users':'User administration (admin)','/projects/:id/settings':'Project configuration, managers and background (manager)'}
def route(url):
 return re.sub(r'(?<=/)\d+(?=/|$)',':id',urlsplit(url).path) or '/'
def load(path):return json.loads(path.read_text())
def lines(path):return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []
def cell(x):return str(x or '').replace('|','\\|').replace('\n',' ')[:220]
def key(r,e):return (r,e.get('tag'),e.get('role') or '',e.get('name') or '',e.get('type') or '',route(e['href']) if e.get('href','') else '')
def interactive(e):return e['tag'] in {'a','button','input','textarea','select','summary'} or e.get('role') in {'button','link','tab','checkbox','radio','switch','combobox','option','menuitem','gridcell','textbox','spinbutton','slider'}
def dump(path,obj):path.write_text(json.dumps(obj,indent=2,default=str)+'\n')
def main():
 p=argparse.ArgumentParser();p.add_argument('root',type=Path);a=p.parse_args();root=a.root;dest=root.parent
 phases=[d for d in sorted(root.iterdir()) if d.is_dir() and (d/'phase.json').exists()]
 components={};states=[];transitions=[];actions=[];mutations=[];events_count=Counter();rendered=defaultdict(list);attempted_routes=set();link_edges=set();api=Counter();validated=set();attempted=set();all_events=[];concrete={};popup_owners={}
 for d in phases:
  snapshots=lines(d/'snapshots.jsonl');byid={s['id']:s for s in snapshots};evs=lines(d/'events.jsonl');pending={}
  for s in snapshots:
   if not s['url'].startswith('http'):continue
   r=route(s['url']);ref=f'{d.name}/snapshots.jsonl:{s["id"]+1}'
   # A URL alone or an SPA loading screen is not a rendered page.
   if s['elements'] and len(s['text'].strip())>20 and 'Page Not Found' not in s['text'] and r in ROUTES:rendered[r].append(ref)
   states.append(dict(phase=d.name,id=s['id'],route=r,url=s['url'],title=s['title'],reason=s['reason']))
   concrete.setdefault(s['url'],dict(url=s['url'],route=r,observed=False,evidence=ref,title=s['title']))['observed']=True
   for e in s['elements']:
    if e.get('haspopup'):
     popup_owners.setdefault((r,e['selector'],e.get('name','')),dict(route=r,**e,evidence=ref))
    if not interactive(e):continue
    k=key(r,e)
    if k not in components:components[k]=dict(id='C'+hashlib.sha256(json.dumps(k).encode()).hexdigest()[:10],route=r,**e,first_evidence=ref,occurrences=0)
    components[k]['occurrences']+=1
    href=e.get('href')
    if href and not href.startswith(('http','mailto','javascript','#')):
     link_edges.add((r,route(href)))
     target=urljoin(s['url'],href);concrete.setdefault(target,dict(url=target,route=route(target),observed=False,evidence=ref,title=''))
  for e in evs:
   events_count[e['kind']]+=1;all_events.append(dict(phase=d.name,**e))
   if e['kind']=='assessment_browser_action':
    before=byid.get(e.get('before'));after=byid.get(e.get('after'));item=dict(phase=d.name,**e,validation=None)
    if before and after:
     br,ar=route(before['url']),route(after['url'])
     if before['url']!=after['url']:
      transitions.append(dict(phase=d.name,before=e['before'],after=e['after'],source=br,target=ar,api=e['api'],api_success=e['success']))
      if e['success'] and ar in rendered:item['validation']='navigation-url-change; rendered content recorded separately'
     target=e.get('element')
     if target:
      k=key(br,target);attempted.add(k)
      name=e['api'].split('.')[-1]
      args=e.get('args',[]);requested=args[-1] if args else None
      candidates=[x for x in after['elements'] if key(ar,x)==key(br,target)]
      if e['success'] and name=='fill' and requested is not None and target.get('type')!='password' and len(candidates)==1 and candidates[0].get('value')==requested:item['validation']='input value equals requested value'
      if e['success'] and name in ('check','uncheck') and len(candidates)==1 and candidates[0].get('checked')==(name=='check'):item['validation']='checked state equals requested state'
      controls=target.get('controls')
      if e['success'] and name=='click' and controls and any(x.get('selector')=='#'+controls for x in after['elements']) and not any(x.get('selector')=='#'+controls for x in before['elements']):item['validation']='ARIA-owned popup appeared'
      if item['validation'] and k in components:validated.add(k)
    actions.append(item)
   if e['kind']=='http_response':
    api[e['method'],route(e['url']),e['status']]+=1
    if route(e['url']) in ROUTES:attempted_routes.add(route(e['url']))
   if e['kind']=='socket_request':
    api[e['operation'].upper(),route(e.get('route') or ''),'socket-request']+=1
    pending[e['ack']]=e
   if e['kind']=='socket_ack':
    request=pending.pop(e['ack'],None)
    if request and request['operation']!='get':
     response=e.get('response',[{}])[0];mutations.append(dict(phase=d.name,request=request,response=response,acknowledged=200<=response.get('statusCode',0)<300))
 # The redirect alias is accounted for through its HTTP request and destination observations.
 reached=set(rendered)|attempted_routes
 for c in components.values():
  k=key(c['route'],c);c['attempted']=k in attempted;c['ui_postcondition_validated']=k in validated
 interactive_map={c['id']:c for c in components.values()}
 dump(root/'popup-owners.json',list(popup_owners.values()));dump(root/'concrete-pages.json',list(concrete.values()));dump(root/'components.json',interactive_map);dump(root/'actions.json',actions);dump(root/'navigation.json',dict(links=sorted(link_edges),transitions=transitions));dump(root/'mutations.json',mutations);dump(root/'api-interactions.json',[dict(method=k[0],route=k[1],status=k[2],count=v) for k,v in sorted(api.items(),key=lambda x:str(x[0]))])
 dump(root/'observed-sitemap.json',dict(states=states,links=sorted(link_edges),transitions=transitions,production_sitemaps=[str(d.relative_to(root)/'sitemap.json') for d in phases if (d/'sitemap.json').exists()]))
 unique_transitions={(t['source'],t['target']) for t in transitions if t['api_success']}
 eligible_links={(s,t) for s,t in link_edges if s in ROUTES and t in ROUTES and s!=t}
 generations=[e for e in all_events if e['kind'] in ('generation','dropdown_generation') and e.get('generated')]
 replays=[e for e in all_events if e['kind']=='po_replay'];lookups=[e for e in all_events if e['kind']=='po_lookup']
 metrics=dict(phases=len(phases),route_coverage=dict(numerator=len(set(ROUTES)&reached),denominator=len(ROUTES)),page_coverage=dict(numerator=len(set(ROUTES)-{'/settings'} & set(rendered)),denominator=len(ROUTES)-1),observed_interactive_components=len(components),attempted_observed_components=len(set(components)&attempted),ui_postcondition_validated_components=len(validated),interactive_component_coverage_scope='Only observed semantic identities; application-wide denominator unknown',action_coverage=dict(numerator=len(validated),denominator=len(components),scope='conservative one-primary-interaction-per-observed-component proxy; not exhaustive action space'),browser_action_attempts=len(actions),browser_api_returns_success=sum(e['success'] for e in actions),navigation_transition_coverage=dict(numerator=len(eligible_links&unique_transitions),denominator=len(eligible_links),scope='observed internal link edges only; button-driven and hidden edges make full denominator unknown'),po_generation_count=len(generations),po_reuse_attempts=len(replays),po_reuse_successes=sum(e['success'] for e in replays),po_reuse_success_rate=sum(e['success'] for e in replays)/len(replays) if replays else None,po_fallback_rate=sum(not e['success'] for e in replays)/len(replays) if replays else None,po_lookup_misses=sum(not e['success'] for e in lookups),event_counts=events_count,mutation_requests=len(mutations),acknowledged_mutations=sum(m['acknowledged'] for m in mutations))
 dump(root/'metrics.json',metrics)
 page=['# Page inventory','', 'This inventory combines source routes and actual Chromium observations of Docker 4gaBoards. A rendered page requires visible controls and nonempty content; HTTP 200 alone is insufficient. `/settings` is a redirect alias. Route-entry phases are supplied assessment seeds, not autonomous discoveries. OAuth and the catch-all are recorded separately.','', '| Route | Module | Browser status | First rendering evidence |','|---|---|---|---|']
 for r in ROUTES:
  status='Rendered' if r in rendered else 'Requested; redirect alias' if r=='/settings' and r in reached else 'Source-known; not rendered (not evidence of inaccessibility)'
  page.append(f'| `{r}` | {MODULES[r]} | {status} | {cell(rendered.get(r,[""])[0])} |')
 page+=['','`/google-callback` is a source constant used by the login saga, not an explicit React Route; `/auth/google` and `/auth/google/callback` are server OAuth endpoints. External identity-provider traffic is blocked in the disposable benchmark. Catch-all requests from generic teardown and `/__assessment_missing__` are error-state probes, not additional functional pages.','','## Observed navigation relationships','','Link visibility establishes a possible edge, not successful traversal. `raw/navigation.json` retains all concrete browser transitions, including direct entry and failed/error routes.','','| Source | Link target | Successful URL transition seen |','|---|---|---|']
 for s,t in sorted(link_edges):page.append(f'| `{s}` | `{t}` | {"Yes" if (s,t) in unique_transitions else "No"} |')
 page+=['','## Source-backed navigation','','Header → dashboard/settings/users; sidebar → projects and settings sections; project → boards/project settings; board → card modal; closing a card → its board. Source: `client/components/Root.jsx`, `Static/Sidebar.jsx`, `UserPopup/UserPopup.jsx`, `Boards/Boards.jsx`, `BoardActions/BoardActions.jsx`, `containers/CardModalContainer.js`. Only the rows above constitute browser evidence.']
 page+=['','## Concrete URL observations','','Each URL below was present in a browser snapshot or a visible internal link. Dynamic instances are retained instead of silently equating route families with individual pages. Generic recovery/teardown guesses are explicitly error/unknown probes. A discovered link without rendering is not evidence of an inaccessible page.','','| URL | Route family | Status | Evidence |','|---|---|---|---|']
 for url,c in sorted(concrete.items()):
  status='Browser-observed main route' if c['observed'] and c['route'] in ROUTES else 'Browser-observed error/unknown route probe' if c['observed'] else 'Link-discovered; not rendered'
  page.append(f'| `{url}` | `{c["route"]}` | {status} | {c["evidence"]} |')
 (dest/'PAGE_INVENTORY.md').write_text('\n'.join(page)+'\n')
 comp=['# Component inventory','','Each row is a discovered visible semantic identity `(route, tag, role, name, type, href)`, merged across repeated snapshots. Dynamic labels may split identities; duplicate identical labels may merge controls. DOM paths and complete properties are retained in `raw/components.json` and per-state `raw/*/snapshots.jsonl`. Counts are bounded observed-set metrics, not an application-wide denominator. Disabled controls remain discovered.','','“Validated” below means a specific UI postcondition (input value, checked state, ARIA-owned popup, or URL transition), not persisted business success. Older natural exploration records lack target descriptors and cannot contribute to this conservative validation count.','','| ID | Route | Tag / role / type | Name | DOM characteristics | Interaction | Evidence |','|---|---|---|---|---|---|---|']
 for c in sorted(components.values(),key=lambda x:(x['route'],x['name'],x['id'])):
  props='; '.join(f'{k}={c[k]}' for k in ('classes','disabled','readonly','haspopup','controls','owner') if c.get(k) not in (None,'',False))
  status='Validated UI postcondition' if c['ui_postcondition_validated'] else 'Attempted; no validated postcondition' if c['attempted'] else 'Discovered only'
  comp.append(f'| {c["id"]} | `{c["route"]}` | {cell(c["tag"]+" / "+str(c.get("role") or "")+" / "+str(c.get("type") or ""))} | {cell(c["name"])} | {cell(props)} | {status} | {c["first_evidence"]} |')
 comp+=['','## Source-known areas requiring further states','','Card label/member/task controls, due-date calendar, timer editor, attachment uploader/gallery, markdown editor modes, board filtering/search/view switching, export/import, manager and membership permission steps, destructive confirmation, account credential editors, avatar/background file pickers, Google authentication, and notifications vary with data and permissions. A component appearing in source is not counted as browser discovery until rendered. Shared primitives live under `components/Utils`: Button, Input, TextArea, Dropdown, Checkbox, Radio, FilePicker, Form, Modal, Popup, Markdown and Table.']
 comp+=['','## ARIA popup owners','','These observed owner containers often wrap a button already counted above. They are recorded separately to preserve ownership semantics without treating a wrapper and its child as independent validated actions. Full selectors, expanded state and ARIA properties are in `raw/popup-owners.json`.','','| Route | Owner tag / name | Popup semantics | Evidence |','|---|---|---|---|']
 for owner in popup_owners.values():
  comp.append(f'| `{owner["route"]}` | {cell(owner["tag"]+" / "+owner["name"])} | haspopup={cell(owner["haspopup"])}; controls={cell(owner.get("controls"))}; expanded={cell(owner.get("expanded"))} | {owner["evidence"]} |')
 (dest/'COMPONENT_INVENTORY.md').write_text('\n'.join(comp)+'\n')
 print(json.dumps(metrics,indent=2))
if __name__=='__main__':main()
