import errno
import json
import os
import tempfile
import unittest
from unittest import mock

from trailhead import store


class StoreTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = self._tmp.name
        self.path = os.path.join(self.dir, "tasks.json")

    def write_raw(self, text):
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write(text)

    def assert_invalid_unchanged(self, text):
        self.write_raw(text)
        with self.assertRaises(store.StoreError):
            store.load(self.path)
        with open(self.path, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), text)

    def test_missing_file_is_empty_store(self):
        self.assertEqual(
            store.load(self.path), {"version": 1, "next_id": 1, "tasks": []}
        )
        self.assertFalse(os.path.exists(self.path))

    def test_round_trip_preserves_titles(self):
        data = store.load(self.path)
        titles = ["plain", "  spaced  ", "ünï 🥾", 'quote " and \\', "line\nbreak"]
        for title in titles:
            store.add_task(data, title)
        store.save(self.path, data)
        loaded = store.load(self.path)
        self.assertEqual([t["title"] for t in loaded["tasks"]], titles)
        self.assertEqual(loaded, data)

    def test_ids_positive_monotonic_and_not_reused(self):
        data = store.load(self.path)
        first = store.add_task(data, "a")
        second = store.add_task(data, "b")
        self.assertEqual((first["id"], second["id"]), (1, 2))
        self.assertIs(first["done"], False)
        data["tasks"].pop()
        third = store.add_task(data, "c")
        self.assertEqual(third["id"], 3)
        store.save(self.path, data)
        self.assertEqual(store.load(self.path)["next_id"], 4)

    def test_malformed_json(self):
        self.assert_invalid_unchanged("{not json")

    def test_wrong_shape(self):
        self.assert_invalid_unchanged("[]")
        self.assert_invalid_unchanged(
            json.dumps({"version": 1, "next_id": 2, "tasks": [{"id": 1}]})
        )
        self.assert_invalid_unchanged(
            json.dumps(
                {"version": 1, "next_id": 2,
                 "tasks": [{"id": 1, "title": "x", "done": "no"}]}
            )
        )

    def test_missing_or_unsupported_version(self):
        self.assert_invalid_unchanged(json.dumps({"next_id": 1, "tasks": []}))
        self.assert_invalid_unchanged(
            json.dumps({"version": 2, "next_id": 1, "tasks": []})
        )

    def test_failed_save_keeps_original_and_no_stray_files(self):
        data = store.load(self.path)
        store.add_task(data, "keep")
        store.save(self.path, data)
        with open(self.path, encoding="utf-8") as handle:
            original = handle.read()
        store.add_task(data, "lost")
        with mock.patch("os.replace", side_effect=OSError("boom")):
            with self.assertRaises(store.StoreError):
                store.save(self.path, data)
        with open(self.path, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), original)
        self.assertEqual(os.listdir(self.dir), ["tasks.json"])


class ConcurrentChangeTests(unittest.TestCase):
    setUp = StoreTests.setUp
    write_raw = StoreTests.write_raw

    def tmp_files(self):
        return [n for n in os.listdir(self.dir) if n.endswith(".tmp")]

    def test_changed_store_rejected(self):
        store.save(self.path, store.load(self.path))
        data = store.load(self.path)
        other = b'{"version": 1, "next_id": 5, "tasks": []}\n'
        with open(self.path, "wb") as handle:
            handle.write(other)
        store.add_task(data, "x")
        with self.assertRaisesRegex(store.StoreError, "store changed since it was read"):
            store.save(self.path, data)
        with open(self.path, "rb") as handle:
            self.assertEqual(handle.read(), other)
        self.assertEqual(self.tmp_files(), [])

    def test_missing_file_created_by_other_writer(self):
        data = store.load(self.path)
        self.write_raw('{"version": 1, "next_id": 1, "tasks": []}')
        with self.assertRaisesRegex(store.StoreError, "changed"):
            store.save(self.path, data)

    def test_repeated_saves_and_plain_dict(self):
        data = store.load(self.path)
        store.add_task(data, "a")
        store.save(self.path, data)
        store.add_task(data, "b")
        store.save(self.path, data)
        self.assertEqual(len(store.load(self.path)["tasks"]), 2)
        store.save(self.path, dict(data))


class SaveFailureTests(unittest.TestCase):
    ORIGINAL = b'{"version": 1, "next_id": 2, "tasks": [{"id": 1, "title": "a", "done": false}]}\n'

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.path = os.path.join(self.dir, "tasks.json")
        with open(self.path, "wb") as handle:
            handle.write(self.ORIGINAL)
        self.data = store.load(self.path)
        store.add_task(self.data, "b")

    def assert_untouched(self):
        with open(self.path, "rb") as handle:
            self.assertEqual(handle.read(), self.ORIGINAL)
        self.assertEqual(
            [n for n in os.listdir(self.dir) if n.startswith(".trailhead-")], []
        )

    def assert_enospc_fails(self):
        with self.assertRaisesRegex(store.StoreError, "^cannot save .*tasks.json"):
            store.save(self.path, self.data)
        self.assert_untouched()

    def test_enospc_during_temp_write(self):
        def partial_write(obj, handle, **kwargs):
            handle.write('{"version": 1, "next')
            handle.flush()
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))

        with mock.patch.object(store.json, "dump", partial_write):
            self.assert_enospc_fails()

    def test_enospc_during_fsync(self):
        err = OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
        with mock.patch.object(store.os, "fsync", side_effect=err):
            self.assert_enospc_fails()

    def test_enospc_creating_temp_file(self):
        err = OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
        with mock.patch.object(store.tempfile, "mkstemp", side_effect=err):
            self.assert_enospc_fails()

    def test_retry_succeeds_after_enospc(self):
        err = OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
        with mock.patch.object(store.os, "fsync", side_effect=err):
            self.assert_enospc_fails()
        store.save(self.path, self.data)
        self.assertEqual(
            [t["title"] for t in store.load(self.path)["tasks"]], ["a", "b"]
        )
        self.assertEqual(
            [n for n in os.listdir(self.dir) if n.startswith(".trailhead-")], []
        )


class CompleteTaskTests(unittest.TestCase):
    def test_complete_task(self):
        data = store.load("/nonexistent/none.json")
        store.add_task(data, "a")
        self.assertTrue(store.complete_task(data, 1))
        self.assertTrue(data["tasks"][0]["done"])
        self.assertFalse(store.complete_task(data, 1))
        with self.assertRaises(store.StoreError):
            store.complete_task(data, 2)


if __name__ == "__main__":
    unittest.main()



class ReopenTaskTests(unittest.TestCase):
    def test_reopen_task(self):
        data = store.load("/nonexistent/none.json")
        store.add_task(data, "a")
        self.assertFalse(store.reopen_task(data, 1))
        store.complete_task(data, 1)
        self.assertTrue(store.reopen_task(data, 1))
        self.assertFalse(data["tasks"][0]["done"])
        self.assertFalse(store.reopen_task(data, 1))
        with self.assertRaisesRegex(store.StoreError, "no such task: 2"):
            store.reopen_task(data, 2)


class EditTaskTests(unittest.TestCase):
    def test_edit_task(self):
        data = {"version": 1, "next_id": 3, "tasks": [
            {"id": 1, "title": "a", "done": True},
            {"id": 2, "title": "b", "done": False}]}
        self.assertTrue(store.edit_task(data, 1, "new"))
        self.assertEqual(data["tasks"][0], {"id": 1, "title": "new", "done": True})
        self.assertEqual(data["tasks"][1]["title"], "b")
        self.assertFalse(store.edit_task(data, 1, "new"))
        with self.assertRaisesRegex(store.StoreError, "no such task: 9"):
            store.edit_task(data, 9, "x")


class PriorityTests(unittest.TestCase):
    def store_with(self, **extra):
        task = {"id": 1, "title": "a", "done": False, **extra}
        return {"version": 1, "next_id": 2, "tasks": [task]}

    def test_add_without_priority_unchanged(self):
        data = {"version": 1, "next_id": 1, "tasks": []}
        task = store.add_task(data, "x")
        self.assertEqual(task, {"id": 1, "title": "x", "done": False})

    def test_add_with_priority(self):
        data = {"version": 1, "next_id": 1, "tasks": []}
        task = store.add_task(data, "x", priority=2)
        self.assertEqual(task["priority"], 2)

    def test_validate_accepts_missing_and_valid(self):
        store._validate(self.store_with())
        for value in (1, 2, 3):
            store._validate(self.store_with(priority=value))

    def test_validate_rejects_invalid(self):
        for value in (0, 4, True, "1", 1.5):
            with self.assertRaises(store.StoreError, msg=repr(value)):
                store._validate(self.store_with(priority=value))
