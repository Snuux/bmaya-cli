"""logs/refused.log: the calls that ended before a Maya command was journaled.

Nothing the caller typed goes in, except the names of options and a plain word guessed as a
command. Every message is our own literal or built from argument names of the parser.
"""

import argparse
import re
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from bmaya_cli.client import BridgeCommandError, BridgeConnectionError
from bmaya_cli.contents import ModelFileError
from bmaya_cli.identity import client_label, sanitize
from bmaya_cli.logfile import append
from bmaya_cli.sessions import MayaStarting, SessionError, bmaya_home

REFUSED_LOG = "refused.log"
MAX_WORD = 40
MAX_OPTIONS = 5
GLOBAL_OPTIONS = ("--session", "--client", "--wait", "--version", "--help", "-h")
OPTION = re.compile(r"--[a-z][a-z-]{0,30}|-[A-Za-z]")
PLAIN_WORD = re.compile(r"[A-Za-z0-9_-]+")
# Bridge errors that come back before the bridge writes the command into its journal.
NOT_JOURNALED = ("Unauthorized", "UnknownCommand", "BadRequest")
UNKNOWN_COMMAND = "unknown command"


def path() -> Path:
    return bmaya_home() / "logs" / REFUSED_LOG


def note_usage(prog: str, message: str, argv: Sequence[str]) -> None:
    """An argparse refusal; `message` is argparse's own text, which quotes what was typed."""
    words = prog.split()
    command = words[1] if len(words) > 1 else ""
    options: list[str] = []
    text = "usage error"

    guess = re.match(r"argument COMMAND: invalid choice: '(.*)' \(choose from ", message, re.S)
    argument = re.match(r"argument (\S+): (.*)", message, re.S)
    ambiguous = re.match(r"ambiguous option: (\S+)", message)
    if guess:
        text = UNKNOWN_COMMAND
        command, options = _guessed(guess[1], argv)
    elif argument:
        name, rest = argument[1], argument[2]
        kept = re.fullmatch(r"not allowed with argument \S+|expected [\w ]+ arguments?", rest)
        if kept:
            text = f"argument {name}: {rest}"
        elif rest.startswith("invalid choice: "):
            text = f"argument {name}: invalid choice"
        else:
            text = f"argument {name}: invalid value"
    elif ambiguous:
        options = _option_names([ambiguous[1]])
        text = " ".join(["ambiguous option", *options])
    elif message.startswith("the following arguments are required: "):
        text = message
    elif message == "pass the code once: as CODE or after -c":
        text = message

    _write(label_of(argv), command, "usage", text, options)


def note_unrecognized(prog: str, extra: Sequence[str], argv: Sequence[str]) -> None:
    words = prog.split()
    command = words[1] if len(words) > 1 else ""
    options = _option_names(extra)
    text = " ".join(["unrecognized option", *options]) if options else "unrecognized argument"
    _write(label_of(argv), command, "usage", text, options)


def note_failure(args: argparse.Namespace, error: Exception, sent: bool) -> None:
    """A failure of a command that parsed; `sent` says that a Maya got it and journaled it."""
    if isinstance(error, BridgeCommandError):
        if error.type not in NOT_JOURNALED:
            return
        kind, text = "bridge", error.type
    elif sent:
        return
    elif isinstance(error, MayaStarting):
        kind, text = "starting", "Maya is starting"
    elif isinstance(error, SessionError):
        kind, text = "session", error.logged
    elif isinstance(error, BridgeConnectionError):
        kind, text = "connection", "could not talk to Maya"
    elif isinstance(error, ModelFileError):
        kind, text = "file", "the model file could not be read"
    elif isinstance(error, OSError):
        kind, text = "os", type(error).__name__
    else:
        # Imported here: `commands` imports this module when a command fails.
        from bmaya_cli.commands import EXIT_USAGE, CommandFailed

        if not isinstance(error, CommandFailed) or error.logged is None:
            return
        kind = "usage" if error.code == EXIT_USAGE else "error"
        text = error.logged or "refused"
    client = sanitize(getattr(args, "client", "") or "") or client_label()
    _write(client, args.command, kind, text, [])


def _option_names(words: Sequence[str]) -> list[str]:
    names = [word.partition("=")[0] for word in words]
    return [name for name in names if OPTION.fullmatch(name)][:MAX_OPTIONS]


def _guessed(word: str, argv: Sequence[str]) -> tuple[str, list[str]]:
    """The word taken for a command, unless it may be the value of an option that is not ours."""
    before = argv[: argv.index(word)] if word in argv else []
    strange = [
        item
        for item in before
        if item.startswith("-") and item.partition("=")[0] not in GLOBAL_OPTIONS
    ]
    if strange:
        return "", _option_names(strange)
    if not PLAIN_WORD.fullmatch(word):
        return "", []
    return word[:MAX_WORD], []


def label_of(argv: Sequence[str]) -> str:
    for index, word in enumerate(argv):
        name, equals, value = word.partition("=")
        if name != "--client":
            continue
        if not equals:
            value = argv[index + 1] if index + 1 < len(argv) else ""
        if sanitize(value):
            return sanitize(value)
    return client_label()


def _write(client: str, command: str, kind: str, message: str, options: list[str]) -> None:
    record: dict[str, Any] = {
        "t": datetime.now().isoformat(timespec="milliseconds"),
        "client": client,
    }
    if command:
        record["command"] = command
    record["kind"] = kind
    record["message"] = message
    if options:
        record["options"] = options
    append(path(), record)
