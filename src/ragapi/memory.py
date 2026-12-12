"""Chat history in SQLite.

Adapted from invoice-hybrid-rag-mcp (commit 14cdbff, chat/memory.py, MIT).
Changed: a class with an explicit path instead of an env var read per call,
and caps: bytes per stored message, turns per session, number of sessions, and
stored bytes. The counts cannot bound the file on their own (1,000 sessions of
50 turns of 2,000-character messages is far more than the 64 MiB volume); the
byte cap does. Each message is cut to its own byte cap before it is stored, so
one turn always fits the total, and a session over the total loses only its own
oldest turns: the byte cap never drops the session it is saving.
Queries stay parameterised.
"""

import sqlite3
import threading
from contextlib import closing
from pathlib import Path

MAX_TURNS_PER_SESSION = 50
MAX_SESSIONS = 1000
# Message bytes kept across all sessions. The pod's /data volume is 64 MiB;
# the file holds this much text plus SQLite's page and index overhead, and a
# large delete briefly needs a rollback journal of up to the same size again.
MAX_STORED_BYTES = 16 * 1024 * 1024
# Bytes kept per message. The question is already bounded by the API (2,000
# characters); the answer is whatever the provider returned, so it is cut here.
MAX_MESSAGE_BYTES = 32 * 1024


def _cut(text: str, max_bytes: int) -> str:
    """The longest prefix of text that is at most max_bytes in UTF-8."""
    return text.encode("utf-8")[:max_bytes].decode("utf-8", errors="ignore")


class ChatMemory:
    def __init__(
        self,
        path: Path,
        max_turns: int = MAX_TURNS_PER_SESSION,
        max_sessions: int = MAX_SESSIONS,
        max_bytes: int = MAX_STORED_BYTES,
        max_message_bytes: int = MAX_MESSAGE_BYTES,
    ):
        self.path = path
        self.max_turns = max_turns
        self.max_sessions = max_sessions
        self.max_bytes = max_bytes
        # Half the total at most, so one question and answer always fit.
        self.max_message_bytes = min(max_message_bytes, max_bytes // 2)
        # One writer at a time inside this process; sqlite handles the file lock.
        self._lock = threading.Lock()
        with closing(self._connect()) as conn, conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS messages_session ON messages (session_id, id)")

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path, timeout=5)

    def get_history(self, session_id: str) -> list[dict]:
        """Every stored message for this session, oldest first."""
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT role, content FROM messages WHERE session_id = ? ORDER BY id ASC",
                (session_id,),
            ).fetchall()
        return [{"role": role, "content": content} for role, content in rows]

    def save_turn(self, session_id: str, message: str, answer: str) -> None:
        """Stores one turn (question and answer), each cut to the message byte
        cap, then applies the other caps, oldest first."""
        message = _cut(message, self.max_message_bytes)
        answer = _cut(answer, self.max_message_bytes)
        with self._lock, closing(self._connect()) as conn, conn:
            conn.executemany(
                "INSERT INTO messages (session_id, role, content) VALUES (?, ?, ?)",
                [(session_id, "user", message), (session_id, "assistant", answer)],
            )
            conn.execute(
                """DELETE FROM messages WHERE session_id = ? AND id NOT IN (
                       SELECT id FROM messages WHERE session_id = ? ORDER BY id DESC LIMIT ?)""",
                (session_id, session_id, 2 * self.max_turns),
            )
            conn.execute(
                """DELETE FROM messages WHERE session_id IN (
                       SELECT session_id FROM messages GROUP BY session_id
                       ORDER BY MAX(id) DESC LIMIT -1 OFFSET ?)""",
                (self.max_sessions,),
            )
            self._trim_session_to_byte_cap(conn, session_id)
            # Byte cap: keep whole sessions, newest first, while their running
            # total of UTF-8 bytes fits; the rest go. This session is the newest
            # and now fits on its own, so it is always kept.
            conn.execute(
                """DELETE FROM messages WHERE session_id IN (
                       SELECT session_id FROM (
                           SELECT session_id,
                                  SUM(SUM(LENGTH(CAST(content AS BLOB)))) OVER (ORDER BY MAX(id) DESC) AS running
                           FROM messages GROUP BY session_id)
                       WHERE running > ?)""",
                (self.max_bytes,),
            )

    def _trim_session_to_byte_cap(self, conn: sqlite3.Connection, session_id: str) -> None:
        """Drops this session's oldest whole turns until it fits the byte cap.
        The newest turn always fits (each message is at most half the cap)."""
        rows = conn.execute(
            "SELECT id, role, LENGTH(CAST(content AS BLOB)) FROM messages WHERE session_id = ? ORDER BY id DESC",
            (session_id,),
        ).fetchall()
        total = 0
        for i, (row_id, role, size) in enumerate(rows):
            total += size
            if total > self.max_bytes:
                # Newest first, a turn is (assistant, user): cutting at a user row
                # takes its answer, the row before it, too.
                cut_id = rows[i - 1][0] if role == "user" else row_id
                conn.execute("DELETE FROM messages WHERE session_id = ? AND id <= ?", (session_id, cut_id))
                return
