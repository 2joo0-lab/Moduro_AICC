from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, UniqueConstraint, DateTime, String, Uuid, text, VARCHAR, Text, ForeignKey, BigInteger, Index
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


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (
        UniqueConstraint("conversation_id, sequence_no", name="uq_messages_conversation_sequence"),
        CheckConstraint("role IN ('USER', 'ASSISTANT', 'SYSTEM', 'TOOL', 'AGENT')", name="chk_messages_role"),
        CheckConstraint("modality IN ('TEXT', 'VOICE', 'MULTIMODAL')", name="chk_messages_modality"),
        CheckConstraint("status IN ('PENDING', 'PROCESSING', 'COMPLETED', 'FAILED', 'CANCELLED')", name="chk_messages_status"),
        CheckConstraint("sequence_no >= 0", name="chk_messages_sequence_no"),
        CheckConstraint("parent_message_id <> id", name="chk_messages_parent"),
        CheckConstraint("deleted_at >= created_at", name="chk_messages_deleted_at"),
        Index("idx_messages_parent", "parent_message_id")
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, server_default=text("gen_random_uuid()"))
    conversation_id: Mapped[UUID] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False)
    parent_message_id: Mapped[UUID] = mapped_column(ForeignKey("messages.id", ondelete="SET NULL"))
    role: Mapped[str] = mapped_column(VARCHAR(20), nullable=False)
    modality: Mapped[str] = mapped_column(VARCHAR(20), nullable=False, server_default='TEXT')
    content: Mapped[str] = mapped_column(Text, nullable=True)
    sequence_no: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"), nullable=False)
    deleted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=True)
    session_metadata: Mapped[dict[str, object] | None] = mapped_column("metadata", JSONB(none_as_null=True), nullable=True)