"""4gaBoards timer readback; separate from generic form semantics and SQL oracle."""
from urllib.parse import urlsplit

class TimerPersistence:
    def __init__(self,driver,card_id,data):
        self.driver,self.card_id,self.data=driver,card_id,data;self.evidence=[]

    def __call__(self):
        page=self.driver.page;url=urlsplit(page.url);base=url.scheme+'://'+url.netloc
        token=next((c['value'] for c in page.context.cookies([base]) if c['name']=='accessToken'),None)
        if not token:return 'uncertain'
        response=page.context.request.get(base+'/api/cards/'+self.card_id,headers={'Authorization':'Bearer '+token},timeout=5000)
        card=response.json().get('item',{}) if response.ok else {}
        timer=card.get('timer') or {}
        try:expected=sum(int(self.data[k])*m for k,m in [('Hours',3600),('Minutes',60),('Seconds',1)])
        except (ValueError,KeyError):expected=None
        result='verified' if expected is not None and str(card.get('id'))==self.card_id and timer.get('total')==expected and timer.get('startedAt') is None else 'uncertain'
        self.evidence.append(dict(card_id=self.card_id,status=response.status,timer=timer,expected_total=expected,result=result))
        return result


class ProjectCreationPersistence:
    """Application API readback for a newly created project, excluding old IDs."""
    evidence_key='matched_projects'

    def __init__(self,driver,start_url,data):
        self.driver=driver;self.data=data;self.evidence=[];self.resource_id=None
        url=urlsplit(start_url);self.base=url.scheme+'://'+url.netloc
        self.initial=self._read()
        self.initial_ids={str(r['id']) for r in self.initial or []}

    def _read(self):
        page=self.driver.page
        token=next((c['value'] for c in page.context.cookies([self.base]) if c['name']=='accessToken'),None)
        if not token:return None
        response=page.context.request.get(self.base+'/api/projects',headers={'Authorization':'Bearer '+token},timeout=5000)
        return response.json().get('items') if response.ok else None

    def __call__(self):
        rows=self._read()
        values=list(self.data.values())
        found=[r for r in rows or [] if str(r['id']) not in self.initial_ids and len(values)==1 and r.get('name')==values[0]]
        result='verified' if self.initial is not None and rows is not None and len(found)==1 else 'uncertain'
        self.resource_id=str(found[0]['id']) if result=='verified' else None
        self.evidence.append(dict(result=result,initial_ids=sorted(self.initial_ids),matched_resources=found,**{self.evidence_key:found}))
        return result


class BoardCreationPersistence(ProjectCreationPersistence):
    """Read new boards through their expected parent's application API."""
    evidence_key='matched_boards'

    def __init__(self,driver,start_url,data):
        self.parent_id=urlsplit(start_url).path.rstrip('/').split('/')[-1]
        super().__init__(driver,start_url,data)

    def _read(self):
        page=self.driver.page
        token=next((c['value'] for c in page.context.cookies([self.base]) if c['name']=='accessToken'),None)
        if not token:return None
        response=page.context.request.get(self.base+'/api/projects/'+self.parent_id,
            headers={'Authorization':'Bearer '+token},timeout=5000)
        if not response.ok:return None
        return [r for r in response.json().get('included',{}).get('boards',[])
                if str(r.get('projectId'))==self.parent_id]


class ListCreationPersistence(BoardCreationPersistence):
    """Read newly created lists in the explicitly requested board context."""
    evidence_key='matched_lists'

    def bind_context(self,source_url,target_url):
        """Explicit board-to-board binding, supported by both live parent GETs.

        The generic runtime still validates the exposed owned form. This adapter
        cannot authorize a different origin, entity route or implicit parent.
        """
        import re
        source=urlsplit(source_url);target=urlsplit(target_url)
        expected=urlsplit(self.base)
        result=dict(status='uncertain',source_url=source_url,target_url=target_url,parents=[])
        if (source.scheme,source.netloc)!=(expected.scheme,expected.netloc) or (target.scheme,target.netloc)!=(expected.scheme,expected.netloc):return result
        if target.path!='/boards/'+self.parent_id or source.query or target.query or source.fragment or target.fragment:return result
        if not re.fullmatch(r'/boards/[0-9]+',source.path):return result
        token=next((c['value'] for c in self.driver.page.context.cookies([self.base]) if c['name']=='accessToken'),None)
        if not token:return result
        for path in (source.path,target.path):
            response=self.driver.page.context.request.get(self.base+'/api'+path,headers={'Authorization':'Bearer '+token},timeout=5000)
            item=response.json().get('item',{}) if response.ok else {}
            if str(item.get('id'))!=path.split('/')[-1] or not item.get('projectId'):return result
            result['parents'].append(dict(id=str(item['id']),project_id=str(item['projectId']),http_status=response.status))
        if self.initial is not None:result['status']='verified'
        self.evidence.append(dict(context_binding=result))
        return result

    def _read(self):
        page=self.driver.page
        token=next((c['value'] for c in page.context.cookies([self.base]) if c['name']=='accessToken'),None)
        if not token:return None
        response=page.context.request.get(self.base+'/api/boards/'+self.parent_id,
            headers={'Authorization':'Bearer '+token},timeout=5000)
        if not response.ok:return None
        return [r for r in response.json().get('included',{}).get('lists',[])
                if str(r.get('boardId'))==self.parent_id]
