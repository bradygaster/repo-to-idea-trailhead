import os
import subprocess
import sys
import tempfile
import unittest
import io
from contextlib import redirect_stderr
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


if __name__ == "__main__":
    unittest.main()
