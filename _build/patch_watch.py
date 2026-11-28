#!/usr/bin/env python3
"""Has the game moved on from the build this wiki was read from?

    python3 _build/patch_watch.py                 # print both builds, exit 0
    python3 _build/patch_watch.py --github-output # also write stale/version/sha
                                                  # for the patch-watch workflow

The asset host has no "latest" address, so stale data looks perfectly healthy:
the wiki once sat three months behind without anything saying so. The client
knows its own build, though. `assets/fingerprint.json` inside the published APK
names it, an APK is a zip, and the download host honours range requests, so it
takes three short reads instead of an 800 MB download.

This only looks. Refreshing the numbers is `_build/patch_day.sh`, run by a
person, because a new build has to be read before it is published.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import struct
import urllib.request
import zlib

BUILD = pathlib.Path(__file__).resolve().parent
APK = "https://d.apkpure.net/b/APK/com.supercell.clashofclans?version=latest"
MEMBER = "assets/fingerprint.json"
AGENT = {"User-Agent": "Mozilla/5.0"}
EOCD, CENTRAL = b"PK\x05\x06", b"PK\x01\x02"
SHA_RE, VERSION_RE = re.compile(r"[0-9a-f]{40}"), re.compile(r"[0-9]+(\.[0-9]+){1,3}")


def _read(url: str, span: str | None = None) -> bytes:
    headers = dict(AGENT)
    if span:
        headers["Range"] = f"bytes={span}"
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=180) as r:
        return r.read()


def member(directory: bytes, name: str) -> tuple[int, int, int] | None:
    """(local header offset, compressed size, method) of one file in a zip's
    central directory."""
    pos = 0
    while pos < len(directory) and directory.startswith(CENTRAL, pos):
        method, = struct.unpack_from("<H", directory, pos + 10)
        compressed, = struct.unpack_from("<I", directory, pos + 20)
        name_len, extra_len, comment_len = struct.unpack_from("<HHH", directory, pos + 28)
        local, = struct.unpack_from("<I", directory, pos + 42)
        if directory[pos + 46: pos + 46 + name_len].decode("utf-8", "replace") == name:
            return local, compressed, method
        pos += 46 + name_len + extra_len + comment_len
    return None


def published() -> dict:
    """{"sha", "version"} of the client that is in the store today."""
    # The download address is signed and short-lived: resolve it once and send
    # every ranged read to the same resolved address.
    with urllib.request.urlopen(urllib.request.Request(APK, headers=AGENT), timeout=60) as r:
        url = r.geturl()
    tail = _read(url, "-65536")
    at = tail.rfind(EOCD)
    if at < 0:
        raise SystemExit("no end-of-central-directory record; not a zip?")
    cd_size, cd_offset = struct.unpack_from("<II", tail, at + 12)
    found = member(_read(url, f"{cd_offset}-{cd_offset + cd_size - 1}"), MEMBER)
    if not found:
        raise SystemExit(f"{MEMBER} is not in the APK")
    local, compressed, method = found
    header = _read(url, f"{local}-{local + 29}")
    name_len, extra_len = struct.unpack_from("<HH", header, 26)
    start = local + 30 + name_len + extra_len
    payload = _read(url, f"{start}-{start + compressed - 1}")
    if method == 8:
        payload = zlib.decompress(payload, -15)
    return checked(json.loads(payload))


def checked(data: dict) -> dict:
    """The two fields, and only if they look like what they should be: they come
    out of a file on someone else's server and go into an issue title."""
    sha, version = str(data.get("sha", "")), str(data.get("version", ""))
    if not SHA_RE.fullmatch(sha) or not VERSION_RE.fullmatch(version):
        raise SystemExit("the APK's fingerprint.json does not hold a build and a hash")
    return {"sha": sha, "version": version}


def ours() -> dict:
    """The build the published tables were read from."""
    source = json.loads((BUILD / "data" / "troops.json").read_text(encoding="utf-8"))["source"]
    return {"sha": source.get("fingerprint", ""), "version": source.get("game_version", "")}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--github-output", action="store_true",
                    help="append stale, version, sha and ours to $GITHUB_OUTPUT")
    args = ap.parse_args()
    latest, have = published(), ours()
    stale = latest["sha"] != have["sha"]
    print(f"published client : {latest['version']}  sha {latest['sha']}")
    print(f"this wiki        : {have['version']}  sha {have['sha']}")
    print("STALE" if stale else "up to date")
    if args.github_output and os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
            out.write(f"stale={'true' if stale else 'false'}\nversion={latest['version']}\n"
                      f"sha={latest['sha']}\nours={have['version']}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
