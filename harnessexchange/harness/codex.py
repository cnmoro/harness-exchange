import json
import os
from pathlib import Path
from typing import Optional

from harnessexchange.harness.base import Harness
from harnessexchange.models import Message, Session


CODEX_SESSION_DIR = Path.home() / ".codex" / "sessions"


class CodexHarness(Harness):
    @property
    def name(self) -> str:
        return "codex"

    @property
    def session_dir(self) -> Path:
        return CODEX_SESSION_DIR

    def _discover_files(self) -> list[tuple[Path, float]]:
        results = []
        base = self.session_dir
        if not base.exists():
            return results
        for year_dir in sorted(base.iterdir(), reverse=True):
            if not year_dir.is_dir():
                continue
            for month_dir in sorted(year_dir.iterdir(), reverse=True):
                if not month_dir.is_dir():
                    continue
                for day_dir in sorted(month_dir.iterdir(), reverse=True):
                    if not day_dir.is_dir():
                        continue
                    for f in sorted(day_dir.iterdir(), reverse=True):
                        if f.suffix == ".jsonl":
                            results.append((f, f.stat().st_mtime))
        results.sort(key=lambda x: x[1], reverse=True)
        return results

    def list_sessions(self, limit: int = 15) -> list[Session]:
        sessions = []
        for fpath, mtime in self._discover_files():
            if len(sessions) >= limit:
                break
            session = self._parse_session_file(fpath, mtime)
            if session is not None:
                sessions.append(session)
        return sessions

    def _parse_session_file(self, fpath: Path, mtime: float) -> Optional[Session]:
        try:
            with open(fpath) as f:
                first_line = f.readline().strip()
                if not first_line:
                    return None
                meta = json.loads(first_line)
                if meta.get("type") != "session_meta":
                    return None
                payload = meta.get("payload", {})

                session_id = payload.get("id", fpath.stem.replace("rollout-", ""))
                created_at = _parse_timestamp(payload.get("timestamp", ""))
                cwd = payload.get("cwd", "")
                model_provider = payload.get("model_provider", "")
                model_str = payload.get("model", "") or payload.get("model_provider", "")

                first_preview, last_preview = self._scan_previews(fpath)

                title = first_preview[:80].replace("\n", " ").replace("\r", " ") if first_preview else session_id

                try:
                    updated_at = int(fpath.stat().st_mtime * 1000)
                except Exception:
                    updated_at = created_at

                return Session(
                    id=session_id,
                    title=title,
                    cwd=cwd,
                    created_at=created_at,
                    updated_at=updated_at,
                    first_message_preview=first_preview,
                    last_message_preview=last_preview,
                    model=model_provider,
                    metadata={"model_provider": model_provider},
                )
        except Exception:
            return None

    def read_session(self, session_id: str) -> Optional[tuple[Session, list[Message]]]:
        for fpath, mtime in self._discover_files():
            s = self._parse_session_file(fpath, mtime)
            if s is not None and s.id == session_id:
                messages = self._read_messages(fpath)
                return s, messages
        return None

    def _scan_previews(self, fpath: Path) -> tuple[str, str]:
        """Cheaply find the first and last *real* user message for listing.

        Skips Codex's injected developer/system prompts and synthetic context
        blocks (AGENTS.md, <environment_context>, etc.) so the title/preview
        reflect what the user actually typed.
        """
        first = ""
        last = ""
        with open(fpath) as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if entry.get("type") != "response_item":
                    continue
                payload = entry.get("payload", {})
                if not isinstance(payload, dict) or payload.get("type") != "message":
                    continue
                if payload.get("role") != "user":
                    continue
                content = _extract_user_content(payload)
                if not content:
                    continue
                if not first:
                    first = content[:150]
                last = content[:150]
        return first, last

    def _read_messages(self, fpath: Path) -> list[Message]:
        """Read the full conversation, dropping system/injected noise and
        attaching tool calls to the assistant turn that produced them."""
        messages: list[Message] = []
        pending_tools: list[dict] = []
        tool_by_id: dict[str, dict] = {}

        def flush_tools_into(msg: Message) -> None:
            if pending_tools:
                msg.metadata.setdefault("tool_calls", []).extend(pending_tools)
                pending_tools.clear()
                tool_by_id.clear()

        with open(fpath) as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if entry.get("type") != "response_item":
                    continue
                payload = entry.get("payload", {})
                if not isinstance(payload, dict):
                    continue
                ptype = payload.get("type")
                ts = _parse_timestamp(entry.get("timestamp", ""))

                if ptype in ("function_call", "custom_tool_call"):
                    call_id = payload.get("call_id", "")
                    raw_input = payload.get("arguments", payload.get("input", ""))
                    tc = {
                        "callID": call_id,
                        "tool": payload.get("name", ""),
                        "input": _parse_tool_input(raw_input),
                        "output": "",
                    }
                    pending_tools.append(tc)
                    if call_id:
                        tool_by_id[call_id] = tc
                    continue

                if ptype in ("function_call_output", "custom_tool_call_output"):
                    call_id = payload.get("call_id", "")
                    tc = tool_by_id.get(call_id)
                    if tc is not None:
                        tc["output"] = _stringify_output(payload.get("output", ""))
                    continue

                if ptype != "message":
                    continue

                role = payload.get("role", "")
                # Drop Codex's system prompt / instruction turns entirely.
                if role not in ("user", "assistant"):
                    continue

                if role == "user":
                    content = _extract_user_content(payload)
                else:
                    content = _extract_content(payload)

                # A user turn that was only injected context (now filtered to
                # empty) carries no real content — skip it.
                if role == "user" and not content:
                    continue

                msg = Message(
                    role=role,
                    content=content,
                    timestamp=ts,
                    metadata={"timestamp_str": entry.get("timestamp", "")},
                )
                if role == "assistant":
                    flush_tools_into(msg)
                messages.append(msg)

        # Any trailing tool calls (no assistant message followed) attach to the
        # last assistant turn so they aren't lost.
        if pending_tools:
            for msg in reversed(messages):
                if msg.role == "assistant":
                    flush_tools_into(msg)
                    break
        return messages

    def write_session(self, session: Session, messages: list[Message]) -> str:
        import datetime

        now = datetime.datetime.now(datetime.timezone.utc)
        ymd = now.strftime("%Y/%m/%d")
        day_dir = self.session_dir / ymd
        day_dir.mkdir(parents=True, exist_ok=True)

        sid = session.id
        ts_str = now.strftime("%Y-%m-%dT%H-%M-%S")
        fname = f"rollout-{ts_str}-{sid}.jsonl"
        fpath = day_dir / fname

        with open(fpath, "w") as f:
            meta_payload = {
                "id": sid,
                "timestamp": now.strftime("%Y-%m-%dT%H:%M:%S.") + f"{now.microsecond // 1000:03d}Z",
                "cwd": session.cwd,
                "originator": "harnessexchange",
                "cli_version": "0.0.0",
                "source": "cli",
            }
            meta_line = json.dumps(
                {"timestamp": meta_payload["timestamp"], "type": "session_meta", "payload": meta_payload}
            )
            f.write(meta_line + "\n")

            for i, msg in enumerate(messages):
                role = msg.role
                entry_ts = msg.metadata.get("timestamp_str", "")
                if not entry_ts:
                    d = datetime.datetime.fromtimestamp(msg.timestamp / 1000, tz=datetime.timezone.utc)
                    entry_ts = d.strftime("%Y-%m-%dT%H:%M:%S.") + f"{d.microsecond // 1000:03d}Z"

                content_blocks = [{"type": "text", "text": msg.content}]
                payload = {
                    "type": "message",
                    "role": role,
                    "content": content_blocks,
                }
                line = json.dumps(
                    {"timestamp": entry_ts, "type": "response_item", "payload": payload},
                    ensure_ascii=False,
                )
                f.write(line + "\n")

        return str(fpath)


def _parse_timestamp(ts_str: str) -> int:
    if not ts_str:
        return 0
    import datetime as _dt
    import re
    m = re.match(r"(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}:\d{2})\.?(\d*)?", ts_str)
    if m:
        try:
            dt = _dt.datetime.strptime(f"{m.group(1)} {m.group(2)}", "%Y-%m-%d %H:%M:%S")
            dt = dt.replace(tzinfo=_dt.timezone.utc)
            ms_str = m.group(3) or ""
            ms = int(ms_str.ljust(3, "0")[:3]) if ms_str else 0
            return int(dt.timestamp() * 1000) + ms
        except ValueError:
            pass
    try:
        return int(float(ts_str))
    except (ValueError, TypeError):
        return 0


def _extract_content(payload: dict) -> str:
    content = payload.get("content", "")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        texts = []
        for item in content:
            if isinstance(item, dict):
                texts.append(item.get("text", ""))
        return "\n".join(texts)
    return str(content) if content else ""


# Prefixes Codex injects into synthetic "user" turns (project instructions,
# environment context, harness directives). These are not things the user typed.
_SYNTHETIC_USER_PREFIXES = (
    "<environment_context>",
    "<permissions instructions>",
    "<collaboration_mode>",
    "<personality_spec>",
    "<skills_instructions>",
    "<user_instructions>",
    "# AGENTS.md instructions",
    "<INSTRUCTIONS>",
)


def _is_synthetic_block(text: str) -> bool:
    stripped = text.lstrip()
    return any(stripped.startswith(p) for p in _SYNTHETIC_USER_PREFIXES)


def _extract_user_content(payload: dict) -> str:
    """Extract a user message's text, dropping Codex-injected context blocks."""
    content = payload.get("content", "")
    if isinstance(content, str):
        return "" if _is_synthetic_block(content) else content
    if isinstance(content, list):
        texts = []
        for item in content:
            if not isinstance(item, dict):
                continue
            text = item.get("text", "")
            if text and not _is_synthetic_block(text):
                texts.append(text)
        return "\n".join(texts)
    return str(content) if content else ""


def _parse_tool_input(raw) -> dict:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                return parsed
            return {"value": parsed}
        except json.JSONDecodeError:
            return {"raw": raw}
    return {}


def _stringify_output(out) -> str:
    if isinstance(out, str):
        return out
    if isinstance(out, dict):
        if "output" in out:
            return _stringify_output(out["output"])
        return json.dumps(out, ensure_ascii=False)
    return str(out) if out else ""
