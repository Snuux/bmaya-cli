import argparse
import shlex
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from bmaya_cli.commands import EXIT_OK, EXIT_RETRY, EXIT_USAGE, CommandFailed, report_failure, usage
from bmaya_cli.sessions import MayaStarting

PLAIN_TEXT = frozenset({"guide", "doctor", "logs", "install", "uninstall", "demo"})


@dataclass
class Step:
    number: int
    line: str
    args: argparse.Namespace


def split(line: str) -> list[str]:
    """Shell-like words, but a backslash stays itself so Windows paths survive."""
    lexer = shlex.shlex(line, posix=True)
    lexer.whitespace_split = True
    lexer.escape = ""
    lexer.commenters = ""
    return list(lexer)


def read_steps(args: argparse.Namespace) -> str:
    if args.file:
        try:
            return Path(args.file).read_text(encoding="utf-8-sig")
        except OSError as exc:
            raise CommandFailed(
                f"Cannot read {args.file}: {exc}", logged="cannot read the -f file"
            ) from exc
    if sys.stdin is None or sys.stdin.isatty():
        raise usage(
            "No steps to run.",
            "Write one bmaya command per line into a file: bmaya batch -f steps.txt",
        )
    return sys.stdin.read().lstrip("﻿")


def bad_line(number: int, line: str, why: str, logged: str | None) -> CommandFailed:
    return CommandFailed(
        f"Line {number} ({line}) {why}, so nothing was run.",
        hint="Fix that line and run the batch again.",
        code=EXIT_USAGE,
        logged=logged,
    )


def parse_line(parser: argparse.ArgumentParser, number: int, line: str, given: list[str]) -> Step:
    try:
        words = split(line)
    except ValueError as exc:
        raise bad_line(
            number, line, f"does not parse: {exc}", logged="a batch line does not parse"
        ) from exc
    if words[0] == "bmaya":
        words = words[1:]
    try:
        args = parser.parse_args([*given, *words])
    except SystemExit as exc:
        # The parser has logged why.
        raise bad_line(
            number,
            line,
            "does not parse (the reason is above)",
            logged=None,
        ) from exc
    if args.command is None:
        raise bad_line(
            number,
            line,
            "names no command",
            logged="a batch line names no command",
        )
    if args.command == "batch":
        raise bad_line(
            number,
            line,
            "is a batch inside a batch",
            logged="a batch inside a batch",
        )
    if args.command in PLAIN_TEXT:
        raise bad_line(
            number,
            line,
            "prints plain text, not a line of JSON",
            logged="a batch line prints plain text",
        )
    if args.command == "exec" and not args.file and args.code in ("", "-"):
        raise bad_line(
            number,
            line,
            "would read its code from stdin, which holds the steps",
            logged="a batch line reads code from stdin",
        )
    return Step(number, line, args)


def parse_steps(text: str, given: list[str]) -> list[Step]:
    from bmaya_cli.cli import build_parser

    parser = build_parser()
    steps = []
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if line and not line.startswith("#"):
            steps.append(parse_line(parser, number, line, given))
    if not steps:
        raise usage("The batch holds no command.", "")
    return steps


def lines_of(steps: list[Step]) -> str:
    if len(steps) == 1:
        return f"line {steps[0].number}"
    return f"{len(steps)} lines, {steps[0].number} to {steps[-1].number}"


def cmd_batch(args: argparse.Namespace) -> int:
    given = [
        *(["--session", args.session] if args.session else []),
        *(["--client", args.client] if args.client else []),
        "--wait",
        f"{args.wait:g}",
    ]
    steps = parse_steps(read_steps(args), given)
    deadline = args.started + args.wait
    for index, step in enumerate(steps):
        rest = steps[index + 1 :]
        if index and time.monotonic() >= deadline:
            raise CommandFailed(
                f"--wait ran out after line {steps[index - 1].number}; nothing of this batch "
                "is running in Maya now.",
                hint=f"Run the rest ({lines_of(steps[index:])}) as a new batch; there is "
                "nothing to `bmaya wait` for.",
                code=EXIT_RETRY,
            )
        step.args.started = args.started
        starting = False
        try:
            code = step.args.run(step.args)
        except Exception as error:
            code = report_failure(error, step.args)
            if code is None:
                raise
            starting = isinstance(error, MayaStarting)
        if code == EXIT_OK:
            continue
        if starting:
            print(
                f"batch: line {step.number} was not run; run it and the rest as a new batch.",
                file=sys.stderr,
            )
        elif code == EXIT_RETRY:
            after = f"; then run the rest ({lines_of(rest)}) as a new batch" if rest else ""
            print(
                f"batch: line {step.number} ({step.line}) is still running in Maya: "
                f"`bmaya wait` prints its result{after}.",
                file=sys.stderr,
            )
        else:
            not_run = f"; not run: {lines_of(rest)}" if rest else ""
            print(f"batch: stopped at line {step.number} ({step.line}){not_run}.", file=sys.stderr)
        return code
    return EXIT_OK
