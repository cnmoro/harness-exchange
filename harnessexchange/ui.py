from harnessexchange.models import Session


def _truncate(text: str, max_len: int) -> str:
    if len(text) > max_len:
        return text[: max_len - 1] + "…"
    return text


def _format_preview(text: str, max_len: int = 80) -> str:
    if not text:
        return "(empty)"
    single = text.replace("\n", " ").replace("\r", " ").strip()
    return _truncate(single, max_len)


def interactive_select(sessions: list[Session], source_name: str):
    try:
        import questionary as _q
    except ImportError:
        return _fallback_select(sessions, source_name)

    choices = []
    for s in sessions:
        first = _format_preview(s.first_message_preview, 60)
        last = _format_preview(s.last_message_preview, 60)
        label = (
            f"{_truncate(s.title or s.id, 50):50s} "
            f"┃ {first:60s} ┃ {last:60s}"
        )
        choices.append(_q.Choice(title=label.strip(), value=s))

    selected = _q.select(
        message=f"Select a session from {source_name}:",
        choices=choices,
        use_indicator=True,
        instruction="(use ↑↓ to navigate, Enter to select)",
    ).ask()

    return selected


def _fallback_select(sessions: list[Session], source_name: str):
    print(f"\nRecent sessions from {source_name}:")
    print(f"{'#':>3}  {'Title':50s}  {'First message':60s}  {'Last message':60s}")
    print("-" * 180)
    for i, s in enumerate(sessions, 1):
        first = _format_preview(s.first_message_preview, 60)
        last = _format_preview(s.last_message_preview, 60)
        print(f"{i:>3}) {_truncate(s.title or s.id, 50):50s}  {first:60s}  {last:60s}")
    print()

    while True:
        try:
            choice = input(f"Enter session number (1-{len(sessions)}) or q to quit: ").strip()
            if choice.lower() in ("q", "quit", ""):
                return None
            idx = int(choice) - 1
            if 0 <= idx < len(sessions):
                return sessions[idx]
            print(f"Invalid choice. Enter 1-{len(sessions)}")
        except EOFError:
            return None
        except ValueError:
            print(f"Invalid choice. Enter 1-{len(sessions)}")
