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
