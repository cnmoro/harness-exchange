import json
import sqlite3
from pathlib import Path
from unittest.mock import patch

import pytest

from harnessexchange.harness import get_harness
from harnessexchange.models import Message, Session


class TestCrossHarnessRoundTrip:
    def test_codex_to_opencode(self, tmp_path):
        codex_session = Session(
            id="cross-codex-to-oc",
            title="Cross Harness Test",
            cwd="/tmp/cross-test",
            created_at=1780000000000,
            updated_at=1780000001000,
        )
        messages = [
            Message(role="user", content="Hello from codex", timestamp=1780000000000),
            Message(role="assistant", content="Response from codex", timestamp=1780000000500),
        ]

        codex = get_harness("codex")
        opencode = get_harness("opencode")

        db_path = tmp_path / "opencode.db"
        _init_opencode_db(db_path)

        with (
            patch.object(codex.__class__, "session_dir", tmp_path / "codex_sessions"),
            patch("harnessexchange.harness.opencode.OPENCODE_DB", db_path),
        ):
            codex.write_session(codex_session, messages)
            codex_result = codex.read_session("cross-codex-to-oc")

            assert codex_result is not None
            _, codex_msgs = codex_result

            oc_id = opencode.write_session(codex_session, codex_msgs)
            opencode_result = opencode.read_session(oc_id)

        assert opencode_result is not None
        oc_session, oc_messages = opencode_result
        assert oc_session.id == oc_id
        assert oc_session.title == "Cross Harness Test"
        assert oc_session.cwd == "/tmp/cross-test"
        assert len(oc_messages) == 2
        assert oc_messages[0].content == "Hello from codex"
        assert oc_messages[0].role == "user"
        assert oc_messages[1].content == "Response from codex"
        assert oc_messages[1].role == "assistant"

    def test_opencode_to_claude(self, tmp_path):
        opencode = get_harness("opencode")
        claude = get_harness("claude")

        db_path = tmp_path / "opencode.db"
        _init_opencode_db(db_path)
        _seed_opencode_session(db_path)

        sess_dir = tmp_path / "claude_sessions"
        sess_dir.mkdir(parents=True)
        hist_file = tmp_path / "claude_history.jsonl"

        with (
            patch("harnessexchange.harness.opencode.OPENCODE_DB", db_path),
            patch.object(claude.__class__, "session_dir", sess_dir),
            patch("harnessexchange.harness.claude.CLAUDE_HISTORY_FILE", hist_file),
        ):
            result = opencode.read_session("ses_integration-1")
            assert result is not None
            session, messages = result

            claude.write_session(session, messages)
            claude_result = claude.read_session("ses_integration-1")

        assert claude_result is not None
        cl_session, cl_messages = claude_result
        assert cl_session.id == "ses_integration-1"
        assert "Hello integration" in cl_messages[0].content

    def test_claude_to_codex(self, tmp_path):
        claude = get_harness("claude")
        codex = get_harness("codex")

        sess_dir = tmp_path / "claude_sessions"
        sess_dir.mkdir(parents=True)
        hist_file = tmp_path / "claude_history.jsonl"

        sid = "claude-to-codex-1"
        (sess_dir / "9999999.json").write_text(json.dumps({
            "pid": 9999999,
            "sessionId": sid,
            "cwd": "/tmp/claude-test",
            "startedAt": 1780000000000,
            "procStart": "1000000",
            "version": "2.1.153",
            "peerProtocol": 1,
            "kind": "interactive",
            "entrypoint": "cli",
        }))
        hist_file.write_text("\n".join([
            json.dumps({"display": "Claude user message", "pastedContents": {}, "timestamp": 1780000000000, "project": "/tmp/claude-test", "sessionId": sid}),
            json.dumps({"display": "Claude assistant reply", "pastedContents": {}, "timestamp": 1780000000500, "project": "/tmp/claude-test", "sessionId": sid}),
        ]))

        codex_dir = tmp_path / "codex_sessions"

        with (
            patch.object(claude.__class__, "session_dir", sess_dir),
            patch("harnessexchange.harness.claude.CLAUDE_HISTORY_FILE", hist_file),
            patch.object(codex.__class__, "session_dir", codex_dir),
        ):
            result = claude.read_session(sid)
            assert result is not None
            session, messages = result

            codex.write_session(session, messages)
            codex_result = codex.read_session(sid)

        assert codex_result is not None
        cx_session, cx_messages = codex_result
        assert cx_session.id == sid
        assert len(cx_messages) == 2
        assert cx_messages[0].content == "Claude user message"

    def test_full_triangle(self, tmp_path):
        codex = get_harness("codex")
        claude = get_harness("claude")
        opencode = get_harness("opencode")

        original_session = Session(
            id="triangle-test-1",
            title="Triangle Test",
            cwd="/tmp/triangle",
            created_at=1780000000000,
            updated_at=1780000001000,
        )
        original_messages = [
            Message(role="user", content="Start", timestamp=1780000000000),
            Message(role="assistant", content="Middle", timestamp=1780000000500),
            Message(role="user", content="End", timestamp=1780000001000),
        ]

        codex_dir = tmp_path / "codex"
        claude_sess_dir = tmp_path / "claude_sessions"
        claude_hist_file = tmp_path / "claude_history.jsonl"
        opencode_db = tmp_path / "opencode.db"
        _init_opencode_db(opencode_db)

        with (
            patch.object(codex.__class__, "session_dir", codex_dir),
            patch.object(claude.__class__, "session_dir", claude_sess_dir),
            patch("harnessexchange.harness.claude.CLAUDE_HISTORY_FILE", claude_hist_file),
            patch("harnessexchange.harness.opencode.OPENCODE_DB", opencode_db),
        ):
            codex.write_session(original_session, original_messages)
            codex_result = codex.read_session("triangle-test-1")
            assert codex_result is not None
            _, codex_msgs = codex_result

            claude.write_session(original_session, codex_msgs)
            claude_result = claude.read_session("triangle-test-1")
            assert claude_result is not None
            _, claude_msgs = claude_result

            oc_id = opencode.write_session(original_session, claude_msgs)
            opencode_result = opencode.read_session(oc_id)
            assert opencode_result is not None
            _, opencode_msgs = opencode_result

            assert len(opencode_msgs) == 3
            assert [m.content for m in opencode_msgs] == ["Start", "Middle", "End"]


    def test_roles_survive_codex_to_claude(self, tmp_path):
        """Regression: Claude as a target must preserve assistant turns in a
        resumable transcript, not flatten everything into user prompt history."""
        codex = get_harness("codex")
        claude = get_harness("claude")

        session = Session(
            id="roles-codex-claude",
            title="Roles Test",
            cwd="/tmp/roles",
            created_at=1780000000000,
            updated_at=1780000001000,
        )
        messages = [
            Message(role="user", content="Question?", timestamp=1780000000000),
            Message(role="assistant", content="Answer.", timestamp=1780000000500),
            Message(role="user", content="Follow up", timestamp=1780000001000),
            Message(role="assistant", content="Reply.", timestamp=1780000001500),
        ]

        codex_dir = tmp_path / "codex"
        claude_sess = tmp_path / "claude_sessions"
        claude_sess.mkdir(parents=True)
        claude_hist = tmp_path / "claude_history.jsonl"

        with (
            patch.object(codex.__class__, "session_dir", codex_dir),
            patch.object(claude.__class__, "session_dir", claude_sess),
            patch("harnessexchange.harness.claude.CLAUDE_HISTORY_FILE", claude_hist),
        ):
            codex.write_session(session, messages)
            _, codex_msgs = codex.read_session("roles-codex-claude")
            claude.write_session(session, codex_msgs)
            result = claude.read_session("roles-codex-claude")

        assert result is not None
        _, claude_msgs = result
        assert [m.role for m in claude_msgs] == ["user", "assistant", "user", "assistant"]
        assert [m.content for m in claude_msgs] == ["Question?", "Answer.", "Follow up", "Reply."]

        # A resumable transcript with assistant turns must exist under projects/.
        transcripts = list((tmp_path / "projects").rglob("roles-codex-claude.jsonl"))
        assert transcripts, "no resumable transcript written for claude target"
        # Only the two user prompts belong in up-arrow history.
        hist = [l for l in claude_hist.read_text().splitlines() if l.strip()]
        assert len(hist) == 2


def _init_opencode_db(db_path: Path):
    conn = sqlite3.connect(str(db_path))
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS project (
            id TEXT PRIMARY KEY, worktree TEXT NOT NULL, vcs TEXT,
            name TEXT, icon_url TEXT, icon_color TEXT,
            time_created INTEGER NOT NULL, time_updated INTEGER NOT NULL,
            time_initialized INTEGER, sandboxes TEXT NOT NULL,
            commands TEXT, icon_url_override TEXT
        );
        CREATE TABLE IF NOT EXISTS session (
            id TEXT PRIMARY KEY, project_id TEXT NOT NULL, parent_id TEXT,
            slug TEXT NOT NULL, directory TEXT NOT NULL, title TEXT NOT NULL,
            version TEXT NOT NULL, share_url TEXT,
            summary_additions INTEGER, summary_deletions INTEGER,
            summary_files INTEGER, summary_diffs TEXT, revert TEXT, permission TEXT,
            time_created INTEGER NOT NULL,
            time_updated INTEGER NOT NULL, time_compacting INTEGER,
            time_archived INTEGER, workspace_id TEXT, path TEXT,
            agent TEXT, model TEXT,
            cost REAL DEFAULT 0, tokens_input INTEGER DEFAULT 0,
            tokens_output INTEGER DEFAULT 0, tokens_reasoning INTEGER DEFAULT 0,
            tokens_cache_read INTEGER DEFAULT 0, tokens_cache_write INTEGER DEFAULT 0,
            metadata TEXT
        );
        CREATE TABLE IF NOT EXISTS message (
            id TEXT PRIMARY KEY, session_id TEXT NOT NULL,
            time_created INTEGER NOT NULL, time_updated INTEGER NOT NULL,
            data TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS session_message (
            id TEXT PRIMARY KEY, session_id TEXT NOT NULL,
            type TEXT NOT NULL, time_created INTEGER NOT NULL,
            time_updated INTEGER NOT NULL, data TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS part (
            id TEXT PRIMARY KEY, message_id TEXT NOT NULL,
            session_id TEXT NOT NULL, time_created INTEGER NOT NULL,
            time_updated INTEGER NOT NULL, data TEXT NOT NULL
        );
    """)
    conn.commit()
    conn.close()


def _seed_opencode_session(db_path: Path):
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        """INSERT INTO session (id, project_id, slug, directory, title, version,
           time_created, time_updated, agent, model, cost,
           tokens_input, tokens_output, tokens_reasoning,
           tokens_cache_read, tokens_cache_write, metadata)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            "ses_integration-1", "proj-integration", "integration-test",
            "/tmp/integration", "Integration Test", "0.1.0",
            1780000000000, 1780000001000, "build",
            json.dumps({"id": "gpt-4", "providerID": "openai", "variant": "default"}),
            0, 0, 0, 0, 0, 0, "{}",
        ),
    )
    conn.execute(
        """INSERT INTO message (id, session_id, time_created, time_updated, data)
           VALUES (?, ?, ?, ?, ?)""",
        (
            "msg_int_1", "ses_integration-1", 1780000000000, 1780000000500,
            json.dumps({"role": "user", "time": {"created": 1780000000000}, "summary": {"diffs": [], "user": "Hello integration"}, "agent": "build", "model": {"id": "gpt-4"}}),
        ),
    )
    conn.commit()
    conn.close()
