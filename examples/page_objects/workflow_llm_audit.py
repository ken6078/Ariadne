"""Opt-in workflow request/reply capture through the existing backend interface.

Records application-level messages and exact returned text, not HTTP headers,
provider response IDs or usage (the shared chat interface does not expose them).
"""
import json
import os
from pathlib import Path
import re
import time
import uuid

from core.workflow_objects import PROMPT_VERSION, validate_index


class WorkflowAuditBackend:
    def __init__(self, backend, directory):
        self.backend = backend
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=False)
        self.calls = 0
        self.forbidden = {value for name, value in os.environ.items()
                          if re.search(r'API_KEY|TOKEN|PASSWORD|SECRET', name, re.I) and len(value) >= 8}

    def _safe(self, text):
        if any(value in text for value in self.forbidden):
            raise ValueError('credential-in-audit-content')

    def _json(self, path, data):
        content = json.dumps(data, ensure_ascii=False, indent=2) + '\n'
        self._safe(content)
        with path.open('x', encoding='utf-8') as stream:
            stream.write(content)

    def chat(self, system, user, *, temperature=0.3, max_tokens=1024):
        # This logger accepts only the workflow privacy projection, never HTML,
        # input values, secret references or arbitrary task/planner metadata.
        validate_index(json.loads(user))
        self._safe(system)
        self._safe(user)
        self.calls += 1
        prefix = self.directory / ('call-' + str(self.calls).zfill(4))
        call_id = uuid.uuid4().hex
        started = time.time()
        tick = time.perf_counter()
        self._json(prefix.with_suffix('.request.json'), dict(
            call_id=call_id, timestamp=started, provider=os.getenv('LLM_PROVIDER', 'openai'),
            model=os.getenv('LLM_MODEL', 'provider-default'), prompt_version=PROMPT_VERSION,
            messages=[dict(role='system', content=system), dict(role='user', content=user)],
            temperature=temperature, max_tokens=max_tokens))
        try:
            text = self.backend.chat(system, user, temperature=temperature, max_tokens=max_tokens)
            if not isinstance(text, str):
                raise ValueError('invalid-backend-reply-type')
            self._safe(text)
            with prefix.with_suffix('.response.txt').open('x', encoding='utf-8', newline='') as stream:
                stream.write(text)
            self._json(prefix.with_suffix('.meta.json'), dict(
                call_id=call_id, status='returned', elapsed_seconds=time.perf_counter() - tick,
                response_characters=len(text), capture_level='shared-backend chat arguments and returned text',
                provider_response_id=None, token_usage=None))
            return text
        except Exception as exc:
            status = getattr(exc, 'status_code', None)
            self._json(prefix.with_suffix('.meta.json'), dict(
                call_id=call_id, status='failed', elapsed_seconds=time.perf_counter() - tick,
                error_type=type(exc).__name__, http_status=status if type(status) is int else None))
            raise
