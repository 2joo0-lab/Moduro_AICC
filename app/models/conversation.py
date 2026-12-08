from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, Uuid, text, VARCHAR, Text, ForeignKey, Index
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Conversation(Base):
    __tablename__ = "conversations"
    __table_args__ = (
        CheckConstraint("channel IN ('TEXT', 'VOICE', 'PHONE')", name="chk_conversations_channel"),
        CheckConstraint("status IN ('ACTIVE', 'WAITING', 'TRANSFERRED', 'COMPLETED', 'ABANDONED', 'FAILED')", name="chk_conversations_status"),
        CheckConstraint("ended_at >= created_at", name="chk_conversations_ended_at"),
        CheckConstraint("deleted_at >= created_at", name="chk_conversations_deleted_at"),
        Index("idx_conversations_client_session", "client_session_id", text("created_at DESC"))
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, server_default=text("gen_random_uuid()"))
    client_session_id: Mapped[UUID] = mapped_column(ForeignKey("client_sessions.id", ondelete="RESTRICT"), nullable=False)
    title: Mapped[str] = mapped_column(VARCHAR(255), nullable=False)
    channel: Mapped[str] = mapped_column(VARCHAR(20), nullable=False, server_default='TEXT')
    status: Mapped[str] = mapped_column(VARCHAR(20), nullable=False, server_default='ACTIVE')
    summary: Mapped[str] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"), nullable=False)
    ended_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=True)
    deleted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=True)
    session_metadata: Mapped[dict[str, object] | None] = mapped_column("metadata", JSONB(none_as_null=True), nullable=True)