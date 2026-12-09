from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING
from uuid import uuid4
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from secrets import token_urlsafe

from app.schemas.sessions import SessionSchemaCheckResult
from app.services.errors import ServiceError

if TYPE_CHECKING:
    from fastapi.responses import Response

    from app.core.settings import Settings
    from app.repositories.sessions import SessionRepository


SESSION_COOKIE = 'chat_session_id'


def _hash_token(token: str) -> str:
    return sha256(token.encode('ascii')).hexdigest()


class WriteScope:
    def __init__(self, prefix: str) -> None:
        if not re.fullmatch(r'\[WRITE-SESSION-[0-9a-f]{12}\] ', prefix):
            raise ValueError('invalid write scope')
        self.prefix=prefix

    @classmethod
    def load(cls, path: str | Path) -> WriteScope:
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
        return cls(f'[WRITE-SESSION-{token}] ')


class SessionService:
    def __init__(self, repo: SessionRepository, settings: Settings) -> None:
        self.repo = repo
        self.settings = settings
        self.lock = Lock()
        self.schema_verified = False

    def check_schema(self) -> SessionSchemaCheckResult:
        with self.lock:
            self.repo.check_schema()
            self.schema_verified = True
            return SessionSchemaCheckResult(write_scope=self.repo.scope.prefix)

    def ensure_schema(self) -> None:
        with self.lock:
            if not self.schema_verified:
                self.repo.check_schema()
                self.schema_verified = True

    def create(self, response: Response, *, secure: bool = False) -> None:
        self.ensure_schema()

        token = token_urlsafe(32)
        ttl = timedelta(hours=24)  # 실제 세션 정책에 맞게 설정
        expires_at = datetime.now(UTC) + ttl

        self.repo.create(
            token_hash=_hash_token(token),
            expires_at=expires_at,
        )

        response.set_cookie(
            SESSION_COOKIE,
            token,
            max_age=int(ttl.total_seconds()),
            httponly=True,
            secure=secure,
            samesite='lax',
        )

        response.headers['Cache-Control'] = 'no-store'

    def get_active_token(self, cookies: Mapping[str, str]) -> str | None:
        token = cookies.get(SESSION_COOKIE)
        if token is not None and self.is_active(token):
            return token
        return None

    def is_active(self, token: str | None) -> bool:
        if token is None or re.fullmatch(r'[A-Za-z0-9_-]{43}', token) is None:
            return False
        self.ensure_schema()
        return self.repo.is_active(_hash_token(token))

    def revoke(self, token: str | None) -> None:
        if token is None or re.fullmatch(r'[A-Za-z0-9_-]{43}', token) is None:
            return
        self.ensure_schema()
        self.repo.revoke(_hash_token(token))
