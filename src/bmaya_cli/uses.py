"""The tags of one call: the command and the names of its options, all taken from the parser.

Nothing the caller typed goes into a tag.
"""

import argparse
from collections.abc import Sequence

from bmaya_cli.refusals import GLOBAL_OPTIONS


def uses_of(command: argparse.ArgumentParser, name: str, argv: Sequence[str]) -> list[str]:
    """`command` is the parser of the subcommand `name`; `argv` has parsed without errors."""
    if not command.get_default("counted"):
        return []
    tags = [name]
    for word in argv:
        if word == "--":
            break
        action = _action(command, word)
        option = _long_name(action) if action is not None else ""
        tag = f"{name} {option}"
        if option and option not in GLOBAL_OPTIONS and tag not in tags:
            tags.append(tag)
    return tags


def countable(parser: argparse.ArgumentParser) -> dict[str, list[str]]:
    """Every command whose use is counted, with the options that can be."""
    commands = {}
    for name, command in parser.commands.items():  # type: ignore[attr-defined]
        if not command.get_default("counted"):
            continue
        skipped = (*GLOBAL_OPTIONS, *(command.get_default("uncounted_options") or ()))
        commands[name] = [
            option
            for action in command._actions
            if action.help != argparse.SUPPRESS
            if (option := _long_name(action)) and option not in skipped
        ]
    return commands


def _long_name(action: argparse.Action) -> str:
    return next((option for option in action.option_strings if option.startswith("--")), "")


def _action(command: argparse.ArgumentParser, word: str) -> argparse.Action | None:
    """The option a word names, the way argparse reads it: whole, shortened, or a short one
    with its value attached."""
    if not word.startswith("-"):
        return None
    options = command._option_string_actions
    name = word.partition("=")[0]
    if name in options:
        return options[name]
    if not name.startswith("--"):
        return options.get(name[:2])
    matching = {options[option] for option in options if option.startswith(name)}
    return matching.pop() if len(matching) == 1 else None
