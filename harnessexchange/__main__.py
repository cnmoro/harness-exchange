import argparse
import sys

from harnessexchange import ui
from harnessexchange.harness import get_harness, HARNESS_MAP


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Exchange sessions between codex, opencode, and claude-code"
    )
    parser.add_argument(
        "--from",
        dest="from_",
        required=True,
        choices=list(HARNESS_MAP.keys()),
        help="Source harness",
    )
    parser.add_argument(
        "--to",
        required=True,
        choices=list(HARNESS_MAP.keys()),
        help="Target harness",
    )
    parser.add_argument(
        "--session-id",
        help="Session ID to exchange (skip interactive selection)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=15,
        help="Number of recent sessions to show (default: 15)",
    )
    parser.add_argument(
        "--non-interactive",
        action="store_true",
        help="Skip interactive selection (requires --session-id)",
    )

    args = parser.parse_args()

    if args.non_interactive and not args.session_id:
        parser.error("--non-interactive requires --session-id")

    if args.from_ == args.to:
        print(f"Source and target are the same: {args.from_}. Nothing to do.")
        sys.exit(0)

    source = get_harness(args.from_)
    target = get_harness(args.to)

    if args.session_id:
        result = source.read_session(args.session_id)
        if result is None:
            print(f"Session '{args.session_id}' not found in {args.from_}.", file=sys.stderr)
            sys.exit(1)
        session, messages = result
    elif args.non_interactive:
        print("Session not found.", file=sys.stderr)
        sys.exit(1)
    else:
        sessions = source.list_sessions(limit=args.limit)
        if not sessions:
            print(f"No sessions found in {args.from_}.", file=sys.stderr)
            sys.exit(1)

        selected = ui.interactive_select(sessions, source.name)
        if selected is None:
            print("No session selected.", file=sys.stderr)
            sys.exit(1)

        result = source.read_session(selected.id)
        if result is None:
            print(f"Failed to read session '{selected.id}'.", file=sys.stderr)
            sys.exit(1)
        session, messages = result

    target.write_session(session, messages)
    print(f"Session '{session.title}' transferred from {args.from_} to {args.to}.")
    sys.exit(0)


if __name__ == "__main__":
    main()
