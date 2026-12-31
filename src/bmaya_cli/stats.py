"""`bmaya logs --stats`: what gets in the way of the agents first, then the counts."""

from collections import Counter
from datetime import date, timedelta
from pathlib import Path

from bmaya_cli.execkinds import KINDS
from bmaya_cli.journal import (
    USAGE_FILE,
    CommandStats,
    Day,
    Tally,
    command_stats,
    read_records,
)
from bmaya_cli.pages import PAGES_LOG, unread
from bmaya_cli.refusals import REFUSED_LOG, UNKNOWN_COMMAND
from bmaya_cli.uses import countable

FAILS_OFTEN_RUNS = 3
FAILS_OFTEN_SHARE = 0.1
SLOW_MS = 10_000
USED_OFTEN = 5
USES_SHARE = 0.5
WORTH_LINES = 3
OPTION_COMMANDS = 4
OPTIONS_LISTED = 6
COMMAND_LINES = 12
DAY_LINES = 7
LISTED = 5
PAGES_LISTED = 12


def print_stats(logs: Path, days: int) -> int:
    since = (date.today() - timedelta(days=days - 1)).isoformat()
    stats = command_stats(logs, since)
    commands = stats.commands()
    total = sum(tally.runs for tally in commands.values())
    failed = sum(tally.failed for tally in commands.values())
    crashes = sum(day.crashes for day in stats.days.values())

    crashed = plural(crashes, "Maya crash", "Maya crashes")
    print(
        f"last {plural(days, 'day', 'days')}: {plural(total, 'command', 'commands')}, "
        f"{failed} failed, {crashed}, {plural(stats.sessions, 'journal', 'journals')} "
        f"kept in {logs}"
    )
    if stats.unreadable_usage:
        print(f"{logs / USAGE_FILE} could not be read; its counts are left out")

    if total:
        print_worth_a_look(stats, commands)
        print_commands(commands)
        print_days(stats.days)
        print_exec_kinds(stats.uses())
        print_journals(stats)
    print_pages(logs, since, stats.work)
    print_refusals(logs, since)
    return 0


def plural(count: int, one: str, many: str) -> str:
    word = one if count == 1 else many
    return f"{count} {word}"


def print_worth_a_look(stats: CommandStats, commands: dict[str, Tally]) -> None:
    lines = [
        *failing_lines(commands, stats.errors),
        *repeated_lines(stats.days),
        *exec_lines(stats.uses()),
        *slow_lines(commands),
        *unused_lines(stats),
    ]
    if lines:
        print()
        print("worth a look:")
        for line in lines:
            print(f"  {line}")


def failing_lines(commands: dict[str, Tally], errors: Counter[tuple[str, str]]) -> list[str]:
    often = [
        (command, tally)
        for command, tally in commands.items()
        if tally.failed >= FAILS_OFTEN_RUNS and tally.failed >= FAILS_OFTEN_SHARE * tally.runs
    ]
    often.sort(key=lambda item: -item[1].failed)
    lines = []
    for command, tally in often[:WORTH_LINES]:
        share = 100 * tally.failed / tally.runs
        line = f"{command} fails often: {tally.failed} of {tally.runs} ({share:.0f}%)"
        message = next((text for (name, text), _ in errors.most_common() if name == command), "")
        if message:
            line += f": {message}"
        lines.append(line)
    return lines


def repeated_lines(days: dict[str, Day]) -> list[str]:
    again = sum(day.again for day in days.values())
    if not again:
        return []
    failures = plural(again, "failure was", "failures were")
    return [f"{failures} repeated right after the same failure"]


def exec_lines(uses: Counter[str]) -> list[str]:
    worked = [(uses[f"exec: {kind}"], kind, command) for kind, (_, command) in KINDS.items()]
    worked.sort(key=lambda item: -item[0])
    return [
        f"exec did {kind} work in {plural(count, 'script', 'scripts')}: see bmaya {command}"
        for count, kind, command in worked
        if count and command
    ][:WORTH_LINES]


def slow_lines(commands: dict[str, Tally]) -> list[str]:
    slow = [(tally.longest_ms(), command) for command, tally in commands.items()]
    slow = sorted((item for item in slow if item[0] >= SLOW_MS), reverse=True)[:WORTH_LINES]
    if not slow:
        return []
    listed = ", ".join(f"{command} up to {ms / 1000:.0f} s" for ms, command in slow)
    return [f"slowest: {listed}"]


def unused_lines(stats: CommandStats) -> list[str]:
    """Commands and options no call of the period used. Only calls that carry `uses` say so,
    so nothing is called unused while most of the period's calls carry none."""
    if not stats.uses_since:
        return []

    from bmaya_cli.cli import build_parser

    uses = stats.uses()
    commands = countable(build_parser())
    tagged = sum(uses[command] for command in commands)
    if tagged < USES_SHARE * sum(tally.runs for tally in stats.commands().values()):
        return [f"uses are counted since {stats.uses_since}: too few yet to say what is unused"]

    lines = []
    unused = [command for command in commands if not uses[command]]
    if unused:
        lines.append(f"never used: {', '.join(unused)} ({len(unused)} of {len(commands)} commands)")

    often = [command for command in commands if uses[command] >= USED_OFTEN]
    often.sort(key=lambda command: -uses[command])
    listed = []
    for command in often:
        options = [name for name in commands[command] if not uses[f"{command} {name}"]]
        if options:
            listed.append(" ".join([command, *options[:OPTIONS_LISTED]]))
    if listed:
        lines.append(f"options never used: {'; '.join(listed[:OPTION_COMMANDS])}")
    return lines


def print_commands(commands: dict[str, Tally]) -> None:
    print()
    print(f"  {'command':28} {'runs':>6} {'failed':>7} {'median ms':>10}")
    ordered = sorted(commands.items(), key=lambda item: -item[1].runs)
    for command, tally in ordered[:COMMAND_LINES]:
        print(f"  {command:28} {tally.runs:6} {tally.failed:7} {tally.median_ms():10.0f}")
    if len(ordered) > COMMAND_LINES:
        print(f"  ... and {len(ordered) - COMMAND_LINES} more")


def print_days(days: dict[str, Day]) -> None:
    ran = sorted((day for day, counts in days.items() if counts.commands), reverse=True)
    print()
    print("by day:")
    print(f"  {'day':10} {'runs':>6} {'failed':>7}  most used")
    for day in ran[:DAY_LINES]:
        tallies = days[day].commands.items()
        runs = sum(tally.runs for _, tally in tallies)
        failed = sum(tally.failed for _, tally in tallies)
        used = sorted(tallies, key=lambda item: -item[1].runs)[:3]
        listed = ", ".join(f"{command} {tally.runs}" for command, tally in used)
        print(f"  {day} {runs:6} {failed:7}  {listed}")


def print_exec_kinds(uses: Counter[str]) -> None:
    counted = [(uses[f"exec: {kind}"], kind) for kind in KINDS]
    counted = sorted((item for item in counted if item[0]), key=lambda item: -item[0])
    if counted:
        print()
        print("exec by kind: " + ", ".join(f"{kind} {count}" for count, kind in counted))


def print_journals(stats: CommandStats) -> None:
    if stats.clients:
        print()
        print(
            "clients in the kept journals: "
            + ", ".join(f"{name or '?'} {count}" for name, count in stats.clients.most_common(8))
        )
    if stats.errors:
        print()
        print("most frequent errors in the kept journals:")
        for (command, message), count in stats.errors.most_common(LISTED):
            print(f"  {count:4}  {command}: {message}")


def print_pages(logs: Path, since: str, work: dict[str, dict[str, str]]) -> None:
    records = read_records(logs / PAGES_LOG)
    readers: dict[str, set[str]] = {}
    for record in records:
        if str(record.get("t", "")) >= since:
            readers.setdefault(str(record.get("page")), set()).add(str(record.get("client")))
    counted = sorted(((len(clients), page) for page, clients in readers.items()), reverse=True)
    guide = [f"{page} {count}" for count, page in counted if page.startswith("guide")]
    helps = [f"{page} {count}" for count, page in counted if not page.startswith("guide")]
    if counted:
        print()
        print(f"clients that opened a page of the manual, since {str(records[0]['t'])[:10]}:")
        for pages in (guide, helps):
            if pages:
                print(f"  {', '.join(pages[:PAGES_LISTED])}")

    areas = unread(records, work)
    if areas:
        print()
        print("clients that worked in an area, and how many of them opened its page:")
        for topic, worked, opened in areas:
            print(f"  guide {topic:10} {opened} of {worked}")


def print_refusals(logs: Path, since: str) -> None:
    records = [
        record for record in read_records(logs / REFUSED_LOG) if str(record.get("t", "")) >= since
    ]
    if not records:
        return
    by_command: Counter[tuple[str, str]] = Counter()
    messages: Counter[tuple[str, str]] = Counter()
    options: Counter[str] = Counter()
    guessed: Counter[str] = Counter()
    for record in records:
        command = str(record.get("command") or "-")
        message = str(record.get("message"))
        by_command[(command, str(record.get("kind")))] += 1
        messages[(command, message)] += 1
        options.update(record.get("options") or [])
        if message == UNKNOWN_COMMAND and command != "-":
            guessed[command] += 1

    print()
    print(f"{plural(len(records), 'refusal', 'refusals')} before a Maya, in {logs / REFUSED_LOG}")
    print(f"  {'command':28} {'kind':10} {'count':>6}")
    for (command, kind), count in by_command.most_common(LISTED):
        print(f"  {command:28} {kind:10} {count:6}")
    for title, counted in (("unknown options", options), ("guessed commands", guessed)):
        if counted:
            listed = ", ".join(f"{name} {count}" for name, count in counted.most_common(10))
            print(f"{title}: {listed}")
    print("most frequent refusals:")
    for (command, message), count in messages.most_common(LISTED):
        print(f"  {count:4}  {command}: {message}")
