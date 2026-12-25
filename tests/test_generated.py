#!/usr/bin/env python3
"""The generated tree is complete: every collection with items has its
stac-geoparquet index, one row per item, and every file in the state is an
asset with the state's size and MD5.

Run after tools/build_catalog.py (CI builds the tree from the published state
first). Fails when a collection that has items has no items.parquet, when the
parquet lacks a stac-geoparquet column, or when the state, the item files, the
item links and the parquet rows disagree. A collection whose data sits at
collection level, with no items (PORTO-CORE-017, rashid PTL-COL-001), needs no
index; this catalog has none, but the test allows it. Also checks that every
data asset has a render with an explicit colormap, that the class assets carry
all 17 classes, and that state_problems() refuses a state from another record
version or with a stale visual, point, class table or thumbnail.
"""
import copy
import json
import sys
from pathlib import Path

import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from build_catalog import CATALOG, PUBLIC, STATE_FILE, state_problems  # noqa: E402
import zenodo  # noqa: E402

REQUIRED = {"id", "stac_version", "assets", "bbox", "geometry", "collection", "links"}
failures = []
state = json.loads(STATE_FILE.read_text())
defn = zenodo.load_def()
root = json.loads((CATALOG / "catalog.json").read_text())
children = [link["href"] for link in root["links"] if link["rel"] == "child"]
if len(children) != 1:
    failures.append(f"the root has {len(children)} collections, expected 1")
for href in children:
    cpath = (CATALOG / href).resolve()
    cdir = cpath.parent
    coll = json.loads(cpath.read_text())
    cid = coll["id"]
    item_files = sorted(p for p in cdir.glob("*/*.json") if p.stem == p.parent.name)
    linked = [(cdir / link["href"]).resolve() for link in coll["links"] if link["rel"] == "item"]
    if not item_files:
        if (cdir / "items.parquet").exists():
            failures.append(f"{cid}: items.parquet without items")
        print(f"ok  {cid}: collection-level data, no items, no index needed")
        continue
    parquet = cdir / "items.parquet"
    if not parquet.exists():
        failures.append(f"{cid}: items.parquet is missing")
        continue
    if coll["assets"].get("items", {}).get("roles") != ["collection-mirror"]:
        failures.append(f"{cid}: no collection-mirror asset for items.parquet")
    table = pq.read_table(parquet)
    missing = REQUIRED - set(table.column_names)
    if missing:
        failures.append(f"{cid}: items.parquet lacks {sorted(missing)}")
    ids = table.column("id").to_pylist()
    if sorted(ids) != sorted(p.stem for p in item_files):
        failures.append(f"{cid}: parquet rows and item files differ")
    if sorted(linked) != sorted(p.resolve() for p in item_files):
        failures.append(f"{cid}: the item links do not resolve to exactly the item files")
    expected = {}
    for r in state["rasters"].values():
        expected[f"{PUBLIC}/{r['cog']['path']}"] = (r["cog"]["size"], "d50110" + r["cog"]["md5"])
        expected[r["source"]["url"]] = (r["source"]["size"], "d50110" + r["source"]["md5"])
    for v in state["visuals"].values():
        expected[f"{PUBLIC}/{v['path']}"] = (v["size"], "d50110" + v["md5"])
    for e in state["extras"].values():
        expected[f"{PUBLIC}/{e['copy']['path']}"] = (e["copy"]["size"], "d50110" + e["copy"]["md5"])
    cp = state["classes_parquet"]
    expected[f"{PUBLIC}/{cp['path']}"] = (cp["size"], "d50110" + cp["md5"])
    found = {}
    for p in item_files:
        item = json.loads(p.read_text())
        if item["id"] != p.stem or item.get("collection") != cid:
            failures.append(f"{cid}: {p.name} holds the item {item['id']}")
        for a in item["assets"].values():
            found[a["href"]] = (a.get("file:size"), a.get("file:checksum"))
        renders = item["properties"].get("renders") or {}
        for spec in defn["rasters"]:
            key = spec["key"]
            asset = item["assets"].get(key) or {}
            if asset.get("roles") != ["data"]:
                failures.append(f"{cid}: {key} is not a data asset")
            r = renders.get(key) or {}
            if r.get("assets") != [key] or not r.get("colormap") or r.get("nodata") != 0:
                failures.append(f"{cid}: {key} has no render with a colormap of its own data")
            if spec["kind"] == "class":
                values = sorted(c["value"] for c in asset.get("classification:classes", []))
                if values != list(range(1, 18)):
                    failures.append(f"{cid}: {key} classes {values}, expected 1 to 17")
                if sorted(int(v) for v in r.get("colormap", {})) != list(range(1, 18)):
                    failures.append(f"{cid}: the {key} render does not colour all 17 classes")
        for key, asset in item["assets"].items():
            if "overview" in asset.get("roles", []):
                failures.append(f"{cid}: item asset {key} has the overview role")
    if found != expected:
        failures.append(f"{cid}: assets differ from the state: "
                        f"{sorted(set(found) ^ set(expected))[:3]}")
    for links in table.column("links").to_pylist():
        if any("://" not in link["href"] for link in links):
            failures.append(f"{cid}: items.parquet holds a relative link")
            break
    print(f"ok  {cid}: {len(ids)} item, {len(expected)} files")

# The state gate: the current state passes, and a stale one fails.
if state_problems(state):
    failures.append(f"the state has problems: {state_problems(state)[:3]}")
other = copy.deepcopy(state)
other["record"]["version"] = "2.0.0"
if not any("version 2.0.0" in p for p in state_problems(other)):
    failures.append("state_problems accepts another record version")
stale = copy.deepcopy(state)
stale["visuals"]["lcz"]["source_md5"] = "0" * 32
if not any("lcz: the visual is missing or stale" in p for p in state_problems(stale)):
    failures.append("state_problems accepts a stale visual")

# Definitions edited without rerunning the tools: each is caught, and a
# frame-only change marks only the thumbnail stale.
import styles  # noqa: E402

saved = (styles.POINT, styles.FRAME, copy.deepcopy(styles.DEF["classes"]))
styles.POINT = (0.0, 0.0, "nowhere")
if not any("point sample" in p for p in state_problems(state)):
    failures.append("state_problems accepts a point sample from another point")
styles.POINT = saved[0]
styles.DEF["classes"][0]["title"] = "Renamed"
if not any("classes.parquet" in p for p in state_problems(state)):
    failures.append("state_problems accepts a class table from other definitions")
styles.DEF["classes"][:] = saved[2]
styles.FRAME = (0.0, 0.0, 1.0, "elsewhere")
found = state_problems(state)
if len(found) != 1 or "thumbnail" not in found[0]:
    failures.append(f"a frame-only change should flag the thumbnail alone, got {found}")
styles.FRAME = saved[1]

if failures:
    print("\n".join(f"FAIL {f}" for f in failures))
    sys.exit(1)
print("generated tree complete")
