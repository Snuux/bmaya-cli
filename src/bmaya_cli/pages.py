"""logs/pages.log: which pages of the manual each client opened, `guide TOPIC` and
`COMMAND --help`.

Only names of ours go in: the parser has taken the topic and the command before a page is noted.
"""

from collections import Counter
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from bmaya_cli.identity import client_label, sanitize
from bmaya_cli.logfile import append
from bmaya_cli.refusals import label_of
from bmaya_cli.sessions import bmaya_home

PAGES_LOG = "pages.log"
WHOLE_GUIDE = "guide all"
# Kinds of `exec` work and the page that explains them.
EXEC_TOPICS = {
    "uv": "uv",
    "skin": "skin",
    "blend shapes": "skin",
    "joints": "bones",
    "keys": "anim",
    "mesh edits": "model",
    "build mesh": "model",
}


def path() -> Path:
    return bmaya_home() / "logs" / PAGES_LOG


def note_guide(topic: str, client: str) -> None:
    _write(sanitize(client) or client_label(), f"guide {topic}".strip())


def note_help(prog: str, argv: Sequence[str]) -> None:
    """`prog` is the parser that printed its help: `bmaya`, or `bmaya views`."""
    _write(label_of(argv), " ".join([*prog.split()[1:], "--help"]))


def topic_of(tag: str) -> str:
    """The page of the manual for one tag of `uses`: `views --style`, `exec: uv`."""
    from bmaya_cli.cli import topic_for

    command, colon, kind = tag.partition(": ")
    return EXEC_TOPICS.get(kind, "") if colon else topic_for(command.split()[0])


def unread(
    records: Sequence[dict[str, Any]], work: dict[str, dict[str, str]]
) -> list[tuple[str, int, int]]:
    """Topic, clients that worked in it, and how many of those opened its page. `work` holds
    when each client last left each tag; work older than the first record says nothing."""
    if not records:
        return []
    first = str(records[0].get("t", ""))
    opened: dict[str, set[str]] = {}
    for record in records:
        opened.setdefault(str(record.get("client")), set()).add(str(record.get("page")))

    worked: Counter[str] = Counter()
    knew: Counter[str] = Counter()
    for client, tags in work.items():
        pages = opened.get(client, set())
        for topic in {topic_of(tag) for tag, last in tags.items() if last >= first} - {""}:
            worked[topic] += 1
            knew[topic] += bool(pages & {f"guide {topic}", WHOLE_GUIDE})
    listed = [(topic, count, knew[topic]) for topic, count in worked.items()]
    return sorted(listed, key=lambda item: (item[2] - item[1], item[0]))


def _write(client: str, page: str) -> None:
    now = datetime.now().isoformat(timespec="milliseconds")
    append(path(), {"t": now, "client": client, "page": page})
