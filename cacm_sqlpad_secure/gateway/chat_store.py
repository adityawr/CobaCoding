import os

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from threading import RLock
from uuid import uuid4

from copilot_client import CopilotConversationState


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(slots=True)
class ChatSession:
    session_id: str
    created_at: datetime
    last_activity_at: datetime
    copilot_state: CopilotConversationState | None = None
    turn_count: int = 0
    pending_insurance_parameters: dict[str, str] | None = None

    # Mencegah dua request bersamaan menggunakan conversation
    # Copilot yang sama.
    turn_lock: RLock = field(
        default_factory=RLock,
        repr=False,
    )

    def touch(self) -> None:
        self.last_activity_at = utc_now()


class ChatStore:
    def __init__(self) -> None:
        self._sessions: dict[str, ChatSession] = {}
        self._lock = RLock()

        self.ttl_seconds = int(
            os.getenv(
                "CHAT_SESSION_TTL_SECONDS",
                "1800",
            )
        )

    def _cleanup_expired_locked(self) -> None:
        cutoff = utc_now() - timedelta(
            seconds=self.ttl_seconds
        )

        expired_session_ids = [
            session_id
            for session_id, session
            in self._sessions.items()
            if session.last_activity_at < cutoff
        ]

        for session_id in expired_session_ids:
            self._sessions.pop(
                session_id,
                None,
            )

    def create(self) -> ChatSession:
        now = utc_now()

        session = ChatSession(
            session_id=f"chat_{uuid4().hex}",
            created_at=now,
            last_activity_at=now,
        )

        with self._lock:
            self._cleanup_expired_locked()
            self._sessions[session.session_id] = session

        return session

    def get(
        self,
        session_id: str,
    ) -> ChatSession | None:
        with self._lock:
            self._cleanup_expired_locked()

            session = self._sessions.get(
                session_id
            )

            if session is not None:
                session.touch()

            return session

    def reset(
        self,
        session_id: str,
    ) -> ChatSession | None:
        session = self.get(session_id)

        if session is None:
            return None

        with session.turn_lock:
            session.copilot_state = None
            session.pending_insurance_parameters = None
            session.turn_count = 0
            session.touch()

        return session

    def delete(
        self,
        session_id: str,
    ) -> bool:
        with self._lock:
            removed = self._sessions.pop(
                session_id,
                None,
            )

        return removed is not None

    def expires_at(
        self,
        session: ChatSession,
    ) -> datetime:
        return session.last_activity_at + timedelta(
            seconds=self.ttl_seconds
        )

    def public_status(
        self,
        session: ChatSession,
    ) -> dict[str, object]:
        return {
            "session_id": session.session_id,
            "status": "ACTIVE",
            "turn_count": session.turn_count,
            "has_copilot_conversation": (
                session.copilot_state is not None
            ),
            "created_at": (
                session.created_at.isoformat()
            ),
            "last_activity_at": (
                session.last_activity_at.isoformat()
            ),
            "expires_at": (
                self.expires_at(session).isoformat()
            ),
        }


CHAT_STORE = ChatStore()
