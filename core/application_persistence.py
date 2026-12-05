"""Application readback adapter. Evaluation SQL is deliberately not accessible here."""
from urllib.parse import urlsplit


class FourGaBoardsPersistence:
    def __init__(self, driver, card_id, option):
        self.driver, self.card_id, self.option = driver, card_id, option
        self.evidence = []

    def __call__(self, actions):
        # Read via the application's authenticated HTTP API, outside optimistic
        # Redux state. Require the matching list record as well as the card ID.
        page = self.driver.page
        origin = urlsplit(page.url)
        base = origin.scheme + '://' + origin.netloc
        cookies = page.context.cookies([base])
        token = next((c['value'] for c in cookies if c['name'] == 'accessToken'), None)
        if not token:
            return 'uncertain'
        headers = {'Authorization': 'Bearer ' + token}
        try:
            response = page.context.request.get(base + '/api/cards/' + self.card_id,
                                                headers=headers, timeout=5000)
            body = response.json() if response.ok else {}
            card = body.get('item', {})
            lists = body.get('included', {}).get('lists', [])
            matched = [x for x in lists if str(x.get('id')) == str(card.get('listId'))]
            # Some releases include only the card; fetch its board's list records.
            if not matched and card.get('boardId'):
                board = page.context.request.get(base + '/api/boards/' + str(card['boardId']),
                                                 headers=headers, timeout=5000)
                if board.ok:
                    matched = [x for x in board.json().get('included', {}).get('lists', [])
                               if str(x.get('id')) == str(card.get('listId'))]
            result = ('verified' if str(card.get('id')) == self.card_id and len(matched) == 1
                      and matched[0].get('name') == self.option else 'uncertain')
            self.evidence.append(dict(card_id=self.card_id, list_id=card.get('listId'),
                                      status=response.status, result=result))
            return result
        except Exception as exc:
            self.evidence.append(dict(result='uncertain', error=type(exc).__name__))
            return 'uncertain'
