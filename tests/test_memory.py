"""Ported in part from invoice-hybrid-rag-mcp tests/test_memory.py (commit 14cdbff), plus the caps."""

import sqlite3

from ragapi.memory import MAX_MESSAGE_BYTES, MAX_SESSIONS, MAX_STORED_BYTES, MAX_TURNS_PER_SESSION, ChatMemory


def test_history_round_trip_oldest_first_and_per_session(tmp_path):
    memory = ChatMemory(tmp_path / "chat.db")
    memory.save_turn("s1", "What was on INV-70481?", "Safety helmets and first aid kits.")
    memory.save_turn("s2", "unrelated", "ok")
    assert memory.get_history("s1") == [
        {"role": "user", "content": "What was on INV-70481?"},
        {"role": "assistant", "content": "Safety helmets and first aid kits."},
    ]
    assert len(memory.get_history("s2")) == 2
    assert memory.get_history("unknown") == []


def test_default_caps_match_the_plan():
    assert (MAX_TURNS_PER_SESSION, MAX_SESSIONS, MAX_STORED_BYTES) == (50, 1000, 16 * 1024 * 1024)


def test_turn_cap_drops_the_oldest_turns(tmp_path):
    memory = ChatMemory(tmp_path / "chat.db", max_turns=3)
    for i in range(5):
        memory.save_turn("s1", f"q{i}", f"a{i}")
    history = memory.get_history("s1")
    assert [m["content"] for m in history] == ["q2", "a2", "q3", "a3", "q4", "a4"]


def test_session_cap_drops_the_least_recently_used_session(tmp_path):
    memory = ChatMemory(tmp_path / "chat.db", max_sessions=2)
    memory.save_turn("old", "q", "a")
    memory.save_turn("mid", "q", "a")
    memory.save_turn("old", "q again", "a")  # "old" is now the most recent
    memory.save_turn("new", "q", "a")
    assert memory.get_history("mid") == []
    assert memory.get_history("old") and memory.get_history("new")


def test_byte_cap_drops_the_least_recently_used_sessions(tmp_path):
    memory = ChatMemory(tmp_path / "chat.db", max_bytes=1000)
    for name in ("a", "b", "c"):
        memory.save_turn(name, "q" * 200, "x" * 200)  # 400 bytes per session
    # a + b + c = 1,200 bytes: "a", the least recently used, is dropped whole.
    assert memory.get_history("a") == []
    assert memory.get_history("b") and memory.get_history("c")


def test_byte_cap_counts_utf8_bytes_not_characters(tmp_path):
    memory = ChatMemory(tmp_path / "chat.db", max_bytes=1000)
    memory.save_turn("a", "\u20ac" * 100, "")  # 100 characters, 300 bytes
    memory.save_turn("b", "\u20ac" * 100, "")
    memory.save_turn("c", "\u20ac" * 100, "")
    memory.save_turn("d", "\u20ac" * 100, "")
    assert memory.get_history("a") == []
    assert all(memory.get_history(s) for s in ("b", "c", "d"))


def test_a_long_answer_is_cut_to_the_message_byte_cap(tmp_path):
    memory = ChatMemory(tmp_path / "chat.db")
    memory.save_turn("s1", "q", "\u20ac" * MAX_MESSAGE_BYTES)  # 3 bytes a character
    answer = memory.get_history("s1")[1]["content"]
    # Cut on a character boundary, never past the cap.
    assert answer == "\u20ac" * (MAX_MESSAGE_BYTES // 3)
    assert MAX_TURNS_PER_SESSION * 2 * MAX_MESSAGE_BYTES <= MAX_STORED_BYTES


def test_an_answer_larger_than_the_byte_cap_does_not_wipe_every_session(tmp_path):
    """Before the message cap, this answer alone was over the total, so the
    byte cap deleted every session, the one being saved included."""
    memory = ChatMemory(tmp_path / "chat.db", max_bytes=1000)
    memory.save_turn("other", "q", "a")
    memory.save_turn("s1", "q", "x" * 5000)
    assert memory.get_history("s1") == [
        {"role": "user", "content": "q"},
        {"role": "assistant", "content": "x" * 500},
    ]
    assert memory.get_history("other")


def test_a_session_over_the_byte_cap_loses_only_its_own_oldest_turns(tmp_path):
    memory = ChatMemory(tmp_path / "chat.db", max_bytes=1000)
    memory.save_turn("other", "q", "a")
    for i in range(3):
        memory.save_turn("big", f"{i}" * 200, "x" * 200)  # 400 bytes a turn
    # "big" is 1,200 bytes on its own: its oldest whole turn goes, nothing else.
    assert [m["content"][0] for m in memory.get_history("big")] == ["1", "x", "2", "x"]
    assert memory.get_history("other")


def test_trimming_a_session_keeps_whole_turns(tmp_path):
    memory = ChatMemory(tmp_path / "chat.db", max_bytes=1000)
    memory.save_turn("s1", "q" * 100, "a" * 400)
    memory.save_turn("s1", "q" * 400, "a" * 100)
    # 1,000 bytes exactly: both turns fit.
    assert len(memory.get_history("s1")) == 4
    memory.save_turn("s1", "q", "a" * 98)
    # Newest first, the running total crosses the cap at the first turn's
    # question; its answer goes with it, so no half turn is left.
    assert [m["role"] for m in memory.get_history("s1")] == ["user", "assistant", "user", "assistant"]
    assert memory.get_history("s1")[0]["content"] == "q" * 400


def test_default_caps_keep_the_file_far_below_the_volume(tmp_path):
    """The case the count caps alone allowed: many sessions of maximum-size
    messages. Scaled down by 64 (cap and volume both), it must stay bounded."""
    max_bytes = MAX_STORED_BYTES // 64
    volume = 64 * 1024 * 1024 // 64
    memory = ChatMemory(tmp_path / "chat.db", max_bytes=max_bytes)
    message = "\U0001f600" * 2000  # the API's longest message, 4 bytes a character
    for i in range(200):
        memory.save_turn(f"s{i}", message, "answer")
    with sqlite3.connect(tmp_path / "chat.db") as conn:
        stored = conn.execute("SELECT SUM(LENGTH(CAST(content AS BLOB))) FROM messages").fetchone()[0]
    assert stored <= max_bytes
    assert (tmp_path / "chat.db").stat().st_size < volume / 2
    assert memory.get_history("s199")


def test_values_are_stored_as_data_not_sql(tmp_path):
    memory = ChatMemory(tmp_path / "chat.db")
    nasty = "x'); DROP TABLE messages; --"
    memory.save_turn(nasty, nasty, nasty)
    assert memory.get_history(nasty)[0]["content"] == nasty
    with sqlite3.connect(tmp_path / "chat.db") as conn:
        assert conn.execute("SELECT COUNT(*) FROM messages").fetchone() == (2,)
