"""Unit tests for the RefPacks listing routes' readers.

Run with either:
    python3 -m unittest tests.test_refpacks
    python3 -m pytest tests/test_refpacks.py

`nodes/refpacks.py` reads headers with the standard library, so it loads directly; the
thumbnail path (PIL, safetensors, torch) is exercised only under ComfyUI.
"""

import importlib.util
import json
import os
import struct
import tempfile
import unittest

_PATH = os.path.join(os.path.dirname(__file__), "..", "nodes", "refpacks.py")
_spec = importlib.util.spec_from_file_location("refpacks_under_test", _PATH)
refpacks = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(refpacks)


def write_pack(path, name, entries):
    """A pack-shaped safetensors file: the header RefPacks writes, zeroed tensor data."""
    tensors, records, offset = {}, [], 0
    for i, (kind, shape) in enumerate(entries):
        size = 4
        for d in shape:
            size *= d
        key = f"references.{i}.vision"
        tensors[key] = {"dtype": "F32", "shape": shape, "data_offsets": [offset, offset + size]}
        offset += size
        records.append({"kind": kind, "vision_key": key})
    manifest = {"format": "bexplains.refpack", "version": 1, "name": name, "target": "h3",
                "entries": records}
    header = dict(tensors, __metadata__={refpacks.PACK_META: json.dumps(manifest)})
    raw = json.dumps(header).encode()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(struct.pack("<Q", len(raw)) + raw + bytes(offset))


class ListPacks(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()

    def test_describes_each_entry(self):
        write_pack(os.path.join(self.root, "ellie.character.safetensors"), "ellie",
                   [("image", [1, 4, 3, 3]), ("image", [1, 2, 5, 3])])
        write_pack(os.path.join(self.root, "dance.motion.safetensors"), "dance",
                   [("video", [6, 4, 4, 3])])
        packs = refpacks.list_packs(self.root)
        self.assertEqual([p["file"] for p in packs],
                         ["dance.motion.safetensors", "ellie.character.safetensors"])
        ellie = packs[1]
        self.assertEqual(ellie["name"], "ellie")
        self.assertEqual(ellie["entries"], [{"kind": "image", "height": 4, "width": 3},
                                            {"kind": "image", "height": 2, "width": 5}])
        self.assertEqual(packs[0]["entries"], [{"kind": "video", "height": 4, "width": 4,
                                                "frames": 6}])
        self.assertEqual(len(ellie["sha256"]), 64)

    def test_skips_reference_sets_and_reports_foreign_files(self):
        write_pack(os.path.join(self.root, "references", "scene.references.safetensors"),
                   "scene", [("image", [1, 2, 2, 3])])
        with open(os.path.join(self.root, "broken.safetensors"), "wb") as f:
            f.write(b"\x00")
        packs = refpacks.list_packs(self.root)
        self.assertEqual([p["file"] for p in packs], ["broken.safetensors"])
        self.assertIn("error", packs[0])

    def test_hash_follows_the_file(self):
        path = os.path.join(self.root, "a.pose.safetensors")
        write_pack(path, "a", [("image", [1, 2, 2, 3])])
        first = refpacks.list_packs(self.root)[0]["sha256"]
        write_pack(path, "a", [("image", [1, 3, 2, 3])])
        os.utime(path, ns=(1, 1))
        self.assertNotEqual(refpacks.list_packs(self.root)[0]["sha256"], first)

    def test_resolve_stays_inside_the_root(self):
        write_pack(os.path.join(self.root, "a.pose.safetensors"), "a", [("image", [1, 2, 2, 3])])
        self.assertTrue(refpacks.resolve(self.root, "a.pose.safetensors").endswith("a.pose.safetensors"))
        for bad in ("../etc/passwd", "/etc/passwd", "a.pose.txt"):
            with self.assertRaises(ValueError):
                refpacks.resolve(self.root, bad)


if __name__ == "__main__":
    unittest.main()
