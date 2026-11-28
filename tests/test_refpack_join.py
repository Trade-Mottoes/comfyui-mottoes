"""Unit tests for RefPack Join.

Run with either:
    python3 -m unittest tests.test_refpack_join
    python3 -m pytest tests/test_refpack_join.py
"""

import importlib.util
import os
import unittest

_PATH = os.path.join(os.path.dirname(__file__), "..", "nodes", "refpack_join.py")
_spec = importlib.util.spec_from_file_location("refpack_join_under_test", _PATH)
refpack_join = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(refpack_join)


def pack(name, *kinds, target="h3"):
    return {"format": "bexplains.refpack", "version": 1, "name": name, "target": target,
            "entries": [{"kind": k, "tag": f"{name}{i}"} for i, k in enumerate(kinds)]}


class Join(unittest.TestCase):
    def test_entries_follow_the_inputs_in_order(self):
        joined = refpack_join.join([pack("a", "image"), pack("b", "image", "image")])
        self.assertEqual([e["tag"] for e in joined["entries"]], ["a0", "b0", "b1"])
        self.assertEqual(joined["name"], "a")

    def test_the_node_skips_empty_slots(self):
        (joined,) = refpack_join.RefPackJoin().run(pack("a", "image"), refpack_3=pack("c", "image"))
        self.assertEqual([e["tag"] for e in joined["entries"]], ["a0", "c0"])

    def test_different_families_are_refused(self):
        with self.assertRaises(ValueError):
            refpack_join.join([pack("a", "image"), pack("b", "image", target="flux2")])

    def test_the_inputs_are_not_changed(self):
        first = pack("a", "image")
        refpack_join.join([first, pack("b", "image")])
        self.assertEqual(len(first["entries"]), 1)


if __name__ == "__main__":
    unittest.main()
