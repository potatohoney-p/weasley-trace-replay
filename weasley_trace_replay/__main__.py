"""Offline replay, comparison, snapshot creation, and verified-prefix resume."""

import argparse
import contextlib
import json
import sys
import tempfile
from pathlib import Path

from .replay import TraceError, compare, read_events, read_snapshot, replay, resume, snapshot
from .actor_traces import compare_actor_traces
from .policy import compare_with_policy, read_policy


def _write_new_file(path: str, text: str) -> None:
    """Write UTF-8 bytes to a file that must not exist yet; remove it on failure.

    Writing bytes directly avoids shell redirection re-encoding the output (for
    example to UTF-16 in Windows PowerShell 5.1). Existing files are never replaced.
    """
    data = text.encode("utf-8")
    try:
        stream = open(path, "xb")
    except (ValueError, UnicodeError) as exc:
        # NUL names and names the filesystem cannot encode fail before I/O.
        raise TraceError("invalid output path") from exc
    try:
        with stream:
            stream.write(data)
    except BaseException:
        with contextlib.suppress(OSError):
            Path(path).unlink()
        raise


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    replay_parser = commands.add_parser("replay")
    replay_parser.add_argument("trace")
    replay_parser.add_argument("--allow-partial", action="store_true")
    replay_parser.add_argument("--report-format", choices=("json", "jsonl"), default="json",
                               help="jsonl uses temporary disk history and incremental observations")
    diff_parser = commands.add_parser("diff")
    diff_parser.add_argument("baseline")
    diff_parser.add_argument("candidate")
    diff_parser.add_argument("--allow-partial", action="store_true")
    comparison = diff_parser.add_mutually_exclusive_group()
    comparison.add_argument("--policy", help="strict JSON absolute token tolerance policy")
    comparison.add_argument("--actor-traces", action="store_true",
                            help="also require exact recorded actor-local event sequences")
    snapshot_parser = commands.add_parser("snapshot", help="snapshot a valid nonempty prefix to stdout")
    snapshot_parser.add_argument("prefix")
    snapshot_parser.add_argument("--output", help="write the snapshot as UTF-8 to this new file instead of "
                                                  "stdout; an existing path is rejected")
    resume_parser = commands.add_parser("resume", help="verify the full prefix, then append a suffix")
    resume_parser.add_argument("snapshot")
    resume_parser.add_argument("prefix")
    resume_parser.add_argument("suffix")
    resume_parser.add_argument("--allow-partial", action="store_true")
    for command_parser in (replay_parser, diff_parser, resume_parser):
        command_parser.add_argument("--report-version", type=int, choices=(1, 2), default=1,
                                    help="v2 distinguishes unrecorded from recorded zero usage")
    args = parser.parse_args(argv)
    try:
        if args.command == "replay" and args.report_format == "jsonl":
            if args.report_version != 1:
                raise TraceError("incremental reports support only report version 1")
            # Default commands do not import or initialize SQLite.
            from .sqlite_history import HistoryStorageError, SQLiteReplayState
            try:
                with tempfile.TemporaryDirectory(prefix="weasley-replay-") as directory:
                    with SQLiteReplayState(Path(directory) / "history.sqlite") as state:
                        state.extend(read_events(args.trace))
                        stream = state.iter_report(allow_partial=args.allow_partial)
                        try:
                            for record in stream:
                                if record.get("complete") is True:
                                    terminal = record
                                else:
                                    print(json.dumps(record, sort_keys=True))
                        finally:
                            stream.close()
                # Owned storage must close successfully before completion.
                print(json.dumps(terminal, sort_keys=True))
                return 0
            except HistoryStorageError as exc:
                raise TraceError("temporary replay history failed") from exc
        if args.command == "replay":
            result = replay(read_events(args.trace), allow_partial=args.allow_partial, report_version=args.report_version)
        elif args.command == "snapshot":
            result = snapshot(read_events(args.prefix))
            if args.output is not None:
                _write_new_file(args.output, json.dumps(result, sort_keys=True, indent=2) + "\n")
                return 0
        elif args.command == "resume":
            result = resume(read_snapshot(args.snapshot), read_events(args.prefix),
                            read_events(args.suffix), allow_partial=args.allow_partial, report_version=args.report_version)
        elif args.command == "diff" and args.actor_traces:
            if args.report_version != 1:
                raise TraceError("actor traces support only report version 1")
            result = compare_actor_traces(read_events(args.baseline), read_events(args.candidate),
                                          allow_partial=args.allow_partial)
        else:
            left = replay(read_events(args.baseline), allow_partial=args.allow_partial, report_version=args.report_version)
            right = replay(read_events(args.candidate), allow_partial=args.allow_partial, report_version=args.report_version)
            result = (compare(left, right) if args.policy is None else
                      compare_with_policy(left, right, read_policy(args.policy)))
        print(json.dumps(result, sort_keys=True, indent=2))
        return 1 if result.get("equivalent") is False else 0
    except (TraceError, OSError):
        # OS messages can contain paths; payloads can contain arbitrary strings.
        # Keep the CLI error contract content-free. Library users retain diagnostics.
        print(json.dumps({"error": "invalid_or_unreadable_trace"}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
