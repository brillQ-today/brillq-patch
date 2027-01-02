"""Command line interface: ``brillq-patch apply``, ``brillq-patch check`` and ``brillq-patch undo``."""

from __future__ import annotations

import argparse
import contextlib
import json
import sys
from pathlib import Path

from . import __version__
from ._console import echo, report_option, run_cli, save_report
from .apply import apply_to_dir
from .model import Options, PatchParseError, PatchResult, Reason, counted
from .undo import Backup, UndoError


def _read_patch(source: str) -> str:
    """The patch with its line ends as they are, read as UTF-8 whatever encoding the system uses."""
    if source == "-":
        stream = getattr(sys.stdin, "buffer", None)
        if stream is None:
            return sys.stdin.read()
        data = stream.read()
    else:
        data = Path(source).read_bytes()
    try:
        return str(data, "utf-8")
    except UnicodeDecodeError:  # a diff of files in another encoding, which only fits byte for byte
        return str(data, "utf-8", "surrogateescape")


def _share(value: str) -> float:
    number = float(value)
    if not 0 <= number <= 1:
        raise argparse.ArgumentTypeError(f"{value} is not between 0 and 1")
    return number


def _texts(root: str, result: PatchResult) -> dict[str, str]:
    """The current text of the files a patch names, leaving out what cannot be read."""
    texts = {}
    for file in result.files:
        if file.path and file.reason is not Reason.UNSAFE_PATH:
            with contextlib.suppress(OSError, ValueError):
                texts[file.path] = Path(root, file.path).read_text(encoding="utf-8")
    return texts


def _options(args: argparse.Namespace) -> Options:
    return Options(
        mode="exact" if args.exact else "repair",
        min_confidence=args.min_confidence,
        fuzzy=not args.no_fuzzy,
        min_similarity=args.min_similarity,
        trust_line_numbers=args.trust_line_numbers,
        trust_indentation=args.trust_indentation,
        allow_git_dir=args.allow_git_dir,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="brillq-patch",
        description="Apply edits written by language models: unified diff, SEARCH/REPLACE "
        "blocks or *** Begin Patch. Nothing is written unless every change fits exactly one place.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    report_option(sub.add_parser("demo", help="a short tour on built-in sample data, no setup needed"))
    for name, help_text in (
        ("apply", "apply a patch to files under --root"),
        ("check", "report what a patch would do without writing anything"),
    ):
        cmd = sub.add_parser(name, help=help_text)
        cmd.add_argument("patch", nargs="?", default="-", help="patch file, or - for stdin")
        cmd.add_argument("--root", default=".", help="project directory (default: current)")
        cmd.add_argument("--path", help="file to patch when the patch names none")
        cmd.add_argument("--json", action="store_true", help="print the result as JSON")
        cmd.add_argument("--exact", action="store_true",
                         help="repair nothing: the patch has to be well formed and to fit byte for byte")
        cmd.add_argument("--min-confidence", type=_share, default=0.0, metavar="SHARE",
                         help="reject repaired changes that are less certain, from 0 to 1 (default 0)")
        cmd.add_argument("--no-fuzzy", action="store_true", help="disable similarity matching")
        cmd.add_argument("--min-similarity", type=_share, default=0.9,
                         help="minimum similarity for fuzzy matching (default 0.9)")
        cmd.add_argument("--trust-line-numbers", action="store_true",
                         help="place hunks without context at their header line number")
        cmd.add_argument("--trust-indentation", action="store_true",
                         help="take lines that stand in the file exactly as shown, even when they also "
                              "stand elsewhere with other white space")
        cmd.add_argument("--allow-git-dir", action="store_true",
                         help="allow changes inside the .git directory")
        report_option(cmd)
        if name == "apply":
            cmd.add_argument("--dry-run", action="store_true", help="same as check")
            cmd.add_argument("--partial", action="store_true",
                             help="write the files that succeeded even if others were rejected")
            cmd.add_argument("--backup", metavar="FILE",
                             help="keep every file as it was before, so that brillq-patch undo FILE takes the patch back")
    undo = sub.add_parser("undo", help="take a patch back that was applied with --backup")
    undo.add_argument("backup", metavar="FILE", help="the file that apply --backup has written")
    undo.add_argument("--root", help="project directory, when it has moved since")
    return parser


def _undo(path: str, root: str | None) -> int:
    try:
        names = Backup.load(path, root).restore()
    except UndoError as error:
        echo(f"brillq-patch: {error}", file=sys.stderr)
        return 1
    for name in names:
        echo(f"{name}: as it was before the patch.")
    echo(f"The patch is taken back, {counted(len(names), 'file')} restored." if names else "Nothing to take back: every file is as it was before the patch.")
    return 0


def _main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "undo":
        return _undo(args.backup, args.root)
    text = _read_patch(args.patch)
    dry_run = args.command == "check" or getattr(args, "dry_run", False)
    before: dict[str, str] = {}
    try:
        if args.report:  # the files as they are before the change
            plan = apply_to_dir(args.root, text, _options(args), dry_run=True, default_path=args.path)
            before = _texts(args.root, plan)
        result = apply_to_dir(
            args.root,
            text,
            _options(args),
            dry_run=dry_run,
            partial=getattr(args, "partial", False),
            default_path=args.path,
            backup=getattr(args, "backup", None),
        )
    except PatchParseError as error:
        if args.json:
            echo(json.dumps({"ok": False, "error": str(error)}))
        else:
            echo(f"brillq-patch: {error}", file=sys.stderr)
        return 2
    if args.json:
        echo(json.dumps(result.to_dict(), indent=2))
    else:
        echo(result.feedback())
    if args.report:  # after the answer: when the report cannot be saved, it is known what has happened to the files
        from . import visual

        save_report(args.report, visual.draw(result, before), visual.report(result, before))
    return 0 if result.ok else 1


def main(argv: list[str] | None = None) -> int:
    """Entry point: welcome screen without arguments, the demo, and messages instead of tracebacks."""
    from . import demo

    return run_cli(_main, "brillq-patch", argv, intro=demo.intro, demo=demo.run)
