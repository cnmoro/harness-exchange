import json
import sqlite3
import uuid
from pathlib import Path
from typing import Optional

from harnessexchange.harness.base import Harness
from harnessexchange.models import Message, Session


OPENCODE_DB = Path.home() / ".local" / "share" / "opencode" / "opencode.db"


class OpenCodeHarness(Harness):
    @property
    def name(self) -> str:
        return "opencode"

    @property
    def session_dir(self) -> Path:
        return OPENCODE_DB.parent

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(OPENCODE_DB))
        conn.row_factory = sqlite3.Row
        return conn

    def list_sessions(self, limit: int = 15) -> list[Session]:
        if not OPENCODE_DB.exists():
            return []
        conn = self._connect()
        try:
            rows = conn.execute(
                """SELECT id, title, directory, time_created, time_updated,
                          agent, model, project_id
                   FROM session
                   ORDER BY time_created DESC
                   LIMIT ?""",
                (limit,),
            ).fetchall()

            sessions = []
            for row in rows:
                session_id = row["id"]
                first_preview, last_preview = self._get_message_previews(conn, session_id)

                model_data = row["model"]
                model_str = ""
                if model_data:
                    try:
                        m = json.loads(model_data) if isinstance(model_data, str) else model_data
                        model_str = m.get("id", "")
                    except (json.JSONDecodeError, TypeError):
                        model_str = str(model_data)

                sessions.append(Session(
                    id=session_id,
                    title=row["title"] or session_id,
                    cwd=row["directory"] or "",
                    created_at=row["time_created"] or 0,
                    updated_at=row["time_updated"] or 0,
                    project=row["project_id"] or "",
                    agent=row["agent"] or "",
                    model=model_str,
                    first_message_preview=first_preview,
                    last_message_preview=last_preview,
                ))
            return sessions
        finally:
            conn.close()

    @staticmethod
    def _get_message_content(conn: sqlite3.Connection, message_id: str, msg_data: dict) -> str:
        text = _extract_message_text(msg_data)
        if text:
            return text
        part = conn.execute(
            "SELECT data FROM part WHERE message_id = ? AND json_extract(data, '$.type') = 'text' ORDER BY time_created LIMIT 1",
            (message_id,),
        ).fetchone()
        if part is not None:
            try:
                pdata = json.loads(part["data"]) if isinstance(part["data"], str) else part["data"]
                return pdata.get("text", "")
            except (json.JSONDecodeError, TypeError):
                pass
        return ""

    def _get_message_previews(self, conn: sqlite3.Connection, session_id: str) -> tuple[str, str]:
        rows = conn.execute(
            """SELECT id, data FROM message
               WHERE session_id = ?
               ORDER BY time_created ASC""",
            (session_id,),
        ).fetchall()

        first_preview = ""
        last_preview = ""
        user_messages = []

        for row in rows:
            try:
                data = json.loads(row["data"]) if isinstance(row["data"], str) else row["data"]
            except (json.JSONDecodeError, TypeError):
                continue
            role = data.get("role", "")
            if role == "user":
                content = self._get_message_content(conn, row["id"], data)
                if content:
                    user_messages.append(content)

        if user_messages:
            first_preview = user_messages[0][:150]
            last_preview = user_messages[-1][:150]

        return first_preview, last_preview

    def read_session(self, session_id: str) -> Optional[tuple[Session, list[Message]]]:
        if not OPENCODE_DB.exists():
            return None
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM session WHERE id = ?", (session_id,)
            ).fetchone()
            if row is None:
                return None

            model_data = row["model"]
            model_str = ""
            if model_data:
                try:
                    m = json.loads(model_data) if isinstance(model_data, str) else model_data
                    model_str = m.get("id", "")
                except (json.JSONDecodeError, TypeError):
                    model_str = str(model_data)

            session = Session(
                id=row["id"],
                title=row["title"] or row["id"],
                cwd=row["directory"] or "",
                created_at=row["time_created"] or 0,
                updated_at=row["time_updated"] or 0,
                project=row["project_id"] or "",
                agent=row["agent"] or "",
                model=model_str,
            )

            msg_rows = conn.execute(
                "SELECT id, data, time_created, time_updated FROM message WHERE session_id = ? ORDER BY time_created ASC",
                (session_id,),
            ).fetchall()

            messages = []
            for mr in msg_rows:
                try:
                    data = json.loads(mr["data"]) if isinstance(mr["data"], str) else mr["data"]
                except (json.JSONDecodeError, TypeError):
                    continue
                role = data.get("role", "")
                content = self._get_message_content(conn, mr["id"], data)
                ts = mr["time_created"] or 0
                messages.append(Message(role=role, content=content, timestamp=ts, metadata={"data": data}))

            return session, messages
        finally:
            conn.close()

    def write_session(self, session: Session, messages: list[Message]) -> str:
        import os
        import subprocess
        import tempfile

        opencode_id = self._make_opencode_id()
        import_data = self._build_import_data(opencode_id, session, messages)

        # The real opencode DB can only be written through opencode's own
        # importer (it owns the schema/migrations). For any other DB path
        # (tests, sandboxes) we insert directly with a compatible schema.
        default_db = Path.home() / ".local" / "share" / "opencode" / "opencode.db"
        using_real_db = OPENCODE_DB == default_db

        if using_real_db:
            opencode_bin = os.path.expanduser("~/.opencode/bin/opencode")
            if not os.path.exists(opencode_bin):
                raise RuntimeError(
                    f"opencode binary not found at {opencode_bin}; cannot import "
                    "into the live opencode database."
                )

            with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
                json.dump(import_data, f)
                tmp_path = f.name

            try:
                result = subprocess.run(
                    [opencode_bin, "import", tmp_path],
                    capture_output=True, text=True, timeout=60,
                )
                if result.returncode != 0:
                    raise RuntimeError(
                        f"opencode import failed (exit {result.returncode}): "
                        f"{result.stderr.strip() or result.stdout.strip()}"
                    )
                for line in result.stdout.strip().splitlines():
                    if line.startswith("Imported session:"):
                        return line.split(":", 1)[1].strip()
            finally:
                os.unlink(tmp_path)

            return opencode_id

        return self._write_session_direct(opencode_id, session, messages, import_data)

    def _build_import_data(
        self, opencode_id: str, session: Session, messages: list[Message]
    ) -> dict:
        model_id = session.model or "unknown"
        model_provider = "harnessexchange"
        if session.metadata.get("model"):
            m = session.metadata["model"]
            model_id = m.get("modelID") or m.get("id") or model_id
            model_provider = m.get("providerID", model_provider)

        cwd = session.cwd or "/"

        # Build JSON in exactly the format opencode import expects
        msg_list = []
        prev_user_msg_id = None
        for msg in messages:
            role = msg.role
            if role not in ("user", "assistant"):
                role = "user"

            msg_id = "msg_" + uuid.uuid4().hex[:26]
            ts = msg.timestamp or (session.created_at or 0)
            is_user = role == "user"

            msg_info = {
                "id": msg_id,
                "sessionID": opencode_id,
                "role": role,
                "time": {"created": ts},
                "agent": session.agent or "build",
            }

            if is_user:
                msg_info["summary"] = {"diffs": []}
                msg_info["model"] = {
                    "providerID": model_provider,
                    "modelID": model_id,
                    "variant": "default",
                }
            else:
                msg_info["mode"] = "build"
                msg_info["variant"] = "default"
                msg_info["modelID"] = model_id
                msg_info["providerID"] = model_provider
                msg_info["path"] = {"cwd": cwd, "root": "/"}
                msg_info["cost"] = 0
                msg_info["tokens"] = {
                    "total": 0, "input": 0, "output": 0,
                    "reasoning": 0, "cache": {"read": 0, "write": 0},
                }
                msg_info["finish"] = "end_turn"
                if prev_user_msg_id:
                    msg_info["parentID"] = prev_user_msg_id

            parts = []

            # For assistant messages, wrap all parts in step-start/step-finish
            if not is_user:
                parts.append({
                    "id": "prt_" + uuid.uuid4().hex[:26],
                    "sessionID": opencode_id,
                    "messageID": msg_id,
                    "type": "step-start",
                    "time": {"start": ts},
                })

            if msg.content:
                parts.append({
                    "id": "prt_" + uuid.uuid4().hex[:26],
                    "sessionID": opencode_id,
                    "messageID": msg_id,
                    "type": "text",
                    "text": msg.content,
                })

            # Add reasoning and tool parts from metadata
            reasoning_parts = msg.metadata.get("reasoning_parts", [])
            for rp in reasoning_parts:
                parts.append({
                    "id": "prt_" + uuid.uuid4().hex[:26],
                    "sessionID": opencode_id,
                    "messageID": msg_id,
                    "type": "reasoning",
                    "text": rp,
                    "time": {"start": ts, "end": ts + 100},
                })

            tool_calls = msg.metadata.get("tool_calls", [])
            for tc in tool_calls:
                now = ts
                parts.append({
                    "id": "prt_" + uuid.uuid4().hex[:26],
                    "sessionID": opencode_id,
                    "messageID": msg_id,
                    "type": "tool",
                    "tool": tc["tool"],
                    "callID": tc["callID"],
                    "state": {
                        "status": "completed",
                        "input": tc["input"],
                        "output": tc.get("output", ""),
                        "title": tc["tool"],
                        "metadata": {},
                        "time": {"start": now, "end": now + 100},
                    },
                })

            if not is_user:
                has_tools = len(tool_calls) > 0
                parts.append({
                    "id": "prt_" + uuid.uuid4().hex[:26],
                    "sessionID": opencode_id,
                    "messageID": msg_id,
                    "type": "step-finish",
                    "reason": "tool-calls" if has_tools else "end_turn",
                    "cost": 0,
                    "tokens": {
                        "total": 0, "input": 0, "output": 0,
                        "reasoning": 0, "cache": {"read": 0, "write": 0},
                    },
                })

            msg_list.append({"info": msg_info, "parts": parts})
            if is_user:
                prev_user_msg_id = msg_id

        import_data = {
            "info": {
                "id": opencode_id,
                "slug": _make_slug(session.title),
                "projectID": "global",
                "directory": cwd,
                "path": cwd.lstrip("/"),
                "title": session.title,
                "agent": session.agent or "build",
                "model": {"id": model_id, "providerID": model_provider, "variant": "default"},
                "version": "1.15.13",
                "summary": {"additions": 0, "deletions": 0, "files": 0},
                "cost": 0,
                "tokens": {"input": 0, "output": 0, "reasoning": 0, "cache": {"read": 0, "write": 0}},
                "time": {"created": session.created_at or 0, "updated": session.updated_at or 0},
            },
            "messages": msg_list,
        }

        return import_data

    def _write_session_direct(
        self, opencode_id: str, session: Session, messages: list[Message],
        import_data: dict,
    ) -> str:
        conn = self._connect()
        try:
            now_ms = session.created_at or 0
            if now_ms == 0:
                import time
                now_ms = int(time.time() * 1000)

            info = import_data["info"]
            session_model_data = {"id": info["model"]["id"], "providerID": info["model"]["providerID"], "variant": "default"}
            metadata = {"source_id": session.id}

            conn.execute(
                """INSERT OR REPLACE INTO session
                   (id, project_id, parent_id, slug, directory, title, version,
                    share_url, summary_additions, summary_deletions, summary_files,
                    summary_diffs, revert, permission,
                    time_created, time_updated, time_compacting, time_archived,
                    workspace_id, path, agent, model, cost,
                    tokens_input, tokens_output, tokens_reasoning,
                    tokens_cache_read, tokens_cache_write, metadata)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    opencode_id,
                    "global", None, info["slug"], info["directory"], info["title"],
                    info["version"], None, 0, 0, 0, None, None, None,
                    now_ms, now_ms, None, None, None,
                    info["path"], info["agent"],
                    json.dumps(session_model_data),
                    0, 0, 0, 0, 0, 0, json.dumps(metadata),
                ),
            )

            for msg_entry in import_data["messages"]:
                mi = msg_entry["info"]
                msg_id = mi["id"]
                ts = mi["time"]["created"]

                msg_data = {k: v for k, v in mi.items() if k not in ("id", "sessionID")}
                conn.execute(
                    "INSERT OR REPLACE INTO message (id, session_id, time_created, time_updated, data) VALUES (?, ?, ?, ?, ?)",
                    (msg_id, opencode_id, ts, ts, json.dumps(msg_data)),
                )

                for part in msg_entry["parts"]:
                    part_id = part["id"]
                    part_data = {k: v for k, v in part.items() if k not in ("id", "sessionID", "messageID")}
                    conn.execute(
                        "INSERT OR REPLACE INTO part (id, message_id, session_id, time_created, time_updated, data) VALUES (?, ?, ?, ?, ?, ?)",
                        (part_id, msg_id, opencode_id, ts, ts + 100, json.dumps(part_data)),
                    )

            conn.commit()
            return opencode_id
        finally:
            conn.close()

    @staticmethod
    def _make_opencode_id() -> str:
        import random
        import string
        alphabet = string.ascii_letters + string.digits
        rand = "".join(random.choices(alphabet, k=26))
        return "ses_" + rand

    @staticmethod
    def _resolve_project_id(conn: sqlite3.Connection, session: Session) -> str:
        import os
        try:
            conn.execute("SELECT 1 FROM project LIMIT 1")
        except sqlite3.OperationalError:
            return "global"
        # The binary's import overrides projectID with the current instance's project.
        # Use cwd first, then fall back to session's cwd.
        candidates = [os.getcwd(), session.project, session.cwd]
        for cwd in candidates:
            if not cwd:
                continue
            row = conn.execute(
                "SELECT id FROM project WHERE worktree = ?", (cwd,)
            ).fetchone()
            if row is not None:
                return row["id"]
            parent = str(Path(cwd).parent)
            if parent != cwd:
                row = conn.execute(
                    "SELECT id FROM project WHERE worktree = ?", (parent,)
                ).fetchone()
                if row is not None:
                    return row["id"]
        return "global"


def _make_slug(title: str) -> str:
    slug = title.lower().strip()
    for ch in " /:;!@#$%^&*()+=,.<>?[]\\{}|~`'\" ":
        slug = slug.replace(ch, "-")
    slug = "-".join(filter(None, slug.split("-")))
    return slug[:100] or "untitled"


def _extract_message_text(data: dict) -> str:
    content_str = data.get("summary", {}).get("user", "") or data.get("summary", {}).get("assistant", "")
    if content_str:
        return content_str

    content = data.get("content")
    if content is None:
        err = data.get("error", {})
        if isinstance(err, dict):
            err_data = err.get("data", {})
            if isinstance(err_data, dict):
                return err_data.get("message", "")
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        texts = []
        for c in content:
            if isinstance(c, dict):
                texts.append(c.get("text", ""))
        return "\n".join(texts)
    if isinstance(content, dict):
        return str(content)
    return ""
