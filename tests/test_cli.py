import errno
import json
import os
import subprocess
import sys
import tempfile
import unittest
import io
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from trailhead import cli, store

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def run(*args, cwd=ROOT):
    env = dict(os.environ, PYTHONPATH=ROOT)
    return subprocess.run(
        [sys.executable, "-m", "trailhead", *args],
        cwd=cwd, env=env, capture_output=True, text=True,
    )


class CliTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.path = os.path.join(self.dir, "tasks.json")

    def read(self):
        with open(self.path, "rb") as handle:
            return handle.read()

    def assert_failure(self, result):
        self.assertEqual(result.returncode, 1)
        self.assertTrue(result.stderr.startswith("trailhead: "))
        self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(result.stdout, "")

    def test_add_list_across_processes(self):
        self.assertEqual(run("--data", self.path, "add", " first ").stdout, "1\n")
        self.assertEqual(run("--data", self.path, "add", "second").stdout, "2\n")
        listed = run("--data", self.path, "list")
        self.assertEqual(listed.stdout, "1  [ ]  first \n2  [ ] second\n")
        self.assertEqual(run("--data", self.path, "list", "--all").stdout, listed.stdout)

    def test_list_all_shows_done(self):
        run("--data", self.path, "add", "a")
        run("--data", self.path, "add", "b")
        import json
        data = json.loads(self.read())
        data["tasks"][0]["done"] = True
        with open(self.path, "w") as handle:
            json.dump(data, handle)
        self.assertEqual(run("--data", self.path, "list").stdout, "2  [ ] b\n")
        self.assertEqual(
            run("--data", self.path, "list", "--all").stdout, "1  [x] a\n2  [ ] b\n"
        )

    def test_list_json_shape_order_and_all(self):
        import json
        run("--data", self.path, "add", "a")
        run("--data", self.path, "add", "b")
        data = json.loads(self.read())
        data["tasks"][0]["done"] = True
        with open(self.path, "w") as handle:
            json.dump(data, handle)
        before = self.read()
        default = run("--data", self.path, "list", "--json")
        self.assertEqual(json.loads(default.stdout), [{"id": 2, "title": "b", "done": False}])
        everything = run("--data", self.path, "list", "--all", "--json")
        self.assertEqual(
            json.loads(everything.stdout),
            [{"id": 1, "title": "a", "done": True}, {"id": 2, "title": "b", "done": False}],
        )
        self.assertEqual(self.read(), before)
        self.assertEqual(run("--data", self.path, "list").stdout, "2  [ ] b\n")

    def test_list_replaces_unencodable_stdout(self):
        self.assertEqual(run("--data", self.path, "add", "日本語 🚀").returncode, 0)
        before = self.read()
        env = dict(os.environ, PYTHONPATH=ROOT, PYTHONIOENCODING="ascii")
        result = subprocess.run(
            [sys.executable, "-m", "trailhead", "--data", self.path, "list"],
            cwd=ROOT, env=env, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0)
        self.assertNotIn("Traceback", result.stderr)
        self.assertIn("?", result.stdout)
        self.assertEqual(self.read(), before)

    def test_list_json_empty_store(self):
        result = run("--data", self.path, "list", "--json")
        self.assertEqual((result.returncode, result.stdout), (0, "[]\n"))
        self.assertFalse(os.path.exists(self.path))

    def test_empty_list_and_list_never_writes(self):
        result = run("--data", self.path, "list")
        self.assertEqual((result.returncode, result.stdout), (0, ""))
        self.assertFalse(os.path.exists(self.path))

    def test_default_path_uses_cwd(self):
        self.assertEqual(run("add", "x", cwd=self.dir).stdout, "1\n")
        self.assertTrue(os.path.exists(os.path.join(self.dir, "tasks.json")))
        self.assertEqual(run("list", cwd=self.dir).stdout, "1  [ ] x\n")

    def test_whitespace_title_rejected(self):
        run("--data", self.path, "add", "keep")
        before = self.read()
        self.assert_failure(run("--data", self.path, "add", "   "))
        self.assertEqual(self.read(), before)
        empty = os.path.join(self.dir, "none.json")
        self.assert_failure(run("--data", empty, "add", " "))
        self.assertFalse(os.path.exists(empty))

    def test_invalid_stores_unchanged(self):
        for text in ("{not json", '{"version": 2, "next_id": 1, "tasks": []}'):
            with open(self.path, "w") as handle:
                handle.write(text)
            for cmd in (("add", "x"), ("list",)):
                self.assert_failure(run("--data", self.path, *cmd))
                self.assertEqual(self.read(), text.encode())

    def test_done_flow_and_idempotency(self):
        run("--data", self.path, "add", "a")
        run("--data", self.path, "add", "b")
        result = run("--data", self.path, "done", "1")
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
        self.assertEqual(run("--data", self.path, "list").stdout, "2  [ ] b\n")
        self.assertEqual(
            run("--data", self.path, "list", "--all").stdout, "1  [x] a\n2  [ ] b\n"
        )
        before = self.read()
        self.assertEqual(run("--data", self.path, "done", "1").returncode, 0)
        self.assertEqual(self.read(), before)

    def test_done_rejects_bad_ids_without_changes(self):
        run("--data", self.path, "add", "a")
        before = self.read()
        for value in ("2", "abc", "0", "-1", "1.5", ""):
            self.assert_failure(run("--data", self.path, "done", value))
            self.assertEqual(self.read(), before)

    def test_done_invalid_id_does_not_touch_files(self):
        self.assert_failure(run("--data", self.path, "done", "x"))
        self.assertFalse(os.path.exists(self.path))
        self.assert_failure(run("--data", self.path, "done", "1"))
        self.assertFalse(os.path.exists(self.path))

    def test_done_malformed_store_untouched(self):
        with open(self.path, "w") as handle:
            handle.write("{not json")
        self.assert_failure(run("--data", self.path, "done", "1"))
        self.assertEqual(self.read(), b"{not json")


class CliCsvTests(CliTests):
    def test_csv_rows_filters_and_quoting(self):
        import csv
        for title in ("plain", 'a,"b"\nc', "=SUM(1)", "+1", "-2", "@x", "\tt", "safe=1"):
            run("--data", self.path, "add", title)
        run("--data", self.path, "done", "1")
        out = run("--data", self.path, "list", "--csv")
        self.assertEqual(out.returncode, 0)
        self.assertNotIn("\r", out.stdout)
        rows = list(csv.reader(io.StringIO(out.stdout, newline="")))
        self.assertEqual(rows[0], ["id", "title", "status"])
        self.assertEqual([r[0] for r in rows[1:]], ["2", "3", "4", "5", "6", "7", "8"])
        self.assertEqual(rows[1], ["2", 'a,"b"\nc', "open"])
        self.assertEqual([r[1] for r in rows[2:]],
                         ["'=SUM(1)", "'+1", "'-2", "'@x", "'\tt", "safe=1"])
        full = list(csv.reader(io.StringIO(
            run("--data", self.path, "list", "--csv", "--all").stdout, newline="")))
        self.assertEqual(full[1], ["1", "plain", "done"])
        found = run("--data", self.path, "list", "--csv", "--search", "SAFE")
        self.assertEqual(found.stdout, "id,title,status\n8,safe=1,open\n")

    def test_csv_empty_store_header_only(self):
        out = run("--data", self.path, "list", "--csv")
        self.assertEqual(out.stdout, "id,title,status\n")
        self.assertFalse(os.path.exists(self.path))

    def test_csv_with_json_rejected(self):
        run("--data", self.path, "add", "x")
        before = self.read()
        self.assert_failure(run("--data", self.path, "list", "--csv", "--json"))
        self.assertEqual(self.read(), before)


class CliEditTests(CliTests):
    def test_edit_flow(self):
        run("--data", self.path, "add", "a")
        run("--data", self.path, "add", "b")
        run("--data", self.path, "done", "1")
        self.assertEqual(run("--data", self.path, "edit", "1", "A2").returncode, 0)
        self.assertEqual(
            run("--data", self.path, "list", "--all").stdout, "1  [x] A2\n2  [ ] b\n"
        )
        self.assertEqual(run("--data", self.path, "edit", "2", "B2").returncode, 0)
        self.assertEqual(
            run("--data", self.path, "list", "--all").stdout, "1  [x] A2\n2  [ ] B2\n"
        )

    def test_edit_noop_and_failures_keep_bytes(self):
        run("--data", self.path, "add", "a")
        before = self.read()
        self.assertEqual(run("--data", self.path, "edit", "1", "a").returncode, 0)
        self.assertEqual(self.read(), before)
        for args in (("9", "x"), ("abc", "x"), ("0", "x"), ("1", "  ")):
            result = run("--data", self.path, "edit", *args)
            self.assert_failure(result)
            self.assertEqual(self.read(), before)


class CliConcurrentTests(unittest.TestCase):
    setUp = CliTests.setUp
    read = CliTests.read

    def test_changed_store_in_process(self):
        other = b'{"version": 1, "next_id": 9, "tasks": []}\n'
        real_save = store.save

        def racing_save(path, data):
            with open(path, "wb") as handle:
                handle.write(other)
            real_save(path, data)

        err = io.StringIO()
        with mock.patch.object(store, "save", racing_save), redirect_stderr(err):
            code = cli.main(["--data", self.path, "add", "x"])
        self.assertEqual(code, 1)
        self.assertEqual(err.getvalue(), "trailhead: store changed since it was read\n")
        self.assertEqual(self.read(), other)
        self.assertEqual([n for n in os.listdir(self.dir) if n.endswith(".tmp")], [])

    def test_save_enospc_in_process(self):
        original = b'{"version": 1, "next_id": 1, "tasks": []}\n'
        with open(self.path, "wb") as handle:
            handle.write(original)
        err = io.StringIO()
        out = io.StringIO()
        enospc = OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
        with mock.patch.object(store.os, "fsync", side_effect=enospc), \
                redirect_stderr(err), redirect_stdout(out):
            code = cli.main(["--data", self.path, "add", "x"])
        self.assertEqual(code, 1)
        self.assertTrue(err.getvalue().startswith("trailhead: cannot save "))
        self.assertEqual(out.getvalue(), "")
        self.assertEqual(self.read(), original)
        self.assertEqual([n for n in os.listdir(self.dir) if n.endswith(".tmp")], [])

    def test_list_escapes_control_characters(self):
        titles = ["a\nb", "e\x1b[31m", "c\x85d\x7fe", "caf\u00e9 \u2713"]
        for title in titles:
            self.assertEqual(run("--data", self.path, "add", title).returncode, 0)
        out = run("--data", self.path, "list").stdout
        self.assertEqual(out.count("\n"), 4)
        self.assertIn("a\\nb", out)
        self.assertIn("e\\x1b[31m", out)
        self.assertIn("c\\x85d\\x7fe", out)
        self.assertIn("caf\u00e9 \u2713", out)
        for raw in "\x1b\x85\x7f":
            self.assertNotIn(raw, out)
        listed = json.loads(run("--data", self.path, "list", "--json").stdout)
        self.assertEqual([t["title"] for t in listed], titles)


class CliSearchTests(CliTests):
    def seed(self):
        for title in ("Write Notes", "buy milk", "notes archive"):
            run("--data", self.path, "add", title)
        run("--data", self.path, "done", "3")

    def test_search_ignores_case_and_done(self):
        self.seed()
        out = run("--data", self.path, "list", "--search", "NOTES").stdout
        self.assertEqual(out, "1  [ ] Write Notes\n")
        out = run("--data", self.path, "list", "--all", "--search", "notes").stdout
        self.assertEqual(out, "1  [ ] Write Notes\n3  [x] notes archive\n")
        listed = json.loads(
            run("--data", self.path, "list", "--all", "--json", "--search", "MILK").stdout
        )
        self.assertEqual([t["id"] for t in listed], [2])

    def test_search_no_match(self):
        self.seed()
        result = run("--data", self.path, "list", "--search", "zzz")
        self.assertEqual((result.returncode, result.stdout), (0, ""))
        result = run("--data", self.path, "list", "--json", "--search", "zzz")
        self.assertEqual((result.returncode, result.stdout), (0, "[]\n"))

    def test_search_blank_rejected_without_touching_file(self):
        self.seed()
        before = self.read()
        for query in ("", "   "):
            self.assert_failure(run("--data", self.path, "list", "--search", query))
        self.assertEqual(run("--data", self.path, "list", "--search", " ").stderr.splitlines()[-1],
                         "trailhead: search text must not be empty")
        self.assertEqual(self.read(), before)


class CliPriorityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, "tasks.json")

    def read(self):
        with open(self.path, "rb") as handle:
            return handle.read()

    def seed(self):
        for title, pri in (("a", None), ("b", "3"), ("c", "1"), ("d", "3"), ("e", "1")):
            args = ["--data", self.path, "add", title]
            run(*args, *(["--priority", pri] if pri else []))

    def ids(self, *flags):
        out = run("--data", self.path, "list", *flags).stdout
        return [int(line.split()[0]) for line in out.splitlines()]

    def test_default_order_and_json_unchanged(self):
        self.seed()
        self.assertEqual(self.ids(), [1, 2, 3, 4, 5])
        listed = json.loads(run("--data", self.path, "list", "--json").stdout)
        self.assertEqual(set(listed[0]), {"id", "title", "done"})

    def test_by_priority_order_and_ties(self):
        self.seed()
        self.assertEqual(self.ids("--by-priority"), [3, 5, 2, 4, 1])

    def test_by_priority_with_all_ignores_status(self):
        self.seed()
        run("--data", self.path, "done", "3")
        self.assertEqual(self.ids("--by-priority"), [5, 2, 4, 1])
        self.assertEqual(self.ids("--by-priority", "--all"), [3, 5, 2, 4, 1])

    def test_invalid_priority_leaves_file_unchanged(self):
        self.seed()
        before = self.read()
        for value in ("0", "4", "abc", "", "-1", "1.5"):
            result = run("--data", self.path, "add", "x", "--priority", value)
            self.assertEqual(result.returncode, 1)
            self.assertEqual(result.stdout, "")
            self.assertEqual(result.stderr.strip(),
                             "trailhead: priority must be an integer from 1 to 3")
        self.assertEqual(self.read(), before)

    def test_store_without_priorities_orders_by_id(self):
        with open(self.path, "w") as handle:
            json.dump({"version": 1, "next_id": 3, "tasks": [
                {"id": 2, "title": "b", "done": False},
                {"id": 1, "title": "a", "done": False}]}, handle)
        self.assertEqual(self.ids("--by-priority"), [1, 2])


class CliDoneFilterTests(CliTests):
    def test_list_done_filter(self):
        for title in ("alpha", "beta", "alpha two"):
            run("--data", self.path, "add", title)
        self.assertEqual(run("--data", self.path, "list", "--done").stdout, "")
        run("--data", self.path, "done", "3")
        run("--data", self.path, "done", "1")
        before = self.read()
        out = run("--data", self.path, "list", "--done")
        self.assertEqual(out.returncode, 0)
        self.assertEqual(out.stdout, "1  [x] alpha\n3  [x] alpha two\n")
        self.assertEqual(run("--data", self.path, "list", "--done", "--all").stdout, out.stdout)
        self.assertEqual(
            run("--data", self.path, "list", "--done", "--search", "TWO").stdout,
            "3  [x] alpha two\n")
        ids = lambda *a: [r["id"] for r in json.loads(
            run("--data", self.path, "list", "--done", "--json", *a).stdout)]
        self.assertEqual(ids(), [1, 3])
        self.assertEqual(ids("--by-priority", "--search", "alpha"), [1, 3])
        csv_out = run("--data", self.path, "list", "--done", "--csv").stdout
        self.assertEqual(csv_out, "id,title,status\n1,alpha,done\n3,alpha two,done\n")
        self.assertEqual(self.read(), before)

    def test_list_done_empty(self):
        run("--data", self.path, "add", "open")
        before = self.read()
        self.assertEqual(run("--data", self.path, "list", "--done").stdout, "")
        self.assertEqual(run("--data", self.path, "list", "--done", "--json").stdout, "[]\n")
        self.assertEqual(run("--data", self.path, "list", "--done", "--csv").stdout, "id,title,status\n")
        self.assertEqual(run("--data", self.path, "list").stdout, "1  [ ] open\n")
        self.assertEqual(self.read(), before)


if __name__ == "__main__":
    unittest.main()
