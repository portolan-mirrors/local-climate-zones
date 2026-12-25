"""Convert the Zenodo GeoTIFFs into the COGs this mirror hosts, and record them.

Runs on a machine with GDAL, disk and time (the maintainer's VM), not in CI:
the three GeoTIFFs are 12 GB, each holds 389,620 x 155,995 cells, and the
conversion needs about as much again on disk.

For each raster in ``tools/lcz.json`` it:

1. downloads the file from Zenodo's API content link, one request at a time
   (or reuses a local copy), and checks it against the MD5 Zenodo lists;
2. writes a Cloud Optimized GeoTIFF with ``gdal_translate -of COG``: the same
   Byte cells, DEFLATE, 512 px tiles, internal overviews (mode for the class
   maps, average for the probability), the colour table kept, band statistics
   embedded;
3. proves the conversion lossless: every 512-row stripe of the COG equals
   the source's, read in parallel, and the same pass counts the cells of each
   value;
4. for the class maps, writes ``classes.parquet`` (one row per LCZ class: code,
   letter, name, colour and the cell count of the filtered and raw maps);
5. records sizes, MD5s, the raster header and the counts in
   ``work/state/state.json`` under ``rasters["<key>"]``.

    python tools/convert.py                        # every raster
    python tools/convert.py --only lcz_filter      # one
    python tools/convert.py --classes-only         # classes.parquet from the recorded counts
    python tools/convert.py --src ~/lcz-src        # where the downloads are kept

The COGs go to ``data_dir`` (catalog.publish.yaml), laid out as published:
``lcz/lcz-<version label>/<file>``, the folder of the item. Files being
written or checked sit in ``data_dir/.staging/``, which no upload reads, and
reach their final name only after every check passed.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import shutil
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import styles  # noqa: E402
import zenodo  # noqa: E402
from publish import load_config  # noqa: E402

STATE_FILE = ROOT / "work" / "state" / "state.json"
ITEM_DIR = f"lcz/{zenodo.item_id()}"
STRIPE = 512
# Each comparison worker holds two 512-row stripes (about 200 MB each), their
# equality mask, a 32-row int64 count buffer (100 MB) and a 256 MB GDAL
# cache: about 1 GB. 16 workers at 1,024 rows
# were killed by a 40 GB memory limit.
VERIFY_WORKERS = min(int(os.environ.get("LCZ_WORKERS", "16")), 12)
WORKERS = int(os.environ.get("LCZ_WORKERS", "16"))


def md5_file(path: Path) -> str:
    digest = hashlib.md5()  # noqa: S324 - a checksum, not a security use
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 22), b""):
            digest.update(chunk)
    return digest.hexdigest()


def data_dir() -> Path:
    config = load_config()
    if not config.get("data_dir"):
        raise SystemExit("catalog.publish.yaml sets no data_dir")
    return (ROOT / config["data_dir"]).resolve()


def load_state() -> dict:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text())
    return {}


def save_state(state: dict) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1, sort_keys=True) + "\n")
    tmp.replace(STATE_FILE)


@contextlib.contextmanager
def state_lock():
    """Serialize read-modify-write of the state between concurrent runs."""
    import fcntl
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(STATE_FILE.with_suffix(".lock"), "w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def update_state(section: str, key: str | None, value) -> None:
    """Set ``state[section][key]`` (or ``state[section]``) under the lock."""
    with state_lock():
        state = load_state()
        if key is None:
            state[section] = value
        else:
            state.setdefault(section, {})[key] = value
        save_state(state)


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def download(url: str, dest: Path, md5: str) -> None:
    """One curl at a time; the MD5 must equal Zenodo's.

    A partial download is kept as ``<name>.<md5>.part``, so a resume only
    ever continues the same upload, never an old file of the same name."""
    if dest.exists() and md5_file(dest) == md5:
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(f"{dest.name}.{md5}.part")
    subprocess.run(["curl", "-sSfL", "-C", "-", "--retry", "3", "--retry-delay", "60",
                    "-A", zenodo.HEADERS["User-Agent"], "-o", str(part), url], check=True)
    got = md5_file(part)
    if got != md5:
        part.unlink()
        raise SystemExit(f"{url}: MD5 {got}, Zenodo lists {md5}; the partial file was removed")
    part.replace(dest)


def cog_options(kind: str) -> list[str]:
    resampling = "MODE" if kind == "class" else "AVERAGE"
    threads = str(WORKERS)
    return ["-of", "COG", "-co", "COMPRESS=DEFLATE", "-co", "LEVEL=6", "-co", "BLOCKSIZE=512",
            "-co", f"OVERVIEW_RESAMPLING={resampling}", "-co", "BIGTIFF=YES",
            "-co", f"NUM_THREADS={threads}", "-stats",
            "--config", "GDAL_NUM_THREADS", threads, "--config", "GDAL_CACHEMAX", "4096"]


def _stripe(args: tuple[str, str, int, int]) -> tuple[int, bool, list[int]]:
    """Whether one stripe of the COG equals the source's, and its value counts."""
    import rasterio
    from rasterio.windows import Window
    src, cog, row, height = args
    with rasterio.Env(GDAL_CACHEMAX=256), rasterio.open(src) as a, rasterio.open(cog) as b:
        w = Window(0, row, a.width, height)
        x, y = a.read(1, window=w), b.read(1, window=w)
    same = x.shape == y.shape and bool(np.array_equal(x, y))
    # np.bincount casts to int64: count 32 rows at a time to keep that small.
    counts = np.zeros(256, np.int64)
    for r in range(0, y.shape[0], 32):
        counts += np.bincount(y[r:r + 32].ravel(), minlength=256)
    return row, same, counts.tolist()


def verify(src: Path, cog: Path) -> list[int]:
    """Every stripe equal, or SystemExit. Returns the cell count of each value."""
    import rasterio
    with rasterio.open(src) as a:
        h = a.height
    jobs = [(str(src), str(cog), r, min(STRIPE, h - r)) for r in range(0, h, STRIPE)]
    counts = np.zeros(256, np.int64)
    bad = []
    with ProcessPoolExecutor(VERIFY_WORKERS) as pool:
        for row, same, c in pool.map(_stripe, jobs):
            counts += np.array(c, np.int64)
            if not same:
                bad.append(row)
    if bad:
        raise SystemExit(f"{cog.name}: stripes at rows {bad[:5]} differ from the source")
    return [int(v) for v in counts]


def header(path: Path) -> dict:
    import rasterio
    with rasterio.open(path) as ds:
        b = ds.bounds
        tags = ds.tags(1)
        cmap = None
        try:
            cmap = {str(k): list(v) for k, v in ds.colormap(1).items() if k <= 20}
        except ValueError:
            pass
        return {
            "shape": [ds.height, ds.width],
            "transform": list(ds.transform)[:6],
            "bounds": [b.left, b.bottom, b.right, b.top],
            "epsg": ds.crs.to_epsg(),
            "dtype": ds.dtypes[0],
            "nodata": ds.nodata,
            "blocks": list(ds.block_shapes[0]),
            "overviews": ds.overviews(1),
            "compress": ds.profile.get("compress"),
            "colormap": cmap,
            "statistics": {k: float(v) for k, v in tags.items() if k.startswith("STATISTICS_")},
        }


def classes_table(defn: dict, counts: dict[str, list[int]], md5s: dict[str, dict],
                  out: Path) -> dict:
    import pyarrow as pa
    import pyarrow.parquet as pq
    rows = defn["classes"]
    table = pa.table({
        "value": pa.array([c["value"] for c in rows], pa.uint8()),
        "lcz": [c["lcz"] for c in rows],
        "name": [c["name"] for c in rows],
        "title": [c["title"] for c in rows],
        "group": [c["group"] for c in rows],
        "color": [c["color"] for c in rows],
        "description": [c["description"] for c in rows],
        "cells_filter": pa.array([counts["lcz_filter"][c["value"]] for c in rows], pa.int64()),
        "cells_raw": pa.array([counts["lcz"][c["value"]] for c in rows], pa.int64()),
    })
    out.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(table, out, compression="zstd")
    return {"path": f"{ITEM_DIR}/{out.name}", "size": out.stat().st_size, "md5": md5_file(out),
            "rows": table.num_rows, "definition": styles.classes_digest(),
            "sources": {k: v["md5"] for k, v in md5s.items()}}


def check_header(spec: dict, h: dict) -> None:
    """The COG is EPSG:4326 Byte and, for a class map, carries the colours of
    tools/lcz.json."""
    if h["epsg"] != 4326 or h["dtype"] != "uint8":
        raise SystemExit(f"{spec['file']}: EPSG {h['epsg']}, {h['dtype']}; expected 4326, uint8")
    if spec["kind"] == "class":
        want = {str(c["value"]): c["color"] for c in zenodo.load_def()["classes"]}
        got = {k: "#" + "".join(f"{x:02x}" for x in v[:3]) for k, v in (h["colormap"] or {}).items()}
        if any(got.get(k) != c for k, c in want.items()):
            raise SystemExit(f"{spec['file']}: the colour table differs from tools/lcz.json: {got}")


def convert_one(spec: dict, rec: dict, src_dir: Path, out_dir: Path) -> dict:
    name = spec["file"]
    up = rec["files"][name]
    src = src_dir / name
    download(up["url"], src, up["md5"])
    out = out_dir / ITEM_DIR / name
    staging = out_dir / ".staging"
    staging.mkdir(parents=True, exist_ok=True)
    tmp = staging / name
    try:
        print(f"{spec['key']}: writing the COG", flush=True)
        subprocess.run(["gdal_translate", "-q", *cog_options(spec["kind"]), str(src), str(tmp)],
                       check=True)
        Path(str(tmp) + ".aux.xml").unlink(missing_ok=True)
        print(f"{spec['key']}: comparing every stripe with the source", flush=True)
        counts = verify(src, tmp)
        h = header(tmp)
        check_header(spec, h)
        size, md5 = tmp.stat().st_size, md5_file(tmp)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp.replace(out)
    return {"key": spec["key"], "file": name, "source": up,
            "cog": {"path": f"{ITEM_DIR}/{name}", "size": size, "md5": md5, "header": h},
            "counts": counts, "stripe_rows": STRIPE, "converted": now()}


def copy_extra(spec: dict, rec: dict, src_dir: Path, out_dir: Path) -> dict:
    up = rec["files"][spec["file"]]
    src = src_dir / spec["file"]
    download(up["url"], src, up["md5"])
    out = out_dir / ITEM_DIR / spec["file"]
    out.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, out)
    return {"key": spec["key"], "file": spec["file"], "source": up,
            "copy": {"path": f"{ITEM_DIR}/{spec['file']}", "size": out.stat().st_size,
                     "md5": md5_file(out)}}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--only", action="append", help="a raster key from tools/lcz.json")
    ap.add_argument("--classes-only", action="store_true",
                    help="rewrite classes.parquet from the recorded counts, convert nothing")
    ap.add_argument("--src", default=str(ROOT.parent / "local-climate-zones-work" / "src"),
                    help="where the Zenodo downloads are kept")
    args = ap.parse_args()
    defn = zenodo.load_def()
    major = defn["record"]["version"].split(".")[0]
    if defn["record"]["version_label"] != f"v{major}":
        raise SystemExit(f"tools/lcz.json: version_label {defn['record']['version_label']!r} "
                         f"does not match version {defn['record']['version']}")
    if args.classes_only:
        write_classes(defn, data_dir())
        return 0
    rec = zenodo.record(defn["record"]["id"])
    want = (defn["record"]["version"], defn["record"]["doi"], defn["record"]["concept_doi"],
            "cc-by-4.0")
    got = (rec["version"], rec["doi"], rec["conceptdoi"], rec["license"])
    if got != want:
        raise SystemExit(f"Zenodo lists version, DOI, concept DOI, licence {got}; "
                         f"tools/lcz.json expects {want}")
    update_state("record", None, rec)
    src_dir, out_dir = Path(args.src).expanduser(), data_dir()
    for spec in defn["extras"]:
        update_state("extras", spec["key"], copy_extra(spec, rec, src_dir, out_dir))
    for spec in defn["rasters"]:
        if args.only and spec["key"] not in args.only:
            continue
        result = convert_one(spec, rec, src_dir, out_dir)
        update_state("rasters", spec["key"], result)
        print(f"{spec['key']}: {result['cog']['size'] / 1e9:.2f} GB, lossless", flush=True)
    if {"lcz_filter", "lcz"} <= set(load_state().get("rasters", {})):
        write_classes(defn, out_dir)
    return 0


def write_classes(defn: dict, out_dir: Path) -> None:
    """classes.parquet from the counts recorded for the two class maps."""
    rasters = load_state().get("rasters", {})
    missing = {"lcz_filter", "lcz"} - set(rasters)
    if missing:
        raise SystemExit(f"{sorted(missing)} not converted; run tools/convert.py first")
    counts = {k: rasters[k]["counts"] for k in ("lcz_filter", "lcz")}
    md5s = {k: rasters[k]["cog"] for k in ("lcz_filter", "lcz")}
    update_state("classes_parquet", None,
                 classes_table(defn, counts, md5s, out_dir / ITEM_DIR / "classes.parquet"))
    print("classes.parquet written", flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
