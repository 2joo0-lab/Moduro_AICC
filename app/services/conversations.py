from __future__ import annotations

import re
from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING
from uuid import uuid4

from app.services.errors import ServiceError
from app.services.sessions import _hash_token

if TYPE_CHECKING:
    from app.core.settings import Settings
    from app.repositories.conversations import ConversationRepository
    from app.schemas.conversations import ConversationListResponse, ConversationListItem


class WriteScope:
    def __init__(self, prefix):
        if not re.fullmatch(r'\[WRITE-CONVERSATION-[0-9a-f]{12}\] ', prefix):
            raise ValueError('invalid write scope')
        self.prefix=prefix

    @classmethod
    def load(cls, path):
        path=Path(path)
        path.parent.mkdir(parents=True,exist_ok=True)
        try:
            with path.open('x',encoding='utf-8') as f:
                f.write(uuid4().hex[:12])
        except FileExistsError:
            pass
        token=path.read_text(encoding='utf-8').strip()
        if not re.fullmatch(r'[0-9a-f]{12}',token):
            raise ServiceError('CONFIG_INVALID','write_scope_file')
        return cls(f'[WRITE-CONVERSATION-{token}] ')


class ConversationService:
    """Pass session hashes to repository operations scoped to the active owner."""
    def __init__(self, repo: ConversationRepository, settings: Settings) -> None:
        self.repo = repo
        self.settings = settings
        self.lock = Lock()
        self.schema_verified = False

    def check_schema(self):
        with self.lock:
            result = self.repo.check_schema()
            self.schema_verified = True

            return {
                **(result or {}),
                'write_scope': self.repo.scope.prefix
            }

    def ensure_schema(self):
        with self.lock:
            if not self.schema_verified:
                self.repo.check_schema()
                self.schema_verified = True

    def create(self, token: str) -> ConversationListItem | None:
        self.ensure_schema()
        return self.repo.create(_hash_token(token))

    def list(self, token: str, *, limit: int, offset: int) -> ConversationListResponse:
        self.ensure_schema()
        return self.repo.list_conversations(token_hash=_hash_token(token), limit=limit, offset=offset)

    def get(self, token: str, conversation_id: str) -> ConversationListItem | None:
        self.ensure_schema()
        return self.repo.get(token_hash=_hash_token(token), conversation_id=conversation_id)

    def update_title(
        self, token: str, conversation_id: str, title: str
    ) -> ConversationListItem | None:
        self.ensure_schema()
        return self.repo.update_title(
            token_hash=_hash_token(token), conversation_id=conversation_id, title=title,
        )

    def soft_delete(self, token: str, conversation_id: str) -> bool:
        self.ensure_schema()
        return self.repo.soft_delete(token_hash=_hash_token(token), conversation_id=conversation_id)


    def close(self, token: str, conversation_id: str) -> bool:
        self.ensure_schema()
        return self.repo.close(token_hash=_hash_token(token), conversation_id=conversation_id)
