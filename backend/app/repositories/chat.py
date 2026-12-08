"""Repository for Conversation, Message, and Citation persistence."""

from typing import Any
import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.models.chat import Citation, Conversation, Message
from app.models.organization import Organization, User


class ConversationRepository:
    """Manages persisted conversations, turns, and grounded citations."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def get_default_user(self) -> User:
        user = self.db.execute(
            select(User).where(User.username == "local-user")
        ).scalar_one_or_none()
        if user is not None:
            return user

        org = self.db.execute(
            select(Organization).where(Organization.slug == "local-workspace")
        ).scalar_one_or_none()
        if org is None:
            org = Organization(name="Local Workspace", slug="local-workspace")
            self.db.add(org)
            self.db.flush()

        user = User(
            organization_id=org.id,
            username="local-user",
            display_name="Local User",
            email="local@localhost",
            is_active=True,
        )
        self.db.add(user)
        self.db.commit()
        self.db.refresh(user)
        return user

    def create_conversation(
        self,
        *,
        user_id: uuid.UUID,
        title: str = "New Conversation",
        ai_mode: str = "local_only",
    ) -> Conversation:
        conv = Conversation(
            user_id=user_id,
            title=title[:255],
            ai_mode=ai_mode,
        )
        self.db.add(conv)
        self.db.commit()
        self.db.refresh(conv)
        return conv

    def get_by_id(self, conversation_id: uuid.UUID) -> Conversation | None:
        return self.db.execute(
            select(Conversation)
            .options(selectinload(Conversation.messages).selectinload(Message.citations))
            .where(Conversation.id == conversation_id)
        ).scalar_one_or_none()

    def list_conversations(
        self,
        *,
        user_id: uuid.UUID | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[int, list[Conversation]]:
        stmt = select(Conversation)
        count_stmt = select(func.count(Conversation.id))
        if user_id is not None:
            stmt = stmt.where(Conversation.user_id == user_id)
            count_stmt = count_stmt.where(Conversation.user_id == user_id)

        total = int(self.db.execute(count_stmt).scalar_one() or 0)
        items = list(
            self.db.execute(
                stmt.order_by(Conversation.updated_at.desc()).limit(limit).offset(offset)
            ).scalars().all()
        )
        return total, items

    def count_messages(self, conversation_id: uuid.UUID) -> int:
        count = self.db.execute(
            select(func.count(Message.id)).where(Message.conversation_id == conversation_id)
        ).scalar_one()
        return int(count or 0)

    def update_title(self, conv: Conversation, title: str) -> Conversation:
        conv.title = title.strip()[:255] or conv.title
        self.db.commit()
        self.db.refresh(conv)
        return conv

    def delete(self, conv: Conversation) -> None:
        self.db.delete(conv)
        self.db.commit()

    def add_message(
        self,
        *,
        conversation_id: uuid.UUID,
        role: str,
        content: str,
        provider_name: str | None = None,
        model_name: str | None = None,
        token_usage: dict[str, Any] | None = None,
        latency_ms: int | None = None,
    ) -> Message:
        msg = Message(
            conversation_id=conversation_id,
            role=role,
            content=content,
            provider_name=provider_name,
            model_name=model_name,
            token_usage=token_usage or {},
            latency_ms=latency_ms,
        )
        self.db.add(msg)
        self.db.commit()
        self.db.refresh(msg)
        return msg

    def add_citations(
        self,
        *,
        message_id: uuid.UUID,
        citations: list[dict[str, Any]],
    ) -> list[Citation]:
        created: list[Citation] = []
        for item in citations:
            row = Citation(
                message_id=message_id,
                document_id=item.get("document_id"),
                chunk_id=item.get("chunk_id"),
                file_name_snapshot=item["file_name_snapshot"],
                file_path_snapshot=item["file_path_snapshot"],
                page_number=item.get("page_number"),
                relevance_score=item.get("relevance_score"),
                excerpt=item["excerpt"],
            )
            self.db.add(row)
            created.append(row)
        self.db.commit()
        for row in created:
            self.db.refresh(row)
        return created

    def list_recent_messages(
        self,
        conversation_id: uuid.UUID,
        *,
        limit: int = 6,
        exclude_message_id: uuid.UUID | None = None,
    ) -> list[Message]:
        stmt = select(Message).where(Message.conversation_id == conversation_id)
        if exclude_message_id is not None:
            stmt = stmt.where(Message.id != exclude_message_id)
        rows = list(
            self.db.execute(
                stmt.order_by(Message.created_at.desc()).limit(limit)
            ).scalars().all()
        )
        rows.reverse()
        return rows
