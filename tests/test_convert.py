#!/usr/bin/env python3
"""The conversion check catches a lossy COG, offline.

Writes a small paletted Byte GeoTIFF, converts it with the options
tools/convert.py uses, and checks that verify() accepts the COG with the
right value counts, that it refuses a COG with one changed cell, and that
header() reads the colour table and statistics.
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import rasterio
from rasterio.transform import from_origin

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
os.environ.setdefault("LCZ_WORKERS", "2")
import convert  # noqa: E402

convert.STRIPE = 64
failures = []

with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    src = tmp / "src.tif"
    rng = np.random.default_rng(1)
    arr = rng.integers(0, 18, size=(300, 500), dtype=np.uint8)
    with rasterio.open(src, "w", driver="GTiff", height=300, width=500, count=1, dtype="uint8",
                       crs="EPSG:4326", transform=from_origin(-170, 80, 0.0009, 0.0009),
                       nodata=0, tiled=True, compress="LZW") as dst:
        dst.write(arr, 1)
        dst.write_colormap(1, {0: (255, 255, 255, 0), 1: (140, 0, 0, 255)})
    cog = tmp / "cog.tif"
    subprocess.run(["gdal_translate", "-q", *convert.cog_options("class"), str(src), str(cog)],
                   check=True)
    counts = convert.verify(src, cog)
    if counts[:18] != np.bincount(arr.ravel(), minlength=18).tolist():
        failures.append("verify() counted the wrong cells")
    h = convert.header(cog)
    if h["colormap"].get("1")[:3] != [140, 0, 0] or "STATISTICS_MEAN" not in h["statistics"]:
        failures.append(f"header() lost the colour table or statistics: {h}")
    if h["epsg"] != 4326 or not str(h["compress"]).lower().endswith("deflate"):
        failures.append(f"unexpected header {h['epsg']} {h['compress']}")
    bad = tmp / "bad.tif"
    arr[250, 10] = (arr[250, 10] + 1) % 18
    with rasterio.open(cog) as ds:
        profile = ds.profile
    with rasterio.open(bad, "w", **profile) as dst:
        dst.write(arr, 1)
    try:
        convert.verify(src, bad)
        failures.append("verify() accepted a COG with a changed cell")
    except SystemExit as exc:
        if "rows [192]" not in str(exc):
            failures.append(f"verify() named the wrong stripe: {exc}")

if failures:
    print("\n".join(f"FAIL {f}" for f in failures))
    sys.exit(1)
print("conversion check ok")
