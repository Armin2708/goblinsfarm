#!/usr/bin/env python3
"""Run from _build/: python3 -m unittest test_patch_watch"""
import io
import unittest
import zipfile

import patch_watch


class Zip(unittest.TestCase):
    def test_finds_one_member_in_a_central_directory(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("classes.dex", b"x" * 500)
            z.writestr(patch_watch.MEMBER, b'{"sha": "a", "version": "1.2"}')
        raw = buf.getvalue()
        start = raw.find(patch_watch.CENTRAL)
        local, compressed, method = patch_watch.member(raw[start:], patch_watch.MEMBER)
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            info = z.getinfo(patch_watch.MEMBER)
        self.assertEqual((local, compressed, method),
                         (info.header_offset, info.compress_size, info.compress_type))
        self.assertIsNone(patch_watch.member(raw[start:], "missing.json"))


class Fields(unittest.TestCase):
    def test_a_build_and_a_hash_pass(self):
        got = patch_watch.checked({"sha": "0f8af5ebc59dc7b88f884643c1fb8b57928113d6",
                                   "version": "19.32.5", "files": []})
        self.assertEqual(got, {"sha": "0f8af5ebc59dc7b88f884643c1fb8b57928113d6",
                               "version": "19.32.5"})

    def test_anything_else_is_refused(self):
        for bad in ({"sha": "abc", "version": "19.32.5"},
                    {"sha": "0f8af5ebc59dc7b88f884643c1fb8b57928113d6", "version": "19; rm -rf"},
                    {"sha": "0f8af5ebc59dc7b88f884643c1fb8b57928113d6\n", "version": "19.32.5"},
                    {}):
            with self.assertRaises(SystemExit):
                patch_watch.checked(bad)

    def test_reads_the_build_the_tables_came_from(self):
        have = patch_watch.ours()
        self.assertRegex(have["sha"], r"^[0-9a-f]{40}$")
        self.assertRegex(have["version"], r"^[0-9.]+$")


if __name__ == "__main__":
    unittest.main()
