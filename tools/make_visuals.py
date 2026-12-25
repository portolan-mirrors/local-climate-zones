"""Build the visual COGs, the collection overview, the thumbnail and the
documented point sample.

* One visual COG per raster, in Web Mercator on the GoogleMapsCompatible
  grid at zoom 10 (152.9 m at the equator, about 100 m at 50 degrees), with
  256 px tiles and internal overviews down to zoom 0: the class maps with
  their colour table and mode overviews, the probability with a viridis
  colour table and average overviews. maplibre-cog-protocol reads only
  EPSG:3857 COGs, so the styles draw these at every zoom; the data COGs stay
  in the authors' EPSG:4326 grid. Nodata (0) is transparent.
* The collection overview: the filtered map on a zoom 6 Web Mercator grid
  (2,446 m), mode-resampled from the data COG, as an 8-bit RGBA COG with
  embedded band statistics.
* The thumbnail: the filtered map's visual over the Esri World Light Gray
  canvas, framed on ``styles.FRAME`` at 1024 x 683 px (3:2). It fails when
  less than a fifth of the frame is coloured.
* The point sample: what the documented recipe prints, read from the local
  files; tests/test_doc_queries.py runs the recipe against the published
  ones.

Records go to ``work/state/state.json`` under ``visuals``, ``overview``,
``thumbnail`` and ``point`` (at ``styles.POINT``).

    python tools/make_visuals.py               # everything
    python tools/make_visuals.py --skip-visuals  # overview, thumbnail, point only
"""
from __future__ import annotations

import argparse
import math
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import rasterio
import rasterio.shutil
from PIL import Image
from rasterio.enums import ColorInterp
from rasterio.transform import Affine

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import styles  # noqa: E402
import zenodo  # noqa: E402
from convert import ITEM_DIR, WORKERS, data_dir, load_state, md5_file, update_state  # noqa: E402

R = 6378137.0
VISUAL_ZOOM = 10
OVERVIEW_ZOOM = 6
CATALOG = ROOT / "catalog"
W, H = 1024, 683
MIN_COVER = 0.2
BASEMAP = """<GDAL_WMS><Service name="TMS"><ServerUrl>https://services.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/${z}/${y}/${x}</ServerUrl></Service>
<DataWindow><UpperLeftX>-20037508.34</UpperLeftX><UpperLeftY>20037508.34</UpperLeftY><LowerRightX>20037508.34</LowerRightX><LowerRightY>-20037508.34</LowerRightY><TileLevel>15</TileLevel><TileCountX>1</TileCountX><TileCountY>1</TileCountY><YOrigin>top</YOrigin></DataWindow>
<Projection>EPSG:3857</Projection><BlockSizeX>256</BlockSizeX><BlockSizeY>256</BlockSizeY><BandsCount>3</BandsCount></GDAL_WMS>"""


def merc(lon: float, lat: float) -> tuple[float, float]:
    return R * math.radians(lon), R * math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))


def res(zoom: int) -> float:
    return 2 * math.pi * R / 256 / 2 ** zoom


def palette_vrt(src: Path, colours: dict[int, str], out: Path) -> Path:
    """A VRT of src whose band carries the given colour table."""
    subprocess.run(["gdal_translate", "-q", "-of", "VRT", str(src), str(out)], check=True)
    entries = "".join(
        f'<Entry c1="{r}" c2="{g}" c3="{b}" c4="{0 if v == 0 else 255}"/>'
        for v in range(256)
        for r, g, b in [styles.rgb(colours.get(v, "#000000"))])
    xml = out.read_text()
    xml = re.sub(r"<ColorInterp>.*?</ColorInterp>|<ColorTable>.*?</ColorTable>", "", xml,
                 flags=re.S)
    xml, n = re.subn(r'(<VRTRasterBand[^>]*band="1"[^>]*>)',
                     rf"\1<ColorInterp>Palette</ColorInterp><ColorTable>{entries}</ColorTable>",
                     xml, count=1)
    if n != 1:
        raise SystemExit(f"{out.name}: no band 1 in the VRT to give a colour table")
    out.write_text(xml)
    return out


def visual(spec: dict, rec: dict, base: Path) -> dict:
    src = base / rec["cog"]["path"]
    out = base / ITEM_DIR / f"visual-{spec['key']}.tif"
    kind = spec["kind"]
    with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
        source = src
        if kind != "class":
            source = palette_vrt(src, styles.colours(kind), Path(tmp) / "pal.vrt")
        part = base / ".staging" / out.name
        part.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run([
            "gdal_translate", "-q", "-of", "COG", "-co", "TILING_SCHEME=GoogleMapsCompatible",
            "-co", f"ZOOM_LEVEL={VISUAL_ZOOM}", "-co", "WARP_RESAMPLING=NEAREST",
            "-co", f"OVERVIEW_RESAMPLING={'MODE' if kind == 'class' else 'AVERAGE'}",
            "-co", "COMPRESS=DEFLATE", "-co", "BIGTIFF=YES", "-co", f"NUM_THREADS={WORKERS}",
            "-co", "ADD_ALPHA=NO", "-stats",
            "--config", "GDAL_NUM_THREADS", str(WORKERS), "--config", "GDAL_CACHEMAX", "4096",
            str(source), str(part)], check=True)
        Path(str(part) + ".aux.xml").unlink(missing_ok=True)
        with rasterio.open(part) as ds:
            ok = ds.crs.to_epsg() == 3857 and ds.colorinterp[0] == ColorInterp.palette
            b = ds.bounds
            shape, transform = [ds.height, ds.width], list(ds.transform)[:6]
            nodata = ds.nodata
        if not ok:
            part.unlink()
            raise SystemExit(f"{out.name}: not a paletted EPSG:3857 COG")
        part.replace(out)
    return {"path": f"{ITEM_DIR}/{out.name}", "size": out.stat().st_size, "md5": md5_file(out),
            "shape": shape, "transform": transform, "proj_bbox": [b.left, b.bottom, b.right, b.top],
            "nodata": nodata, "zoom": VISUAL_ZOOM, "source_md5": rec["cog"]["md5"],
            "definition": styles.definition_digest()}


def write_rgba(codes: np.ndarray, transform: Affine, lut: dict[int, str], out: Path) -> dict:
    table = np.zeros((256, 4), np.uint8)
    for v, c in lut.items():
        if v:
            table[v] = (*styles.rgb(c), 255)
    rgba = table[codes].transpose(2, 0, 1)
    h, w = codes.shape
    with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
        plain = Path(tmp) / "plain.tif"
        with rasterio.open(plain, "w", driver="GTiff", height=h, width=w, count=4,
                           dtype="uint8", crs="EPSG:3857", transform=transform,
                           photometric="RGB", alpha="YES", tiled=True, blockxsize=512,
                           blockysize=512, compress="DEFLATE", BIGTIFF="IF_SAFER") as dst:
            dst.write(rgba)
            dst.colorinterp = [ColorInterp.red, ColorInterp.green, ColorInterp.blue,
                               ColorInterp.alpha]
            for i, band in enumerate(rgba, 1):
                dst.update_tags(i, STATISTICS_MINIMUM=int(band.min()),
                                STATISTICS_MAXIMUM=int(band.max()),
                                STATISTICS_MEAN=float(band.mean()),
                                STATISTICS_STDDEV=float(band.std()),
                                STATISTICS_VALID_PERCENT=100)
        out.parent.mkdir(parents=True, exist_ok=True)
        rasterio.shutil.copy(str(plain), str(out), driver="COG", compress="DEFLATE",
                             overview_resampling="nearest", blocksize=512)
    with rasterio.open(out) as ds:
        if ds.count != 4 or "STATISTICS_MEAN" not in ds.tags(1):
            raise SystemExit(f"{out.name}: the bands or statistics did not survive the copy")
        b = ds.bounds
    values, counts = np.unique(codes[codes != 0], return_counts=True)
    return {"size": out.stat().st_size, "md5": md5_file(out), "shape": [h, w],
            "proj_bbox": [b.left, b.bottom, b.right, b.top], "transform": list(transform)[:6],
            "values": [int(v) for v in values], "pixels": [int(c) for c in counts]}


def overview(rec: dict, base: Path) -> dict:
    """The filtered map, mode-resampled to zoom 6 Web Mercator, as RGBA."""
    west, south, east, north = rec["cog"]["header"]["bounds"]
    r = res(OVERVIEW_ZOOM)
    x0, y1 = merc(west, north)
    x1, y0 = merc(east, south)
    # Snap to the zoom-6 tile grid so the overview lines up with web tiles.
    origin = -math.pi * R
    x0 = origin + math.floor((x0 - origin) / r) * r
    x1 = origin + math.ceil((x1 - origin) / r) * r
    y0 = -origin - math.ceil((-origin - y0) / r) * r
    y1 = -origin - math.floor((-origin - y1) / r) * r
    w, h = round((x1 - x0) / r), round((y1 - y0) / r)
    with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
        warped = Path(tmp) / "z6.tif"
        subprocess.run(["gdalwarp", "-q", "-overwrite", "-t_srs", "EPSG:3857",
                        "-te", str(x0), str(y0), str(x1), str(y1), "-ts", str(w), str(h),
                        "-r", "mode", "-wo", f"NUM_THREADS={WORKERS}", "-multi",
                        "-co", "TILED=YES", "-co", "COMPRESS=DEFLATE",
                        str(base / rec["cog"]["path"]), str(warped)], check=True)
        with rasterio.open(warped) as ds:
            codes = ds.read(1)
            transform = ds.transform
    out = base / "lcz" / "overview.tif"
    staged = base / ".staging" / out.name
    result = write_rgba(codes, transform, styles.class_colours(), staged)
    staged.replace(out)
    result.update({"path": f"lcz/{out.name}", "zoom": OVERVIEW_ZOOM,
                   "source_md5": rec["cog"]["md5"], "definition": styles.definition_digest()})
    return result


def frame() -> list[float]:
    lon, lat, width, _ = styles.FRAME
    cx, cy = merc(lon, lat)
    half_w = R * math.radians(width) / 2
    half_h = half_w * H / W
    return [cx - half_w, cy - half_h, cx + half_w, cy + half_h]


def thumbnail(vis: dict, base: Path, out: Path) -> dict:
    b = frame()
    with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmpdir:
        tmp = Path(tmpdir)
        wms = tmp / "basemap.xml"
        wms.write_text(BASEMAP)
        arrays = []
        for src, alg in ((wms, "bilinear"), (base / vis["path"], "mode")):
            dst = tmp / f"{Path(src).stem}-frame.tif"
            subprocess.run(["gdalwarp", "-q", "-overwrite", "-t_srs", "EPSG:3857",
                            "-te", *map(str, b), "-ts", str(W), str(H), "-r", alg,
                            str(src), str(dst)], check=True, cwd=tmp,
                           env=dict(os.environ, GDAL_DEFAULT_WMS_CACHE_PATH=str(tmp / "c")))
            with rasterio.open(dst) as ds:
                arrays.append(ds.read())
    basemap, codes = arrays[0][:3].transpose(1, 2, 0).astype(np.float32), arrays[1][0]
    table = np.zeros((256, 4), np.float32)
    for v, c in styles.class_colours().items():
        table[v] = (*styles.rgb(c), 255)
    rgba = table[codes]
    alpha = rgba[..., 3:4] / 255 * 0.9
    img = basemap * (1 - alpha) + rgba[..., :3] * alpha
    cover = float((codes > 0).mean())
    if cover < MIN_COVER:
        raise SystemExit(f"only {cover:.0%} of the thumbnail frame is coloured")
    out.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(img.astype(np.uint8)).save(out, optimize=True)
    return {"md5": md5_file(out), "size": out.stat().st_size, "cover": round(cover, 3),
            "frame": list(styles.FRAME), "visual_md5": vis["md5"],
            "definition": styles.thumbnail_digest()}


def sample_point(state: dict, base: Path) -> dict:
    """The codes at POINT and the class row, as the documented recipe prints them."""
    import duckdb
    lon, lat, _ = styles.POINT
    out = {}
    for key in ("lcz_filter", "lcz", "probability"):
        with rasterio.open(base / state["rasters"][key]["cog"]["path"]) as ds:
            out[key] = int(next(ds.sample([(lon, lat)]))[0])
    row = duckdb.connect().execute(
        "SELECT lcz, title FROM read_parquet(?) WHERE value = ?",
        [str(base / state["classes_parquet"]["path"]), out["lcz_filter"]]).fetchall()[0]
    printed = (f"filtered LCZ {out['lcz_filter']} ({row[0]}: {row[1]}), raw LCZ {out['lcz']}, "
               f"probability {out['probability']}%")
    return {"codes": out, "output": printed, "point": [lon, lat],
            "cog_md5": {k: state["rasters"][k]["cog"]["md5"] for k in out},
            "parquet_md5": state["classes_parquet"]["md5"]}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--skip-visuals", action="store_true")
    ap.add_argument("--only", action="append", help="a raster key: build only its visual")
    args = ap.parse_args()
    base = data_dir()
    state = load_state()
    defn = zenodo.load_def()
    if not args.skip_visuals:
        for spec in defn["rasters"]:
            if args.only and spec["key"] not in args.only:
                continue
            rec = state["rasters"][spec["key"]]
            vis = visual(spec, rec, base)
            update_state("visuals", spec["key"], vis)
            print(f"{spec['key']}: visual {vis['size'] / 1e9:.2f} GB", flush=True)
        if args.only:
            return 0
    state = load_state()
    ov = overview(state["rasters"]["lcz_filter"], base)
    update_state("overview", None, ov)
    print(f"overview: {ov['size'] / 1e6:.1f} MB", flush=True)
    thumb = thumbnail(state["visuals"]["lcz_filter"], base, CATALOG / "lcz" / "thumbnail.png")
    update_state("thumbnail", None, thumb)
    print(f"thumbnail: {thumb['cover']:.0%} coloured", flush=True)
    update_state("point", None, sample_point(load_state(), base))
    print("point sampled", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
