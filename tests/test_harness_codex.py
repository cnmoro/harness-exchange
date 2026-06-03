import json
from pathlib import Path
from unittest.mock import patch

import pytest

from harnessexchange.harness.codex import CodexHarness, _parse_timestamp, _extract_content
from harnessexchange.models import Message, Session


class TestCodexHarness:
    def test_list_sessions_empty(self, tmp_path):
        harness = CodexHarness()
        with patch.object(CodexHarness, "session_dir", tmp_path):
            sessions = harness.list_sessions()
            assert sessions == []

    def test_list_sessions_with_files(self, tmp_path, codex_session_jsonl):
        day_dir = tmp_path / "2026" / "05" / "31"
        day_dir.mkdir(parents=True)
        fpath = day_dir / "rollout-2026-05-31T10-55-37-test-session-123.jsonl"
        fpath.write_text(codex_session_jsonl)

        harness = CodexHarness()
        with patch.object(CodexHarness, "session_dir", tmp_path):
            sessions = harness.list_sessions(limit=15)

        assert len(sessions) == 1
        s = sessions[0]
        assert s.id == "test-session-123"
        assert s.cwd == "/home/user/project"
        assert "Hello, can you help me?" in s.first_message_preview
        assert "Write a Python function" in s.last_message_preview

    def test_read_session(self, tmp_path, codex_session_jsonl):
        day_dir = tmp_path / "2026" / "05" / "31"
        day_dir.mkdir(parents=True)
        fpath = day_dir / "rollout-2026-05-31T10-55-37-test-session-123.jsonl"
        fpath.write_text(codex_session_jsonl)

        harness = CodexHarness()
        with patch.object(CodexHarness, "session_dir", tmp_path):
            result = harness.read_session("test-session-123")

        assert result is not None
        session, messages = result
        assert session.id == "test-session-123"
        assert len(messages) == 4
        assert messages[0].role == "user"
        assert messages[0].content == "Hello, can you help me?"
        assert messages[1].role == "assistant"
        assert messages[2].role == "user"
        assert messages[2].content == "Write a Python function"
        assert messages[3].role == "assistant"
        assert messages[3].content == "Here is your function."

    def test_read_session_not_found(self, tmp_path):
        harness = CodexHarness()
        with patch.object(CodexHarness, "session_dir", tmp_path):
            result = harness.read_session("nonexistent")
        assert result is None

    def test_write_session(self, tmp_path):
        harness = CodexHarness()
        session = Session(
            id="written-session-1",
            title="Test Session",
            cwd="/home/user/project",
            created_at=1780000000000,
            updated_at=1780000001000,
        )
        messages = [
            Message(role="user", content="Hello", timestamp=1780000000000),
            Message(role="assistant", content="Hi there", timestamp=1780000000500),
        ]

        with patch.object(CodexHarness, "session_dir", tmp_path):
            fpath_str = harness.write_session(session, messages)
            fpath = Path(fpath_str)

        assert fpath.exists()
        assert fpath.suffix == ".jsonl"

        with open(fpath) as f:
            lines = f.readlines()
        assert len(lines) == 3

        meta = json.loads(lines[0])
        assert meta["type"] == "session_meta"
        assert meta["payload"]["id"] == "written-session-1"
        assert meta["payload"]["cwd"] == "/home/user/project"

        msg1 = json.loads(lines[1])
        assert msg1["type"] == "response_item"
        assert msg1["payload"]["role"] == "user"
        assert msg1["payload"]["content"][0]["text"] == "Hello"

        msg2 = json.loads(lines[2])
        assert msg2["type"] == "response_item"
        assert msg2["payload"]["role"] == "assistant"
        assert msg2["payload"]["content"][0]["text"] == "Hi there"

    def test_write_then_read_roundtrip(self, tmp_path):
        harness = CodexHarness()
        session = Session(
            id="roundtrip-1",
            title="Round Trip",
            cwd="/tmp/test",
            created_at=1780000000000,
            updated_at=1780000001000,
        )
        messages = [
            Message(role="user", content="User msg", timestamp=1780000000000),
            Message(role="assistant", content="Assistant msg", timestamp=1780000000500),
        ]

        with patch.object(CodexHarness, "session_dir", tmp_path):
            harness.write_session(session, messages)
            result = harness.read_session("roundtrip-1")

        assert result is not None
        read_session, read_messages = result
        assert read_session.id == "roundtrip-1"
        assert read_session.cwd == "/tmp/test"
        assert len(read_messages) == 2
        assert read_messages[0].content == "User msg"
        assert read_messages[1].content == "Assistant msg"

    def test_filters_system_and_injected_content(self, tmp_path, codex_realistic_jsonl):
        day_dir = tmp_path / "2026" / "06" / "02"
        day_dir.mkdir(parents=True)
        (day_dir / "rollout-2026-06-02T00-00-00-real-codex-1.jsonl").write_text(codex_realistic_jsonl)

        harness = CodexHarness()
        with patch.object(CodexHarness, "session_dir", tmp_path):
            sessions = harness.list_sessions(limit=15)
            result = harness.read_session("real-codex-1")

        # Title/preview must be the real prompt, not AGENTS.md / environment_context.
        assert sessions[0].title == "Refactor the sync script"
        assert sessions[0].first_message_preview == "Refactor the sync script"

        assert result is not None
        _, messages = result
        # developer turn + injected-context user turn are dropped.
        assert [m.role for m in messages] == ["user", "assistant"]
        assert messages[0].content == "Refactor the sync script"
        assert messages[1].content == "Done, refactored."

    def test_captures_tool_calls(self, tmp_path, codex_realistic_jsonl):
        day_dir = tmp_path / "2026" / "06" / "02"
        day_dir.mkdir(parents=True)
        (day_dir / "rollout-2026-06-02T00-00-00-real-codex-1.jsonl").write_text(codex_realistic_jsonl)

        harness = CodexHarness()
        with patch.object(CodexHarness, "session_dir", tmp_path):
            _, messages = harness.read_session("real-codex-1")

        tool_calls = messages[1].metadata.get("tool_calls", [])
        assert len(tool_calls) == 1
        tc = tool_calls[0]
        assert tc["tool"] == "apply_patch"
        assert tc["callID"] == "call_1"
        assert tc["input"] == {"path": "utils.py"}
        assert tc["output"] == "Success. Updated utils.py"

    def test_list_sessions_limit(self, tmp_path):
        harness = CodexHarness()
        for i in range(5):
            day_dir = tmp_path / "2026" / "05" / f"{i+1:02d}"
            day_dir.mkdir(parents=True)
            fpath = day_dir / f"rollout-2026-05-{i+1:02d}T10-00-00-session-{i}.jsonl"
            meta = {
                "timestamp": f"2026-05-{i+1:02d}T10:00:00.000Z",
                "type": "session_meta",
                "payload": {
                    "id": f"session-{i}",
                    "timestamp": f"2026-05-{i+1:02d}T10:00:00.000Z",
                    "cwd": f"/project/{i}",
                    "originator": "codex-tui",
                    "cli_version": "0.135.0",
                    "source": "cli",
                },
            }
            fpath.write_text(json.dumps(meta) + "\n")

        with patch.object(CodexHarness, "session_dir", tmp_path):
            sessions = harness.list_sessions(limit=3)
        assert len(sessions) == 3

    def test_invalid_jsonl(self, tmp_path):
        day_dir = tmp_path / "2026" / "05" / "31"
        day_dir.mkdir(parents=True)
        fpath = day_dir / "corrupt.jsonl"
        fpath.write_text("not valid json\n")

        harness = CodexHarness()
        with patch.object(CodexHarness, "session_dir", tmp_path):
            sessions = harness.list_sessions()
        assert len(sessions) == 0

    def test_missing_session_dir(self, tmp_path):
        harness = CodexHarness()
        with patch.object(CodexHarness, "session_dir", tmp_path / "nonexistent"):
            sessions = harness.list_sessions()
        assert sessions == []

    def test_name_property(self):
        assert CodexHarness().name == "codex"

    def test_session_dir_property(self):
        harness = CodexHarness()
        assert str(harness.session_dir).endswith(".codex/sessions")


class TestCodexHelpers:
    def test_parse_timestamp(self):
        assert _parse_timestamp("2026-05-31T13:55:37.370Z") == 1780235737370
        assert _parse_timestamp("2026-05-31T13:55:37Z") == 1780235737000
        assert _parse_timestamp("") == 0
        assert _parse_timestamp("invalid") == 0
        assert _parse_timestamp("1000000") == 1000000

    def test_extract_content_string(self):
        assert _extract_content({"content": "hello"}) == "hello"

    def test_extract_content_list(self):
        payload = {"content": [{"type": "text", "text": "hello"}, {"type": "text", "text": "world"}]}
        assert _extract_content(payload) == "hello\nworld"

    def test_extract_content_missing(self):
        assert _extract_content({}) == ""

    def test_extract_content_dict(self):
        payload = {"content": {"text": "hello"}}
        result = _extract_content(payload)
        assert isinstance(result, str)
