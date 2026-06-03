import json
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest

from harnessexchange.__main__ import main
from harnessexchange.harness import get_harness, HARNESS_MAP


class TestHarnessMap:
    def test_get_harness_codex(self):
        from harnessexchange.harness.codex import CodexHarness
        assert isinstance(get_harness("codex"), CodexHarness)

    def test_get_harness_claude(self):
        from harnessexchange.harness.claude import ClaudeHarness
        assert isinstance(get_harness("claude"), ClaudeHarness)

    def test_get_harness_opencode(self):
        from harnessexchange.harness.opencode import OpenCodeHarness
        assert isinstance(get_harness("opencode"), OpenCodeHarness)

    def test_get_harness_case_insensitive(self):
        assert get_harness("Codex").name == "codex"
        assert get_harness("CLAUDE").name == "claude"
        assert get_harness("OpenCode").name == "opencode"

    def test_get_harness_invalid(self):
        with pytest.raises(ValueError, match="Unknown harness"):
            get_harness("invalid")

    def test_harness_names_consistent(self):
        assert set(HARNESS_MAP.keys()) == {"codex", "claude", "opencode"}


class TestCLIWithSessionId:
    def test_same_source_target(self, capsys):
        with patch("sys.argv", ["harnessexchange", "--from", "codex", "--to", "codex"]):
            with pytest.raises(SystemExit) as exc:
                main()
            assert exc.value.code == 0
            captured = capsys.readouterr()
            assert "Nothing to do" in captured.out

    def test_missing_noninteractive_session_id(self):
        with patch("sys.argv", ["harnessexchange", "--from", "codex", "--to", "claude", "--non-interactive"]):
            with pytest.raises(SystemExit) as exc:
                main()
            assert exc.value.code == 2

    def test_session_not_found(self, capsys):
        with (
            patch("sys.argv", ["harnessexchange", "--from", "codex", "--to", "claude", "--session-id", "nonexistent"]),
            patch("harnessexchange.harness.codex.CodexHarness.read_session", return_value=None),
        ):
            with pytest.raises(SystemExit) as exc:
                main()
            assert exc.value.code == 1
            captured = capsys.readouterr()
            assert "not found" in captured.err

    def test_session_not_found_noninteractive(self, capsys):
        with (
            patch("sys.argv", ["harnessexchange", "--from", "opencode", "--to", "codex", "--session-id", "nosession", "--non-interactive"]),
            patch("harnessexchange.harness.opencode.OpenCodeHarness.read_session", return_value=None),
        ):
            with pytest.raises(SystemExit) as exc:
                main()
            assert exc.value.code == 1
            captured = capsys.readouterr()
            assert "not found" in captured.err

    def test_successful_exchange_with_session_id(self, capsys):
        from harnessexchange.models import Session, Message
        session = Session(id="test-1", title="Test", cwd="/tmp", created_at=0, updated_at=0)
        messages = [Message(role="user", content="hello", timestamp=0)]

        with (
            patch("sys.argv", ["harnessexchange", "--from", "codex", "--to", "claude", "--session-id", "test-1"]),
            patch("harnessexchange.harness.codex.CodexHarness.read_session", return_value=(session, messages)),
            patch("harnessexchange.harness.claude.ClaudeHarness.write_session") as mock_write,
        ):
            with pytest.raises(SystemExit) as exc:
                main()
            assert exc.value.code == 0
            mock_write.assert_called_once_with(session, messages)
            captured = capsys.readouterr()
            assert "transferred" in captured.out

    def test_no_sessions_listed(self, capsys):
        with (
            patch("sys.argv", ["harnessexchange", "--from", "codex", "--to", "claude"]),
            patch("harnessexchange.harness.codex.CodexHarness.list_sessions", return_value=[]),
        ):
            with pytest.raises(SystemExit) as exc:
                main()
            assert exc.value.code == 1
            captured = capsys.readouterr()
            assert "No sessions found" in captured.err


class TestCLIInteractive:
    def test_interactive_selection(self, capsys):
        from harnessexchange.models import Session, Message
        sessions = [
            Session(id="s1", title="Session 1", cwd="/tmp", created_at=0, updated_at=0),
            Session(id="s2", title="Session 2", cwd="/tmp", created_at=1, updated_at=1),
        ]
        session = Session(id="s1", title="Session 1", cwd="/tmp", created_at=0, updated_at=0)
        messages = [Message(role="user", content="test", timestamp=0)]

        with (
            patch("sys.argv", ["harnessexchange", "--from", "codex", "--to", "opencode"]),
            patch("harnessexchange.harness.codex.CodexHarness.list_sessions", return_value=sessions),
            patch("harnessexchange.__main__.ui.interactive_select", return_value=sessions[0]),
            patch("harnessexchange.harness.codex.CodexHarness.read_session", return_value=(session, messages)),
            patch("harnessexchange.harness.opencode.OpenCodeHarness.write_session") as mock_write,
        ):
            with pytest.raises(SystemExit) as exc:
                main()
            assert exc.value.code == 0
            mock_write.assert_called_once()

    def test_interactive_cancel(self, capsys):
        from harnessexchange.models import Session
        sessions = [Session(id="s1", title="Session 1", cwd="/tmp", created_at=0, updated_at=0)]

        with (
            patch("sys.argv", ["harnessexchange", "--from", "codex", "--to", "claude"]),
            patch("harnessexchange.harness.codex.CodexHarness.list_sessions", return_value=sessions),
            patch("harnessexchange.__main__.ui.interactive_select", return_value=None),
        ):
            with pytest.raises(SystemExit) as exc:
                main()
            assert exc.value.code == 1
            captured = capsys.readouterr()
            assert "No session selected" in captured.err


class TestUIFallback:
    def test_fallback_select_valid(self, capsys):
        from harnessexchange.models import Session
        from harnessexchange.ui import _fallback_select
        sessions = [
            Session(id="s1", title="Session 1", cwd="/tmp", created_at=0, updated_at=0, first_message_preview="Hello", last_message_preview="Bye"),
        ]

        with patch("builtins.input", return_value="1"):
            result = _fallback_select(sessions, "codex")
        assert result is not None
        assert result.id == "s1"

    def test_fallback_select_invalid_then_valid(self, capsys):
        from harnessexchange.models import Session
        from harnessexchange.ui import _fallback_select
        sessions = [
            Session(id="s1", title="Session 1", cwd="/tmp", created_at=0, updated_at=0),
        ]

        with patch("builtins.input", side_effect=["99", "abc", "1"]):
            result = _fallback_select(sessions, "codex")
        assert result is not None
        assert result.id == "s1"

    def test_fallback_select_quit(self, capsys):
        from harnessexchange.models import Session
        from harnessexchange.ui import _fallback_select
        sessions = [Session(id="s1", title="Session 1", cwd="/tmp", created_at=0, updated_at=0)]

        with patch("builtins.input", return_value="q"):
            result = _fallback_select(sessions, "codex")
        assert result is None

    def test_fallback_select_empty_input(self, capsys):
        from harnessexchange.models import Session
        from harnessexchange.ui import _fallback_select
        sessions = [Session(id="s1", title="Session 1", cwd="/tmp", created_at=0, updated_at=0)]

        with patch("builtins.input", return_value=""):
            result = _fallback_select(sessions, "codex")
        assert result is None
