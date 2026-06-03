import json
import os
from pathlib import Path
from typing import Optional

from harnessexchange.harness.base import Harness
from harnessexchange.models import Message, Session


CLAUDE_SESSION_DIR = Path.home() / ".claude" / "sessions"
CLAUDE_HISTORY_FILE = Path.home() / ".claude" / "history.jsonl"


class ClaudeHarness(Harness):
    @property
    def name(self) -> str:
        return "claude"

    @property
    def session_dir(self) -> Path:
        return CLAUDE_SESSION_DIR

    def _iter_session_files(self) -> list[tuple[Path, float]]:
        results = []
        base = self.session_dir
        if not base.exists():
            return results
        for f in sorted(base.iterdir(), reverse=True):
            if f.suffix == ".json":
                results.append((f, f.stat().st_mtime))
        results.sort(key=lambda x: x[1], reverse=True)
        return results

    def _iter_project_files(self) -> list[tuple[Path, float]]:
        results = []
        base = self.projects_dir
        if not base.exists():
            return results
        for proj_dir in base.iterdir():
            if not proj_dir.is_dir():
                continue
            for f in proj_dir.glob("*.jsonl"):
                try:
                    results.append((f, f.stat().st_mtime))
                except OSError:
                    continue
        results.sort(key=lambda x: x[1], reverse=True)
        return results

    def _scan_project_session(self, fpath: Path, mtime: float) -> Optional[Session]:
        """Cheaply build a Session header from a project transcript file."""
        session_id = fpath.stem
        first_preview = ""
        last_preview = ""
        cwd = ""
        created_at = 0
        try:
            with open(fpath) as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        e = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    cwd = e.get("cwd", cwd) or cwd
                    if e.get("type") != "user":
                        continue
                    msg = e.get("message", {})
                    if not isinstance(msg, dict):
                        continue
                    content = msg.get("content", "")
                    text = _user_text(content)
                    if not text or _is_noise_prompt(text):
                        continue
                    ts = _parse_timestamp(e.get("timestamp", ""))
                    if ts and not created_at:
                        created_at = ts
                    if not first_preview:
                        first_preview = text[:150]
                    last_preview = text[:150]
        except OSError:
            return None
        if not first_preview:
            return None
        return Session(
            id=session_id,
            title=first_preview[:80],
            cwd=cwd,
            created_at=created_at,
            updated_at=int(mtime * 1000),
            project=cwd,
            first_message_preview=first_preview,
            last_message_preview=last_preview,
        )

    def list_sessions(self, limit: int = 15) -> list[Session]:
        messages_by_session = _load_history()

        sessions = []
        seen_ids = set()

        # Project transcripts are the real, resumable conversations — list them
        # first so titles reflect actual prompts and assistant turns exist.
        for fpath, mtime in self._iter_project_files():
            if len(sessions) >= limit:
                break
            session = self._scan_project_session(fpath, mtime)
            if session is not None and session.id not in seen_ids:
                seen_ids.add(session.id)
                sessions.append(session)

        for fpath, mtime in self._iter_session_files():
            if len(sessions) >= limit:
                break
            session = self._parse_session_file(fpath, mtime, messages_by_session)
            if session is not None and session.id not in seen_ids:
                seen_ids.add(session.id)
                sessions.append(session)

        for session_id in messages_by_session:
            if len(sessions) >= limit:
                break
            if session_id in seen_ids:
                continue
            msgs = messages_by_session[session_id]
            max_ts = max(m["timestamp"] for m in msgs)
            first_display = msgs[0].get("display", "")
            last_display = msgs[-1].get("display", "")
            project = msgs[0].get("project", "")

            sessions.append(Session(
                id=session_id,
                title=first_display[:80] if first_display else session_id,
                cwd=project,
                created_at=min(m["timestamp"] for m in msgs),
                updated_at=max_ts,
                project=project,
                first_message_preview=first_display[:150] if first_display else "",
                last_message_preview=last_display[:150] if last_display else "",
            ))
            seen_ids.add(session_id)

        return sessions

    def _parse_session_file(
        self, fpath: Path, mtime: float, history: Optional[dict[str, list[dict]]] = None
    ) -> Optional[Session]:
        try:
            with open(fpath) as f:
                data = json.load(f)
            session_id = data.get("sessionId", "")
            if not session_id:
                return None
            cwd = data.get("cwd", "")
            started_at = data.get("startedAt", 0)
            version = data.get("version", "")
            kind = data.get("kind", "")
            entrypoint = data.get("entrypoint", "")

            first_preview = ""
            last_preview = ""
            project = cwd

            if history and session_id in history:
                msgs = history[session_id]
                project = msgs[0].get("project", cwd)
                for m in msgs:
                    display = m.get("display", "")
                    if not first_preview and display:
                        first_preview = display[:150]
                    if display:
                        last_preview = display[:150]

            if not first_preview:
                started_at_ms = started_at if started_at > 1e12 else started_at * 1000
            else:
                started_at_ms = started_at if started_at > 1e12 else started_at * 1000

            updated_at = int(mtime * 1000)

            return Session(
                id=session_id,
                title=first_preview[:80] if first_preview else session_id,
                cwd=cwd,
                created_at=started_at_ms,
                updated_at=updated_at,
                project=project,
                first_message_preview=first_preview,
                last_message_preview=last_preview,
                metadata={"version": version, "kind": kind, "entrypoint": entrypoint},
            )
        except Exception:
            return None

    def read_session(self, session_id: str) -> Optional[tuple[Session, list[Message]]]:
        # First try to read from project JSONL (full conversation with both roles)
        conv = self._read_project_conversation(session_id)
        if conv is not None:
            return conv

        # Fall back to history.jsonl (user messages only)
        history = _load_history()
        msgs = history.get(session_id, [])

        for fpath, mtime in self._iter_session_files():
            session = self._parse_session_file(fpath, mtime, history)
            if session is not None and session.id == session_id:
                return session, self._history_to_messages(msgs)

        if msgs:
            session = Session(
                id=session_id,
                title=msgs[0].get("display", session_id)[:80],
                cwd=msgs[0].get("project", ""),
                created_at=min(m["timestamp"] for m in msgs),
                updated_at=max(m["timestamp"] for m in msgs),
                project=msgs[0].get("project", ""),
                first_message_preview=msgs[0].get("display", "")[:150] if msgs[0].get("display") else "",
                last_message_preview=msgs[-1].get("display", "")[:150] if msgs[-1].get("display") else "",
            )
            return session, self._history_to_messages(msgs)
        return None

    @property
    def projects_dir(self) -> Path:
        return self.session_dir.parent / "projects"

    def _read_project_conversation(self, session_id: str) -> Optional[tuple[Session, list[Message]]]:
        import os
        projects_dir = self.projects_dir
        if not projects_dir.exists():
            return None

        for proj_dir in sorted(projects_dir.iterdir()):
            if not proj_dir.is_dir():
                continue
            fpath = proj_dir / f"{session_id}.jsonl"
            if not fpath.exists():
                continue
            # Found the conversation file
            entries = []
            with open(fpath) as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        entries.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue

            if not entries:
                return None

            messages = self._project_jsonl_to_messages(entries)
            if not messages:
                return None

            # Build session from entries
            title = ""
            cwd = ""
            created_at = 0
            updated_at = 0
            for e in entries:
                msg = e.get("message", {})
                if msg.get("role") == "user":
                    content = msg.get("content", "")
                    if isinstance(content, str) and content and not title:
                        title = content[:80]
                ts = _parse_timestamp(e.get("timestamp", ""))
                if ts and (created_at == 0 or ts < created_at):
                    created_at = ts
                if ts > updated_at:
                    updated_at = ts
                cwd = e.get("cwd", cwd) or os.getcwd()

            session = Session(
                id=session_id,
                title=title or session_id,
                cwd=cwd,
                created_at=created_at,
                updated_at=updated_at,
                first_message_preview=messages[0].content[:150] if messages else "",
                last_message_preview=messages[-1].content[:150] if messages else "",
            )
            return session, messages
        return None

    @staticmethod
    def _project_jsonl_to_messages(entries: list[dict]) -> list[Message]:
        # Pre-pass: collect every tool_result up front. In Claude transcripts a
        # tool_use (assistant turn N) is answered by a tool_result in the *next*
        # user turn, so results must be gathered before messages are built.
        tool_results: dict[str, str] = {}
        for entry in entries:
            msg = entry.get("message", {})
            content = msg.get("content", "") if isinstance(msg, dict) else ""
            if not isinstance(content, list):
                continue
            for block in content:
                if not isinstance(block, dict) or block.get("type") != "tool_result":
                    continue
                tr_id = block.get("tool_use_id", "")
                tr_content = block.get("content", "")
                if isinstance(tr_content, list):
                    tr_content = "\n".join(
                        c.get("text", "") for c in tr_content if isinstance(c, dict)
                    )
                elif not isinstance(tr_content, str):
                    tr_content = str(tr_content)
                if tr_id:
                    tool_results[tr_id] = tr_content

        messages = []

        for entry in entries:
            etype = entry.get("type", "")
            if etype not in ("user", "assistant"):
                continue

            msg = entry.get("message", {})
            role = msg.get("role", etype)
            content = msg.get("content", "")
            reasoning_parts: list[str] = []
            tool_calls: list[dict] = []

            if etype == "user" and isinstance(content, list):
                text_parts = []
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "text":
                        text_parts.append(block.get("text", ""))
                content = "\n".join(text_parts)
            elif isinstance(content, list):
                text_parts = []
                for block in content:
                    if isinstance(block, dict):
                        bt = block.get("type", "")
                        if bt == "text":
                            text_parts.append(block.get("text", ""))
                        elif bt == "thinking":
                            text_parts.append(block.get("text", ""))
                            reasoning_parts.append(block.get("text", ""))
                        elif bt == "tool_use" and etype == "assistant":
                            call_id = block.get("id", "")
                            tool_name = block.get("name", "")
                            tool_input = block.get("input", {})
                            tool_output = tool_results.pop(call_id, "")
                            tool_calls.append({
                                "callID": call_id,
                                "tool": tool_name,
                                "input": tool_input,
                                "output": tool_output,
                            })
                content = "\n".join(text_parts)
            elif not isinstance(content, str):
                content = str(content)

            ts = _parse_timestamp(entry.get("timestamp", ""))
            meta: dict = {}
            if tool_calls:
                meta["tool_calls"] = tool_calls
            if reasoning_parts:
                meta["reasoning_parts"] = reasoning_parts
            messages.append(Message(role=role, content=content, timestamp=ts, metadata=meta))
        return messages

    def _history_to_messages(self, entries: list[dict]) -> list[Message]:
        messages = []
        for entry in entries:
            display = entry.get("display", "")
            ts = entry.get("timestamp", 0)
            pasted = entry.get("pastedContents", {})
            if pasted:
                extra = []
                for pid, pdata in pasted.items():
                    if isinstance(pdata, dict):
                        extra.append(pdata.get("content", ""))
                if extra:
                    display = display + "\n" + "\n".join(extra)

            # Claude history only stores user prompts, not assistant responses
            messages.append(Message(role="user", content=display, timestamp=ts))
        return messages

    def write_session(self, session: Session, messages: list[Message]) -> str:
        import datetime

        now = datetime.datetime.now(datetime.timezone.utc)
        now_ms = int(now.timestamp() * 1000)
        version = session.metadata.get("version", "2.1.153")
        cwd = session.cwd or session.project or os.getcwd()

        # 1. Session metadata stub (~/.claude/sessions/<pid>.json)
        pid = abs(hash(session.id)) % 9000000 + 1000000
        fpath = self.session_dir / f"{pid}.json"
        fpath.parent.mkdir(parents=True, exist_ok=True)

        metadata = {
            "pid": pid,
            "sessionId": session.id,
            "cwd": cwd,
            "startedAt": now_ms,
            "procStart": str(int(now.timestamp())),
            "version": version,
            "peerProtocol": 1,
            "kind": session.metadata.get("kind", "interactive"),
            "entrypoint": session.metadata.get("entrypoint", "cli"),
        }
        with open(fpath, "w") as f:
            json.dump(metadata, f, indent=2)

        # 2. Resumable conversation transcript
        #    (~/.claude/projects/<encoded-cwd>/<sessionId>.jsonl).
        #    This is what `claude --resume` actually reads, and it preserves
        #    user/assistant roles — history.jsonl alone cannot.
        self._write_project_conversation(session, messages, cwd, version, now_ms)

        # 3. Prompt history for up-arrow recall (user turns only).
        history_file = CLAUDE_HISTORY_FILE
        history_file.parent.mkdir(parents=True, exist_ok=True)
        with open(history_file, "a") as f:
            for msg in messages:
                if msg.role != "user" or not msg.content:
                    continue
                entry = {
                    "display": msg.content,
                    "pastedContents": {},
                    "timestamp": msg.timestamp or now_ms,
                    "project": session.project or cwd,
                    "sessionId": session.id,
                }
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")

        return str(fpath)

    def _write_project_conversation(
        self, session: Session, messages: list[Message], cwd: str, version: str, now_ms: int
    ) -> Path:
        import datetime
        import uuid as _uuid

        proj_dir = self.projects_dir / _encode_project_dir(cwd)
        proj_dir.mkdir(parents=True, exist_ok=True)
        conv_path = proj_dir / f"{session.id}.jsonl"

        def iso(ms: int) -> str:
            ms = ms or now_ms
            d = datetime.datetime.fromtimestamp(ms / 1000, tz=datetime.timezone.utc)
            return d.strftime("%Y-%m-%dT%H:%M:%S.") + f"{d.microsecond // 1000:03d}Z"

        parent_uuid: Optional[str] = None
        lines: list[str] = []
        for msg in messages:
            role = msg.role if msg.role in ("user", "assistant") else "user"
            this_uuid = str(_uuid.uuid4())

            if role == "user":
                message_body = {"role": "user", "content": msg.content}
            else:
                content_blocks: list[dict] = []
                for rp in msg.metadata.get("reasoning_parts", []):
                    if rp:
                        content_blocks.append({"type": "text", "text": rp})
                content_blocks.append({"type": "text", "text": msg.content})
                message_body = {"role": "assistant", "content": content_blocks}

            entry = {
                "parentUuid": parent_uuid,
                "isSidechain": False,
                "type": role,
                "message": message_body,
                "uuid": this_uuid,
                "timestamp": iso(msg.timestamp),
                "userType": "external",
                "entrypoint": "cli",
                "cwd": cwd,
                "sessionId": session.id,
                "version": version,
                "gitBranch": "",
            }
            lines.append(json.dumps(entry, ensure_ascii=False))
            parent_uuid = this_uuid

        with open(conv_path, "w") as f:
            f.write("\n".join(lines) + ("\n" if lines else ""))
        return conv_path


def _user_text(content) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                parts.append(block.get("text", ""))
        return "\n".join(parts).strip()
    return ""


def _is_noise_prompt(text: str) -> bool:
    """Filter slash-commands and harness-injected user turns from previews."""
    stripped = text.lstrip()
    if stripped.startswith("<command-name>") or stripped.startswith("<local-command"):
        return True
    if stripped.startswith("Caveat:") or stripped.startswith("[Request interrupted"):
        return True
    # A bare slash-command like "/model" with no other content.
    if stripped.startswith("/") and "\n" not in stripped and len(stripped) < 40:
        return True
    return False


def _encode_project_dir(cwd: str) -> str:
    """Encode a working directory the way claude-code names project folders:
    every '/', '.' and '_' becomes '-' (e.g. /home/u/my_app -> -home-u-my-app)."""
    encoded = cwd or "unknown"
    for ch in ("/", ".", "_"):
        encoded = encoded.replace(ch, "-")
    return encoded or "unknown"


def _load_history() -> dict[str, list[dict]]:
    messages_by_session: dict[str, list[dict]] = {}
    hfile = CLAUDE_HISTORY_FILE
    if not hfile.exists():
        return messages_by_session
    with open(hfile) as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            sid = entry.get("sessionId", "")
            if not sid:
                continue
            if sid not in messages_by_session:
                messages_by_session[sid] = []
            messages_by_session[sid].append(entry)
    return messages_by_session


def _parse_timestamp(ts: str | int) -> int:
    if isinstance(ts, int):
        return ts
    if isinstance(ts, str) and ts:
        import datetime
        try:
            dt = datetime.datetime.fromisoformat(ts.replace("Z", "+00:00"))
            return int(dt.timestamp() * 1000)
        except (ValueError, TypeError):
            pass
    return 0
