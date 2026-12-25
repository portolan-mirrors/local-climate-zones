#!/usr/bin/env python3
"""The change detection reads Zenodo's record right, offline.

Checks that a Zenodo API record parses into files with MD5s and content
links, that a newer version, a changed file and a vanished file are each
reported, that an unchanged record reports nothing, and that the rate limiter
waits between requests.
"""
import copy
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import check_upstream  # noqa: E402
import zenodo  # noqa: E402

RECORD = {
    "id": 8419340, "doi": "10.5281/zenodo.8419340", "conceptdoi": "10.5281/zenodo.6364594",
    "modified": "2023-10-09T08:00:00Z",
    "metadata": {"title": "Global map of Local Climate Zones", "version": "3.0.0",
                 "license": {"id": "cc-by-4.0"}, "publication_date": "2023-10-08"},
    "files": [
        {"key": "lcz_v3.tif", "size": 1758460544, "checksum": "md5:6602eaebc55c914e8015929307bba073"},
        {"key": "readme.txt", "size": 7704, "checksum": "md5:a1994af4b52bc250d0ce78fca76fc036"},
    ],
}

failures = []


def check(cond, msg):
    if not cond:
        failures.append(msg)


rec = zenodo.summarize(RECORD)
check(rec["id"] == "8419340" and rec["version"] == "3.0.0", "record id and version")
check(rec["files"]["lcz_v3.tif"]["md5"] == "6602eaebc55c914e8015929307bba073", "md5 parsed")
check(rec["files"]["readme.txt"]["url"] ==
      "https://zenodo.org/api/records/8419340/files/readme.txt/content", "content link")
try:
    zenodo.summarize(dict(RECORD, files=[{"key": "x", "size": 1, "checksum": "sha256:ab"}]))
    failures.append("a non-MD5 checksum was accepted")
except RuntimeError:
    pass

STATE = {"record": rec, "rasters": {"lcz": {"file": "lcz_v3.tif"}},
         "extras": {"readme": {"file": "readme.txt"}}}

report = check_upstream.compare(STATE, rec, "8419340")
check(not any(report.values()), f"unchanged record reports {report}")

report = check_upstream.compare(STATE, rec, "9999999")
check(report["newer"] and report["newer"][0]["latest"] == "9999999", "newer version reported")

changed = copy.deepcopy(rec)
changed["files"]["lcz_v3.tif"]["md5"] = "f" * 32
report = check_upstream.compare(STATE, changed, "8419340")
check(report["changed"] and report["changed"][0]["file"] == "lcz_v3.tif", "changed file reported")

gone = copy.deepcopy(rec)
del gone["files"]["readme.txt"]
report = check_upstream.compare(STATE, gone, "8419340")
check(report["missing"] == [{"file": "readme.txt"}], "missing file reported")
check("Newer version" in check_upstream.markdown(
    check_upstream.compare(STATE, rec, "9999999"), "8419340"), "markdown names the change")

# The limiter: two requests at least MIN_INTERVAL apart.
calls = []
zenodo.urllib.request.urlopen = None  # never touch the network here


class Resp:
    def __init__(self):
        calls.append(time.monotonic())

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return b"{}"

    def geturl(self):
        return "x"


zenodo.urllib.request.urlopen = lambda req, timeout: Resp()
zenodo.get("https://zenodo.org/api/records/1")
zenodo.get("https://zenodo.org/api/records/1")
check(calls[1] - calls[0] >= zenodo.MIN_INTERVAL - 0.01, "requests closer than one second")

if failures:
    print("\n".join(f"FAIL {f}" for f in failures))
    sys.exit(1)
print("sync detection ok")
