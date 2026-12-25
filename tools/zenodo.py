"""Read what Zenodo publishes about the mirrored record.

Zenodo is a shared, fragile host: at most one request a second, one at a
time, and no retry storm when it refuses. Every call goes through ``get``,
which waits until a second has passed since the previous request and backs
off (30 s, 60 s, 120 s) on a 403, 429 or 5xx before it gives up.

    python tools/zenodo.py      # print the record's version and files
"""
from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEF_FILE = ROOT / "tools" / "lcz.json"
API = "https://zenodo.org/api/records"
HEADERS = {"User-Agent": "portolan-mirror-sync (+https://github.com/portolan-mirrors/local-climate-zones)",
           "Accept": "application/json"}
MIN_INTERVAL = 1.0
BACKOFF = (30, 60, 120)
_last = [0.0]


def load_def() -> dict:
    return json.loads(DEF_FILE.read_text())


def item_id(defn: dict | None = None) -> str:
    """The item id, from the version label: lcz-v3 for version 3."""
    return f"lcz-{(defn or load_def())['record']['version_label']}"


def file_url(record_id: str, name: str) -> str:
    """The API content link: Zenodo answers it with CORS headers."""
    return f"{API}/{record_id}/files/{name}/content"


def get(url: str) -> tuple[bytes, str]:
    """GET url, rate-limited. Returns the body and the final URL."""
    for attempt in range(len(BACKOFF) + 1):
        wait = MIN_INTERVAL - (time.monotonic() - _last[0])
        if wait > 0:
            time.sleep(wait)
        _last[0] = time.monotonic()
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=120) as resp:
                return resp.read(), resp.geturl()
        except urllib.error.HTTPError as exc:
            if exc.code not in (403, 429) and exc.code < 500 or attempt == len(BACKOFF):
                raise RuntimeError(f"GET {url}: HTTP {exc.code}") from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            if attempt == len(BACKOFF):
                raise RuntimeError(f"GET {url}: {exc}") from exc
        time.sleep(BACKOFF[attempt])
    raise AssertionError("unreachable")


def summarize(record: dict) -> dict:
    """The facts of a Zenodo record this mirror depends on."""
    meta = record["metadata"]
    files = {}
    for f in record["files"]:
        algo, _, digest = f["checksum"].partition(":")
        if algo != "md5":
            raise RuntimeError(f"{f['key']}: checksum {f['checksum']!r} is not MD5")
        files[f["key"]] = {"size": int(f["size"]), "md5": digest,
                           "url": file_url(str(record["id"]), f["key"])}
    return {"id": str(record["id"]), "doi": record.get("doi"),
            "conceptdoi": record.get("conceptdoi"), "version": meta.get("version"),
            "title": meta.get("title"), "license": (meta.get("license") or {}).get("id"),
            "publication_date": meta.get("publication_date"),
            "modified": record.get("modified") or record.get("updated"),
            "files": files}


def record(record_id: str) -> dict:
    body, _ = get(f"{API}/{record_id}")
    return summarize(json.loads(body))


def latest_id(record_id: str) -> str:
    """The id of the newest version of the record's concept."""
    body, _ = get(f"{API}/{record_id}/versions/latest")
    return str(json.loads(body)["id"])


def main() -> int:
    d = load_def()
    rec = record(d["record"]["id"])
    print(json.dumps(rec, indent=1))
    print("latest version:", latest_id(d["record"]["id"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
