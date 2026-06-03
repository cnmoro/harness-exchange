import json
from pathlib import Path
from unittest.mock import patch

import pytest

from harnessexchange.harness.claude import ClaudeHarness, _load_history
from harnessexchange.models import Session, Message


class TestClaudeHarness:
    def test_list_sessions_empty(self, tmp_path):
        harness = ClaudeHarness()
        with (
            patch.object(ClaudeHarness, "session_dir", tmp_path / "sessions"),
            patch("harnessexchange.harness.claude.CLAUDE_HISTORY_FILE", tmp_path / "history.jsonl"),
        ):
            sessions = harness.list_sessions()
        assert sessions == []

    def test_list_sessions_with_files(self, tmp_path, claude_session_json, claude_history_jsonl):
        sess_dir = tmp_path / "sessions"
        sess_dir.mkdir(parents=True)
        hist_file = tmp_path / "history.jsonl"

        (sess_dir / "1234567.json").write_text(claude_session_json)
        hist_file.write_text(claude_history_jsonl)

        harness = ClaudeHarness()
        with (
            patch.object(ClaudeHarness, "session_dir", sess_dir),
            patch("harnessexchange.harness.claude.CLAUDE_HISTORY_FILE", hist_file),
        ):
            sessions = harness.list_sessions(limit=15)

        assert len(sessions) >= 1
        s = next((s for s in sessions if s.id == "claude-session-abc"), None)
        assert s is not None, f"Session not found in {[s.id for s in sessions]}"
        assert s.cwd == "/home/user/project"
        assert "Hello, can you help me?" in s.first_message_preview
        assert "Create a Python script" in s.last_message_preview

    def test_read_session(self, tmp_path, claude_session_json, claude_history_jsonl):
        sess_dir = tmp_path / "sessions"
        sess_dir.mkdir(parents=True)
        hist_file = tmp_path / "history.jsonl"

        (sess_dir / "1234567.json").write_text(claude_session_json)
        hist_file.write_text(claude_history_jsonl)

        harness = ClaudeHarness()
        with (
            patch.object(ClaudeHarness, "session_dir", sess_dir),
            patch("harnessexchange.harness.claude.CLAUDE_HISTORY_FILE", hist_file),
        ):
            result = harness.read_session("claude-session-abc")

        assert result is not None
        session, messages = result
        assert session.id == "claude-session-abc"
        assert session.cwd == "/home/user/project"
        assert len(messages) == 2
        assert messages[0].content == "Hello, can you help me?"
        assert messages[0].role == "user"
        assert messages[1].content == "Create a Python script"
        assert messages[1].role == "user"

    def test_read_session_from_history_only(self, tmp_path, claude_history_jsonl):
        sess_dir = tmp_path / "sessions"
        sess_dir.mkdir(parents=True)
        hist_file = tmp_path / "history.jsonl"
        hist_file.write_text(claude_history_jsonl)

        harness = ClaudeHarness()
        with (
            patch.object(ClaudeHarness, "session_dir", sess_dir),
            patch("harnessexchange.harness.claude.CLAUDE_HISTORY_FILE", hist_file),
        ):
            result = harness.read_session("claude-session-abc")

        assert result is not None
        session, messages = result
        assert session.id == "claude-session-abc"
        assert len(messages) == 2

    def test_read_session_not_found(self, tmp_path):
        harness = ClaudeHarness()
        with (
            patch.object(ClaudeHarness, "session_dir", tmp_path / "sessions"),
            patch("harnessexchange.harness.claude.CLAUDE_HISTORY_FILE", tmp_path / "history.jsonl"),
        ):
            result = harness.read_session("nonexistent")
        assert result is None

    def test_write_session(self, tmp_path):
        sess_dir = tmp_path / "sessions"
        sess_dir.mkdir(parents=True)
        hist_file = tmp_path / "history.jsonl"

        harness = ClaudeHarness()
        session = Session(
            id="written-claude-session-1",
            title="Written Claude Session",
            cwd="/home/user/project",
            created_at=1780000000000,
            updated_at=1780000001000,
        )
        messages = [
            Message(role="user", content="User message", timestamp=1780000000000),
            Message(role="assistant", content="Assistant reply", timestamp=1780000000500),
        ]

        with (
            patch.object(ClaudeHarness, "session_dir", sess_dir),
            patch("harnessexchange.harness.claude.CLAUDE_HISTORY_FILE", hist_file),
        ):
            result_path = harness.write_session(session, messages)

        assert sess_dir.joinpath(result_path).exists() or Path(result_path).exists()
        assert hist_file.exists()

        # Only user prompts belong in the up-arrow history file.
        with open(hist_file) as f:
            history_lines = [l for l in f.readlines() if l.strip()]
        assert len(history_lines) == 1
        entry = json.loads(history_lines[0])
        assert entry["display"] == "User message"
        assert entry["sessionId"] == "written-claude-session-1"

        # A resumable transcript with both roles must be written to projects/.
        conv = tmp_path / "projects" / "-home-user-project" / "written-claude-session-1.jsonl"
        assert conv.exists(), f"expected transcript at {conv}"
        entries = [json.loads(l) for l in conv.read_text().splitlines() if l.strip()]
        assert [e["type"] for e in entries] == ["user", "assistant"]
        assert entries[0]["message"]["content"] == "User message"
        assert entries[1]["message"]["content"][-1]["text"] == "Assistant reply"
        # parentUuid chain links the assistant turn to the user turn.
        assert entries[1]["parentUuid"] == entries[0]["uuid"]

    def test_write_then_read_roundtrip(self, tmp_path):
        sess_dir = tmp_path / "sessions"
        sess_dir.mkdir(parents=True)
        hist_file = tmp_path / "history.jsonl"

        harness = ClaudeHarness()
        session = Session(
            id="roundtrip-claude-1",
            title="Round Trip",
            cwd="/tmp/test",
            created_at=1780000000000,
            updated_at=1780000001000,
        )
        messages = [
            Message(role="user", content="Hello", timestamp=1780000000000),
            Message(role="assistant", content="Hi", timestamp=1780000000500),
        ]

        with (
            patch.object(ClaudeHarness, "session_dir", sess_dir),
            patch("harnessexchange.harness.claude.CLAUDE_HISTORY_FILE", hist_file),
        ):
            harness.write_session(session, messages)
            result = harness.read_session("roundtrip-claude-1")

        assert result is not None
        read_session, read_messages = result
        assert read_session.id == "roundtrip-claude-1"
        assert len(read_messages) == 2

    def test_list_sessions_limit(self, tmp_path):
        sess_dir = tmp_path / "sessions"
        sess_dir.mkdir(parents=True)
        hist_file = tmp_path / "history.jsonl"

        history_lines = []
        for i in range(5):
            sid = f"session-limit-{i}"
            history_lines.append(json.dumps({
                "display": f"Message {i}",
                "pastedContents": {},
                "timestamp": 1780000000000 + i * 1000,
                "project": f"/project/{i}",
                "sessionId": sid,
            }))
        hist_file.write_text("\n".join(history_lines))

        harness = ClaudeHarness()
        with (
            patch.object(ClaudeHarness, "session_dir", sess_dir),
            patch("harnessexchange.harness.claude.CLAUDE_HISTORY_FILE", hist_file),
        ):
            sessions = harness.list_sessions(limit=3)
        assert len(sessions) == 3

    def test_session_with_pasted_contents(self, tmp_path):
        sess_dir = tmp_path / "sessions"
        sess_dir.mkdir(parents=True)
        hist_file = tmp_path / "history.jsonl"

        sid = "pasted-session-1"
        entry = {
            "display": "Check this code:",
            "pastedContents": {
                "1": {"id": 1, "type": "text", "content": "print('hello')"},
            },
            "timestamp": 1780000000000,
            "project": "/project",
            "sessionId": sid,
        }
        hist_file.write_text(json.dumps(entry) + "\n")

        harness = ClaudeHarness()
        with (
            patch.object(ClaudeHarness, "session_dir", sess_dir),
            patch("harnessexchange.harness.claude.CLAUDE_HISTORY_FILE", hist_file),
        ):
            result = harness.read_session(sid)

        assert result is not None
        _, messages = result
        assert len(messages) == 1
        assert "print('hello')" in messages[0].content

    def test_reads_project_transcript_with_roles(self, tmp_path, claude_project_jsonl):
        sess_dir = tmp_path / "sessions"
        sess_dir.mkdir(parents=True)
        proj_dir = tmp_path / "projects" / "-home-user-proj"
        proj_dir.mkdir(parents=True)
        (proj_dir / "claude-proj-1.jsonl").write_text(claude_project_jsonl)

        harness = ClaudeHarness()
        with (
            patch.object(ClaudeHarness, "session_dir", sess_dir),
            patch("harnessexchange.harness.claude.CLAUDE_HISTORY_FILE", tmp_path / "history.jsonl"),
        ):
            result = harness.read_session("claude-proj-1")

        assert result is not None
        _, messages = result
        # tool_result-only user turn carries no text -> empty, but roles survive
        assert messages[0].role == "user"
        assert messages[0].content == "Build me a parser"
        assert messages[1].role == "assistant"
        assert "Sure, here is a parser." in messages[1].content
        # assistant tool_use captured with its matching tool_result output
        tcs = messages[1].metadata.get("tool_calls", [])
        assert tcs and tcs[0]["tool"] == "Write" and tcs[0]["output"] == "wrote p.py"

    def test_lists_project_sessions(self, tmp_path, claude_project_jsonl):
        sess_dir = tmp_path / "sessions"
        sess_dir.mkdir(parents=True)
        proj_dir = tmp_path / "projects" / "-home-user-proj"
        proj_dir.mkdir(parents=True)
        (proj_dir / "claude-proj-1.jsonl").write_text(claude_project_jsonl)

        harness = ClaudeHarness()
        with (
            patch.object(ClaudeHarness, "session_dir", sess_dir),
            patch("harnessexchange.harness.claude.CLAUDE_HISTORY_FILE", tmp_path / "history.jsonl"),
        ):
            sessions = harness.list_sessions(limit=15)

        s = next((s for s in sessions if s.id == "claude-proj-1"), None)
        assert s is not None
        assert s.title == "Build me a parser"

    def test_name_property(self):
        assert ClaudeHarness().name == "claude"

    def test_session_dir_property(self):
        harness = ClaudeHarness()
        assert str(harness.session_dir).endswith(".claude/sessions")


class TestClaudeHelpers:
    def test_load_history_empty(self, tmp_path):
        hist_file = tmp_path / "history.jsonl"
        hist_file.write_text("")
        with patch("harnessexchange.harness.claude.CLAUDE_HISTORY_FILE", hist_file):
            result = _load_history()
        assert result == {}

    def test_load_history_missing_file(self, tmp_path):
        with patch("harnessexchange.harness.claude.CLAUDE_HISTORY_FILE", tmp_path / "nonexistent.jsonl"):
            result = _load_history()
        assert result == {}
