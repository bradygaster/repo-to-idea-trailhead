"""Command-line interface: ``python3 -m trailhead [--data PATH] add|list|done|reopen|edit``."""

import argparse
import csv
import json
import sys

from trailhead import store


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        print(f"trailhead: {message}", file=sys.stderr)
        raise SystemExit(2)


def _build_parser():
    parser = _Parser(prog="trailhead", description="A small offline task tracker.")
    parser.add_argument(
        "--data", default="tasks.json", help="JSON store path (default: tasks.json)"
    )
    sub = parser.add_subparsers(dest="command", required=True)
    add = sub.add_parser("add", help="add a task and print its ID")
    add.add_argument("title")
    add.add_argument("--priority", metavar="N", help="priority from 1 (highest) to 3")
    lst = sub.add_parser("list", help="list incomplete tasks")
    lst.add_argument("--all", action="store_true", help="include completed tasks")
    lst.add_argument("--json", action="store_true", help="print tasks as a JSON array")
    lst.add_argument("--csv", action="store_true", help="print tasks as CSV (id,title,status)")
    lst.add_argument(
        "--by-priority", action="store_true", help="order by priority, then ID (unprioritized last)"
    )
    lst.add_argument(
        "--search", metavar="TEXT", help="only tasks whose title contains TEXT (case-insensitive)"
    )
    done = sub.add_parser("done", help="mark a task complete (safe to repeat)")
    done.add_argument("id")
    reopen = sub.add_parser("reopen", help="mark a completed task incomplete (safe to repeat)")
    reopen.add_argument("id")
    edit = sub.add_parser("edit", help="change a task's title (ID and state are kept)")
    edit.add_argument("id")
    edit.add_argument("title")
    return parser


_FORMULA_LEADS = ("=", "+", "-", "@", "\t", "\r")
_NAMED_ESCAPES = {"\n": "\\n", "\r": "\\r", "\t": "\\t"}


def _escape_title(title):
    return "".join(
        _NAMED_ESCAPES.get(c) or f"\\x{ord(c):02x}"
        if ord(c) < 0x20 or 0x7F <= ord(c) <= 0x9F
        else c
        for c in title
    )


def _parse_id(value):
    try:
        task_id = int(value) if value.isascii() else 0
    except ValueError:
        task_id = 0
    if task_id < 1:
        raise store.StoreError(f"invalid task ID: {value}")
    return task_id


def _parse_priority(value):
    if value is None:
        return None
    if value.isascii() and value.isdigit() and 1 <= int(value) <= 3:
        return int(value)
    raise store.StoreError("priority must be an integer from 1 to 3")


def _run(args):
    task_id = _parse_id(args.id) if args.command in ("done", "edit", "reopen") else None
    if args.command == "list" and args.search is not None and not args.search.strip():
        raise store.StoreError("search text must not be empty")
    if args.command == "list" and args.csv and args.json:
        raise store.StoreError("--csv and --json cannot be combined")
    priority = _parse_priority(args.priority) if args.command == "add" else None
    data = store.load(args.data)
    if args.command == "add":
        if not args.title.strip():
            raise store.StoreError("title must not be empty")
        task = store.add_task(data, args.title, priority)
        store.save(args.data, data)
        print(task["id"])
        return 0
    if args.command == "done":
        if store.complete_task(data, task_id):
            store.save(args.data, data)
        return 0
    if args.command == "reopen":
        if store.reopen_task(data, task_id):
            store.save(args.data, data)
        return 0
    if args.command == "edit":
        if not args.title.strip():
            raise store.StoreError("title must not be empty")
        if store.edit_task(data, task_id, args.title):
            store.save(args.data, data)
        return 0
    tasks = [
        t
        for t in sorted(data["tasks"], key=lambda t: t["id"])
        if (args.all or not t["done"])
        and (args.search is None or args.search.casefold() in t["title"].casefold())
    ]
    if args.by_priority:
        tasks.sort(key=lambda t: (t.get("priority") is None, t.get("priority") or 0, t["id"]))
    if args.csv:
        writer = csv.writer(sys.stdout, lineterminator="\n")
        writer.writerow(["id", "title", "status"])
        for t in tasks:
            title = "'" + t["title"] if t["title"][:1] in _FORMULA_LEADS else t["title"]
            writer.writerow([t["id"], title, "done" if t["done"] else "open"])
        return 0
    if args.json:
        print(json.dumps(
            [{"id": t["id"], "title": t["title"], "done": t["done"]} for t in tasks]
        ))
        return 0
    for task in tasks:
        mark = "x" if task["done"] else " "
        print(f"{task['id']}  [{mark}] {_escape_title(task['title'])}")
    return 0


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    args = _build_parser().parse_args(argv)
    try:
        return _run(args)
    except (store.StoreError, OSError) as exc:
        print(f"trailhead: {exc}", file=sys.stderr)
        return 1
