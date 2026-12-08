from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, String, Uuid, text, Index
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class ClientSession(Base):
    __tablename__ = "client_sessions"
    __table_args__ = (
        CheckConstraint("expires_at > created_at", name="chk_client_sessions_expires_at"),
        CheckConstraint(
            "last_active_at >= created_at", name="chk_client_sessions_last_active_at"
        ),
        CheckConstraint("revoked_at >= created_at", name="chk_client_sessions_revoked_at"),
        Index("idx_client_sessions_expires_at", "expires_at")
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, server_default=text("gen_random_uuid()"), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"), nullable=False)
    last_active_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    session_metadata: Mapped[dict[str, object] | None] = mapped_column("metadata", JSONB(none_as_null=True), nullable=True)