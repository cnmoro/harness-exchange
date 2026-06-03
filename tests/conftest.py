import json
import os
import tempfile
from pathlib import Path

import pytest


@pytest.fixture
def temp_dir():
    with tempfile.TemporaryDirectory() as d:
        yield Path(d)


@pytest.fixture
def codex_session_jsonl():
    lines = [
        json.dumps({
            "timestamp": "2026-05-31T13:55:37.370Z",
            "type": "session_meta",
            "payload": {
                "id": "test-session-123",
                "timestamp": "2026-05-31T13:55:37.370Z",
                "cwd": "/home/user/project",
                "originator": "codex-tui",
                "cli_version": "0.135.0",
                "source": "cli",
            },
        }),
        json.dumps({
            "timestamp": "2026-05-31T13:58:17.253Z",
            "type": "event_msg",
            "payload": {"type": "task_started"},
        }),
        json.dumps({
            "timestamp": "2026-05-31T13:58:17.300Z",
            "type": "response_item",
            "payload": {
                "type": "message",
                "role": "user",
                "content": [{"type": "text", "text": "Hello, can you help me?"}],
            },
        }),
        json.dumps({
            "timestamp": "2026-05-31T13:58:17.500Z",
            "type": "response_item",
            "payload": {
                "type": "message",
                "role": "assistant",
                "content": [{"type": "text", "text": "Sure! I can help you."}],
            },
        }),
        json.dumps({
            "timestamp": "2026-05-31T13:58:18.000Z",
            "type": "response_item",
            "payload": {
                "type": "message",
                "role": "user",
                "content": [{"type": "text", "text": "Write a Python function"}],
            },
        }),
        json.dumps({
            "timestamp": "2026-05-31T13:58:19.000Z",
            "type": "response_item",
            "payload": {
                "type": "message",
                "role": "assistant",
                "content": [{"type": "text", "text": "Here is your function."}],
            },
        }),
    ]
    return "\n".join(lines)


@pytest.fixture
def codex_realistic_jsonl():
    """Mirrors a real Codex rollout: developer system prompt, injected
    AGENTS.md / environment_context user turns, a real prompt, tool calls,
    and an assistant answer."""
    lines = [
        json.dumps({
            "timestamp": "2026-06-02T00:00:00.000Z",
            "type": "session_meta",
            "payload": {
                "id": "real-codex-1",
                "timestamp": "2026-06-02T00:00:00.000Z",
                "cwd": "/home/user/proj",
                "originator": "codex_vscode",
                "model_provider": "openai",
                "source": "vscode",
            },
        }),
        # developer system prompt — must be dropped
        json.dumps({
            "timestamp": "2026-06-02T00:00:01.000Z",
            "type": "response_item",
            "payload": {
                "type": "message", "role": "developer",
                "content": [{"type": "input_text", "text": "<permissions instructions>\nsandboxing..."}],
            },
        }),
        # injected context user turn — must be dropped
        json.dumps({
            "timestamp": "2026-06-02T00:00:02.000Z",
            "type": "response_item",
            "payload": {
                "type": "message", "role": "user",
                "content": [
                    {"type": "input_text", "text": "# AGENTS.md instructions for /home/user/proj\n..."},
                    {"type": "input_text", "text": "<environment_context>\n  <cwd>/home/user/proj</cwd>\n</environment_context>"},
                ],
            },
        }),
        # the actual user prompt
        json.dumps({
            "timestamp": "2026-06-02T00:00:03.000Z",
            "type": "response_item",
            "payload": {
                "type": "message", "role": "user",
                "content": [{"type": "input_text", "text": "Refactor the sync script"}],
            },
        }),
        # a tool call + its output
        json.dumps({
            "timestamp": "2026-06-02T00:00:04.000Z",
            "type": "response_item",
            "payload": {
                "type": "function_call", "name": "apply_patch",
                "arguments": "{\"path\": \"utils.py\"}", "call_id": "call_1",
            },
        }),
        json.dumps({
            "timestamp": "2026-06-02T00:00:05.000Z",
            "type": "response_item",
            "payload": {
                "type": "function_call_output", "call_id": "call_1",
                "output": "Success. Updated utils.py",
            },
        }),
        # assistant final answer
        json.dumps({
            "timestamp": "2026-06-02T00:00:06.000Z",
            "type": "response_item",
            "payload": {
                "type": "message", "role": "assistant",
                "content": [{"type": "output_text", "text": "Done, refactored."}],
            },
        }),
    ]
    return "\n".join(lines)


@pytest.fixture
def claude_project_jsonl():
    """Mirrors a real ~/.claude/projects/<dir>/<id>.jsonl transcript."""
    lines = [
        json.dumps({
            "parentUuid": None, "isSidechain": False, "type": "user",
            "message": {"role": "user", "content": "Build me a parser"},
            "uuid": "u1", "timestamp": "2026-06-02T10:00:00.000Z",
            "cwd": "/home/user/proj", "sessionId": "claude-proj-1", "version": "2.1.160",
        }),
        json.dumps({
            "parentUuid": "u1", "isSidechain": False, "type": "assistant",
            "message": {"role": "assistant", "content": [
                {"type": "thinking", "text": "Let me think"},
                {"type": "text", "text": "Sure, here is a parser."},
                {"type": "tool_use", "id": "tu1", "name": "Write", "input": {"path": "p.py"}},
            ]},
            "uuid": "a1", "timestamp": "2026-06-02T10:00:01.000Z",
            "cwd": "/home/user/proj", "sessionId": "claude-proj-1", "version": "2.1.160",
        }),
        json.dumps({
            "parentUuid": "a1", "isSidechain": False, "type": "user",
            "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "tu1", "content": "wrote p.py"},
            ]},
            "uuid": "u2", "timestamp": "2026-06-02T10:00:02.000Z",
            "cwd": "/home/user/proj", "sessionId": "claude-proj-1", "version": "2.1.160",
        }),
    ]
    return "\n".join(lines)


@pytest.fixture
def claude_session_json():
    return json.dumps({
        "pid": 1234567,
        "sessionId": "claude-session-abc",
        "cwd": "/home/user/project",
        "startedAt": 1779973486742,
        "procStart": "67838240",
        "version": "2.1.153",
        "peerProtocol": 1,
        "kind": "interactive",
        "entrypoint": "claude-vscode",
    })


@pytest.fixture
def claude_history_jsonl():
    lines = [
        json.dumps({
            "display": "Hello, can you help me?",
            "pastedContents": {},
            "timestamp": 1779973486000,
            "project": "/home/user/project",
            "sessionId": "claude-session-abc",
        }),
        json.dumps({
            "display": "Create a Python script",
            "pastedContents": {},
            "timestamp": 1779973487000,
            "project": "/home/user/project",
            "sessionId": "claude-session-abc",
        }),
    ]
    return "\n".join(lines)


@pytest.fixture
def opencode_db_path(tmp_path):
    import sqlite3
    db = tmp_path / "opencode.db"
    conn = sqlite3.connect(str(db))
    conn.execute("""
        CREATE TABLE IF NOT EXISTS project (
            id TEXT PRIMARY KEY,
            worktree TEXT NOT NULL,
            vcs TEXT,
            name TEXT,
            icon_url TEXT,
            icon_color TEXT,
            time_created INTEGER NOT NULL,
            time_updated INTEGER NOT NULL,
            time_initialized INTEGER,
            sandboxes TEXT NOT NULL,
            commands TEXT,
            icon_url_override TEXT
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS session (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            parent_id TEXT,
            slug TEXT NOT NULL,
            directory TEXT NOT NULL,
            title TEXT NOT NULL,
            version TEXT NOT NULL,
            share_url TEXT,
            summary_additions INTEGER,
            summary_deletions INTEGER,
            summary_files INTEGER,
            summary_diffs TEXT,
            revert TEXT,
            permission TEXT,
            time_created INTEGER NOT NULL,
            time_updated INTEGER NOT NULL,
            time_compacting INTEGER,
            time_archived INTEGER,
            workspace_id TEXT,
            path TEXT,
            agent TEXT,
            model TEXT,
            cost REAL DEFAULT 0 NOT NULL,
            tokens_input INTEGER DEFAULT 0 NOT NULL,
            tokens_output INTEGER DEFAULT 0 NOT NULL,
            tokens_reasoning INTEGER DEFAULT 0 NOT NULL,
            tokens_cache_read INTEGER DEFAULT 0 NOT NULL,
            tokens_cache_write INTEGER DEFAULT 0 NOT NULL,
            metadata TEXT
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS message (
            id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            time_created INTEGER NOT NULL,
            time_updated INTEGER NOT NULL,
            data TEXT NOT NULL
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS session_message (
            id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            type TEXT NOT NULL,
            time_created INTEGER NOT NULL,
            time_updated INTEGER NOT NULL,
            data TEXT NOT NULL
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS part (
            id TEXT PRIMARY KEY,
            message_id TEXT NOT NULL,
            session_id TEXT NOT NULL,
            time_created INTEGER NOT NULL,
            time_updated INTEGER NOT NULL,
            data TEXT NOT NULL
        )
    """)
    conn.commit()
    conn.close()
    return db
