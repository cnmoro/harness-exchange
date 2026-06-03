import json
import sqlite3
from pathlib import Path
from unittest.mock import patch

import pytest

from harnessexchange.harness.opencode import OpenCodeHarness, _make_slug, _extract_message_text
from harnessexchange.models import Session, Message


class TestOpenCodeHarness:
    def test_list_sessions_empty(self, tmp_path):
        db = tmp_path / "opencode.db"
        harness = OpenCodeHarness()
        with patch.object(OpenCodeHarness, "session_dir", tmp_path):
            with patch("harnessexchange.harness.opencode.OPENCODE_DB", db):
                sessions = harness.list_sessions()
        assert sessions == []

    def test_list_sessions_missing_db(self, tmp_path):
        harness = OpenCodeHarness()
        db_path = tmp_path / "nonexistent" / "opencode.db"
        with patch("harnessexchange.harness.opencode.OPENCODE_DB", db_path):
            sessions = harness.list_sessions()
        assert sessions == []

    def test_list_sessions_with_data(self, opencode_db_path):
        conn = sqlite3.connect(str(opencode_db_path))
        conn.execute(
            """INSERT INTO session (id, project_id, slug, directory, title, version,
               time_created, time_updated, agent, model, cost,
               tokens_input, tokens_output, tokens_reasoning,
               tokens_cache_read, tokens_cache_write, metadata)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                "ses_test-1",
                "proj-1",
                "test-session",
                "/home/user/project",
                "Test Session",
                "0.1.0",
                1780000000000,
                1780000001000,
                "build",
                json.dumps({"id": "gpt-4", "providerID": "openai", "variant": "default"}),
                0, 0, 0, 0, 0, 0, "{}",
            ),
        )
        conn.execute(
            """INSERT INTO message (id, session_id, time_created, time_updated, data)
               VALUES (?, ?, ?, ?, ?)""",
            (
                "msg_1",
                "ses_test-1",
                1780000000000,
                1780000000500,
                json.dumps({
                    "role": "user",
                    "time": {"created": 1780000000000},
                    "summary": {"diffs": [], "user": "Hello from user"},
                    "agent": "build",
                    "model": {"id": "gpt-4", "providerID": "openai", "variant": "default"},
                }),
            ),
        )
        conn.execute(
            """INSERT INTO message (id, session_id, time_created, time_updated, data)
               VALUES (?, ?, ?, ?, ?)""",
            (
                "msg_2",
                "ses_test-1",
                1780000000500,
                1780000001000,
                json.dumps({
                    "role": "assistant",
                    "time": {"created": 1780000000500, "completed": 1780000001000},
                    "summary": {"diffs": [], "assistant": "Sure, I can help!"},
                    "agent": "build",
                    "model": {"id": "gpt-4", "providerID": "openai", "variant": "default"},
                }),
            ),
        )
        conn.execute(
            """INSERT INTO message (id, session_id, time_created, time_updated, data)
               VALUES (?, ?, ?, ?, ?)""",
            (
                "msg_3",
                "ses_test-1",
                1780000001000,
                1780000001500,
                json.dumps({
                    "role": "user",
                    "time": {"created": 1780000001000},
                    "summary": {"diffs": [], "user": "Second user message"},
                    "agent": "build",
                    "model": {"id": "gpt-4", "providerID": "openai", "variant": "default"},
                }),
            ),
        )
        conn.commit()
        conn.close()

        harness = OpenCodeHarness()
        with patch("harnessexchange.harness.opencode.OPENCODE_DB", opencode_db_path):
            sessions = harness.list_sessions(limit=15)

        assert len(sessions) == 1
        s = sessions[0]
        assert s.id == "ses_test-1"
        assert s.title == "Test Session"
        assert s.cwd == "/home/user/project"
        assert s.agent == "build"
        assert s.model == "gpt-4"
        assert "Hello from user" in s.first_message_preview
        assert "Second user message" in s.last_message_preview

    def test_read_session(self, opencode_db_path):
        conn = sqlite3.connect(str(opencode_db_path))
        conn.execute(
            """INSERT INTO session (id, project_id, slug, directory, title, version,
               time_created, time_updated, agent, model, cost,
               tokens_input, tokens_output, tokens_reasoning,
               tokens_cache_read, tokens_cache_write, metadata)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                "ses_read-1",
                "proj-read",
                "read-session",
                "/home/user/project",
                "Read Session",
                "0.1.0",
                1780000000000,
                1780000001000,
                "build",
                json.dumps({"id": "claude-4", "providerID": "anthropic", "variant": "default"}),
                0, 0, 0, 0, 0, 0, "{}",
            ),
        )
        conn.execute(
            """INSERT INTO message (id, session_id, time_created, time_updated, data)
               VALUES (?, ?, ?, ?, ?)""",
            (
                "msg_r1",
                "ses_read-1",
                1780000000000,
                1780000000500,
                json.dumps({
                    "role": "user",
                    "time": {"created": 1780000000000},
                    "content": "Hello",
                    "agent": "build",
                }),
            ),
        )
        conn.commit()
        conn.close()

        harness = OpenCodeHarness()
        with patch("harnessexchange.harness.opencode.OPENCODE_DB", opencode_db_path):
            result = harness.read_session("ses_read-1")

        assert result is not None
        session, messages = result
        assert session.id == "ses_read-1"
        assert session.model == "claude-4"
        assert len(messages) == 1
        assert messages[0].content == "Hello"
        assert messages[0].role == "user"

    def test_read_session_not_found(self, opencode_db_path):
        harness = OpenCodeHarness()
        with patch("harnessexchange.harness.opencode.OPENCODE_DB", opencode_db_path):
            result = harness.read_session("nonexistent")
        assert result is None

    def test_write_session(self, opencode_db_path):
        harness = OpenCodeHarness()
        session = Session(
            id="ses_write-1",
            title="Written Session",
            cwd="/home/user/written",
            created_at=1780000000000,
            updated_at=1780000001000,
            project="proj-written",
            agent="build",
            model="gpt-4",
        )
        messages = [
            Message(role="user", content="Hello write", timestamp=1780000000000),
            Message(role="assistant", content="Written reply", timestamp=1780000000500),
        ]

        with patch("harnessexchange.harness.opencode.OPENCODE_DB", opencode_db_path):
            result_id = harness.write_session(session, messages)

        assert result_id.startswith("ses_")
        assert len(result_id) == 30

        conn = sqlite3.connect(str(opencode_db_path))
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT id, title, directory, agent, model FROM session WHERE id = ?", (result_id,)).fetchone()
        assert row is not None
        assert row["title"] == "Written Session"
        assert row["directory"] == "/home/user/written"
        assert row["agent"] == "build"

        msg_rows = conn.execute("SELECT id, data FROM message WHERE session_id = ? ORDER BY time_created", (result_id,)).fetchall()
        assert len(msg_rows) == 2
        data1 = json.loads(msg_rows[0]["data"])
        assert data1["role"] == "user"
        data2 = json.loads(msg_rows[1]["data"])
        assert data2["role"] == "assistant"

        part_rows = conn.execute(
            "SELECT data FROM part WHERE message_id = ? AND json_extract(data, '$.type') = 'text'",
            (msg_rows[0]["id"],),
        ).fetchall()
        assert len(part_rows) >= 1
        pdata = json.loads(part_rows[0]["data"])
        assert pdata["text"] == "Hello write"

        part_rows2 = conn.execute(
            "SELECT data FROM part WHERE message_id = ? AND json_extract(data, '$.type') = 'text'",
            (msg_rows[1]["id"],),
        ).fetchall()
        assert len(part_rows2) >= 1
        pdata2 = json.loads(part_rows2[0]["data"])
        assert pdata2["text"] == "Written reply"

        metadata_row = conn.execute("SELECT metadata FROM session WHERE id = ?", (result_id,)).fetchone()
        metadata = json.loads(metadata_row["metadata"])
        assert metadata.get("source_id") == "ses_write-1"
        conn.close()

    def test_write_then_read_roundtrip(self, opencode_db_path):
        harness = OpenCodeHarness()
        session = Session(
            id="ses_round-1",
            title="Round Trip",
            cwd="/tmp/test",
            created_at=1780000000000,
            updated_at=1780000001000,
        )
        messages = [
            Message(role="user", content="User msg", timestamp=1780000000000),
            Message(role="assistant", content="Assistant msg", timestamp=1780000000500),
        ]

        with patch("harnessexchange.harness.opencode.OPENCODE_DB", opencode_db_path):
            oc_id = harness.write_session(session, messages)
            result = harness.read_session(oc_id)

        assert result is not None
        read_session, read_messages = result
        assert read_session.id == oc_id
        assert len(read_messages) == 2
        assert read_messages[0].content == "User msg"
        assert read_messages[1].content == "Assistant msg"

    def test_name_property(self):
        assert OpenCodeHarness().name == "opencode"

    def test_session_dir_property(self):
        harness = OpenCodeHarness()
        assert str(harness.session_dir).endswith("opencode")


class TestOpenCodeHelpers:
    def test_make_slug(self):
        assert _make_slug("Hello World") == "hello-world"
        assert _make_slug("Test: Session 123!") == "test-session-123"
        assert _make_slug("/path/to/something") == "path-to-something"
        assert _make_slug("   Lots   of   spaces   ") == "lots-of-spaces"

    def test_extract_message_text_summary_user(self):
        data = {"role": "user", "summary": {"user": "Hello"}}
        assert _extract_message_text(data) == "Hello"

    def test_extract_message_text_summary_assistant(self):
        data = {"role": "assistant", "summary": {"assistant": "Reply"}}
        assert _extract_message_text(data) == "Reply"

    def test_extract_message_text_content_string(self):
        data = {"role": "user", "content": "Direct content"}
        assert _extract_message_text(data) == "Direct content"

    def test_extract_message_text_content_list(self):
        data = {"role": "user", "content": [{"type": "text", "text": "Block 1"}, {"type": "text", "text": "Block 2"}]}
        assert _extract_message_text(data) == "Block 1\nBlock 2"

    def test_extract_message_text_error(self):
        data = {"role": "assistant", "error": {"data": {"message": "Something went wrong"}}}
        result = _extract_message_text(data)
        assert "Something went wrong" in result

    def test_extract_message_text_error_no_data(self):
        data = {"role": "assistant", "error": {"message": "Direct error"}}
        result = _extract_message_text(data)
        assert result == ""

    def test_extract_message_text_string_content(self):
        data = {"role": "user", "content": "plain string"}
        result = _extract_message_text(data)
        assert result == "plain string"

    def test_extract_message_text_empty(self):
        assert _extract_message_text({"role": "user"}) == ""
