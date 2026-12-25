"""Write the whole catalog tree from the build state.

Reads ``work/state/state.json`` (written by tools/convert.py and
tools/make_visuals.py) and ``tools/lcz.json``, and writes, under ``catalog/``:

* the root ``catalog.json``, ``README.md`` and ``AGENTS.md``;
* ``lcz/collection.json``, ``README.md``, ``AGENTS.md`` and ``styles/*.json``
  (tracked in git);
* the item ``lcz/lcz-v3/lcz-v3.json`` and ``lcz/items.parquet``
  (stac-geoparquet), git-ignored: generated and published.

Nothing under ``catalog/`` is hand-written: edit this generator, the
definitions in ``tools/lcz.json`` or the colours in ``tools/styles.py``.

    python tools/build_catalog.py                    # from work/state/state.json
    python tools/build_catalog.py --from-published   # fetch sync/state.json first
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import styles  # noqa: E402
import zenodo  # noqa: E402

CATALOG = ROOT / "catalog"
STATE_FILE = Path(os.environ.get("LCZ_STATE", ROOT / "work" / "state" / "state.json"))
SLUG = "local-climate-zones"
PUBLIC = f"https://data.source.coop/portolan-mirrors/{SLUG}"
REPO = f"https://github.com/portolan-mirrors/{SLUG}"
HOSTING = f"https://source.coop/portolan-mirrors/{SLUG}"
BROWSER = "https://browser.portolan-sdi.org/#/external/"
LICENSE_URL = "https://creativecommons.org/licenses/by/4.0/"
CONTACT = "nissim@radiant.earth"
ISSUE = "https://github.com/portolan-sdi/portolan-data/issues/56"
LAB = "https://www.lcz-generator.rub.de/"
GEE = ("https://developers.google.com/earth-engine/datasets/catalog/"
       "RUB_RUBCLIM_LCZ_global_lcz_map_latest")
PORTOLAN_SCHEMA = "https://schemas.portolan-sdi.org/portolan/v0.3.0/schema.json"
EXT = {
    "portolan": PORTOLAN_SCHEMA,
    "item_assets": "https://stac-extensions.github.io/item-assets/v1.0.0/schema.json",
    "file": "https://stac-extensions.github.io/file/v2.1.0/schema.json",
    "proj": "https://stac-extensions.github.io/projection/v2.0.0/schema.json",
    "raster": "https://stac-extensions.github.io/raster/v2.0.0/schema.json",
    "classification": "https://stac-extensions.github.io/classification/v2.0.0/schema.json",
    "sci": "https://stac-extensions.github.io/scientific/v1.0.0/schema.json",
    "contacts": "https://stac-extensions.github.io/contacts/v1.0.0/schema.json",
    "table": "https://stac-extensions.github.io/table/v1.2.0/schema.json",
    "render": "https://stac-extensions.github.io/render/v2.0.0/schema.json",
}
COG = "image/tiff; application=geotiff; profile=cloud-optimized"
TIFF = "image/tiff; application=geotiff"
PARQUET = "application/vnd.apache.parquet"
MULTIHASH = "d50110"
DEFN = zenodo.load_def()
COLL = "lcz"
ITEM = zenodo.item_id(DEFN)
ROOT_TITLE = "Global map of Local Climate Zones"
COLL_TITLE = f"Global Local Climate Zones, 100 m ({DEFN['record']['version_label']})"
FILES = {r["key"]: r["file"] for r in DEFN["rasters"]}
# The column meanings of classes.parquet (tools/convert.py writes it).
CLASS_COLUMNS = [
    ("value", "The cell value in the LCZ rasters (1 to 17); join key to the COGs."),
    ("lcz", "The LCZ label of Stewart and Oke (2012): 1 to 10 built, A to G natural."),
    ("name", "Short machine name of the class (classification:classes name)."),
    ("title", "The class name in the authors' readme."),
    ("group", "built (LCZ 1 to 10) or natural (LCZ A to G)."),
    ("color", "The colour the authors' GeoTIFFs carry for the class, as #rrggbb."),
    ("description", "A short description of the class, after Stewart and Oke (2012)."),
    ("cells_filter", f"Cells of this class in {FILES['lcz_filter']}, counted by tools/convert.py."),
    ("cells_raw", f"Cells of this class in {FILES['lcz']}, counted by tools/convert.py."),
]


# ----------------------------------------------------------------- helpers

def multihash(md5_hex: str) -> str:
    return MULTIHASH + md5_hex


def md5_file(path: Path) -> str:
    digest = hashlib.md5()  # noqa: S324 - a checksum
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def dump(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text.rstrip() + "\n")


def url(rel: str) -> str:
    return f"{PUBLIC}/{rel}"


def browser(rel_json: str) -> str:
    return BROWSER + f"{PUBLIC}/{rel_json}".removeprefix("https://")


def nav_links(rel_json: str) -> list[dict]:
    return [
        {"rel": "alternate", "href": browser(rel_json), "type": "text/html",
         "title": "Open in the data browser"},
        {"rel": "vcs", "href": REPO, "type": "text/html", "title": "Source repository"},
        {"rel": "issues", "href": f"{REPO}/issues", "type": "text/html",
         "title": "Report a problem"},
        {"rel": "about", "href": HOSTING, "type": "text/html",
         "title": "Hosting repository on Source Cooperative"},
    ]


def nav_line(rel_json: str) -> str:
    return (f"[Open in data browser]({browser(rel_json)}) · [Source repository]({REPO}) · "
            f"[Report a problem]({REPO}/issues) · [Hosting repository]({HOSTING})")


def doc_links() -> list[dict]:
    return [
        {"rel": "describedby", "href": "./README.md", "type": "text/markdown", "title": "README"},
        {"rel": "agents", "href": "./AGENTS.md", "type": "text/markdown", "title": "Agent guide"},
    ]


def gb(n: int) -> str:
    return f"{n / 1e9:.2f} GB" if n >= 1e8 else f"{n / 1e6:.1f} MB"


def fmt_int(n: int) -> str:
    return f"{n:,}"


# ------------------------------------------------------------------- state

def state_problems(state) -> list[str]:
    """Why the state cannot build a publishable tree; empty when it can."""
    if not isinstance(state, dict):
        return ["the state is not a JSON object"]
    out = []
    defn = zenodo.load_def()
    rec = state.get("record") or {}
    if rec.get("id") != defn["record"]["id"] or rec.get("version") != defn["record"]["version"]:
        out.append(f"the state describes Zenodo record {rec.get('id')} version "
                   f"{rec.get('version')}; tools/lcz.json says {defn['record']['id']} "
                   f"{defn['record']['version']}")
    rasters = state.get("rasters") or {}
    for spec in defn["rasters"]:
        r = rasters.get(spec["key"])
        if not isinstance(r, dict):
            out.append(f"{spec['key']}: not converted")
            continue
        cog = r.get("cog") or {}
        if len(str(cog.get("md5"))) != 32 or not isinstance(cog.get("size"), int):
            out.append(f"{spec['key']}: the COG has no size or MD5")
        if r.get("source", {}).get("md5") != (rec.get("files") or {}).get(spec["file"], {}).get("md5"):
            out.append(f"{spec['key']}: converted from another upload than the record lists")
        vis = (state.get("visuals") or {}).get(spec["key"])
        if not vis or vis.get("source_md5") != cog.get("md5") or \
                vis.get("definition") != styles.definition_digest():
            out.append(f"{spec['key']}: the visual is missing or stale; run tools/make_visuals.py")
        if spec["kind"] == "class":
            cmap = (cog.get("header") or {}).get("colormap") or {}
            got = {k: "#" + "".join(f"{x:02x}" for x in v[:3]) for k, v in cmap.items()}
            if any(got.get(str(c["value"])) != c["color"] for c in defn["classes"]):
                out.append(f"{spec['key']}: the COG's colour table differs from tools/lcz.json")
    for spec in defn["extras"]:
        if not (state.get("extras") or {}).get(spec["key"]):
            out.append(f"{spec['key']}: not copied; run tools/convert.py")
    cp = state.get("classes_parquet") or {}
    if cp.get("definition") != styles.classes_digest() or cp.get("sources") != {
            k: (rasters.get(k) or {}).get("cog", {}).get("md5") for k in ("lcz_filter", "lcz")}:
        out.append("classes.parquet is missing or stale; run tools/convert.py --classes-only")
    ov = state.get("overview") or {}
    if ov.get("source_md5") != (rasters.get("lcz_filter") or {}).get("cog", {}).get("md5") or \
            ov.get("definition") != styles.definition_digest():
        out.append("the overview is missing or stale; run tools/make_visuals.py")
    vis = (state.get("visuals") or {}).get("lcz_filter") or {}
    thumb = state.get("thumbnail") or {}
    if thumb.get("visual_md5") != vis.get("md5") or \
            thumb.get("definition") != styles.thumbnail_digest():
        out.append("the thumbnail is not from the current visual and frame; "
                   "run tools/make_visuals.py --skip-visuals")
    point = state.get("point") or {}
    if point.get("cog_md5") != {k: (rasters.get(k) or {}).get("cog", {}).get("md5")
                                for k in ("lcz_filter", "lcz", "probability")} or \
            point.get("point") != list(styles.POINT[:2]) or \
            point.get("parquet_md5") != cp.get("md5"):
        out.append("the point sample is not from the current COGs, point and class table; "
                   "run tools/make_visuals.py --skip-visuals")
    return out


def download_published() -> None:
    src = f"{PUBLIC}/sync/state.json"
    try:
        data = urllib.request.urlopen(src, timeout=120).read()
    except urllib.error.HTTPError as exc:
        raise SystemExit(f"{src}: HTTP {exc.code}") from exc
    problems = state_problems(json.loads(data))
    if problems:
        raise SystemExit(f"{src} is not a usable state: {problems[:5]}")
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_bytes(data)


class Build:
    """The state and the definitions, with the facts the documents share."""

    def __init__(self, state: dict):
        self.state = state
        self.defn = zenodo.load_def()
        self.rec = state["record"]
        self.rasters = state["rasters"]
        self.specs = {s["key"]: s for s in self.defn["rasters"]}
        self.year = self.defn["record"]["nominal_year"]
        self.start = f"{self.year}-01-01T00:00:00Z"
        self.end = f"{self.year}-12-31T23:59:59Z"
        self.created = f"{self.rec['publication_date']}T00:00:00Z"
        self.updated = max(r["converted"] for r in self.rasters.values())
        self.header = self.rasters["lcz_filter"]["cog"]["header"]
        w, s, e, n = self.header["bounds"]
        # The grid's east edge is 180.000823: clamp the WGS84 bbox to 180.
        self.bbox = [round(max(w, -180), 6), round(max(s, -90), 6), round(min(e, 180), 6),
                     round(min(n, 90), 6)]
        self.doi_url = f"https://doi.org/{self.defn['record']['doi']}"
        self.concept_url = f"https://doi.org/{self.defn['record']['concept_doi']}"
        self.paper_url = f"https://doi.org/{self.defn['paper']['doi']}"
        self.record_url = f"https://zenodo.org/records/{self.rec['id']}"
        self.citation = self.defn["paper"]["citation"]
        self.data_citation = (
            "Demuzere, M., Kittner, J., Martilli, A., Mills, G., Moede, C., Stewart, I. D., "
            "van Vliet, J., and Bechtel, B.: Global map of Local Climate Zones (version "
            f"{self.rec['version']}), Zenodo, {self.doi_url}, {self.rec['publication_date'][:4]}.")

    @property
    def resolution(self) -> float:
        return abs(self.header["transform"][0])

    def counts(self, key: str) -> list[int]:
        return self.rasters[key]["counts"]


# ------------------------------------------------------------------- items

def class_entries(b: Build) -> list[dict]:
    return [{"value": c["value"], "name": c["name"], "title": f"LCZ {c['lcz']}: {c['title']}",
             "description": c["description"], "color_hint": c["color"].lstrip("#").upper()}
            for c in b.defn["classes"]]


def band(b: Build, key: str) -> dict:
    h = b.rasters[key]["cog"]["header"]
    st = h["statistics"]
    spec = b.specs[key]
    out = {"name": key, "data_type": "uint8", "nodata": int(h["nodata"]),
           "description": spec["about"] + " 0 is no data.",
           "raster:spatial_resolution": round(b.resolution, 9)}
    if st:
        out["statistics"] = {"minimum": st["STATISTICS_MINIMUM"],
                             "maximum": st["STATISTICS_MAXIMUM"],
                             "mean": round(st["STATISTICS_MEAN"], 4),
                             "stddev": round(st["STATISTICS_STDDEV"], 4),
                             "valid_percent": round(st["STATISTICS_VALID_PERCENT"], 4)}
    if spec["kind"] == "probability":
        out["unit"] = "%"
    return out


def data_asset(b: Build, key: str) -> dict:
    r = b.rasters[key]
    spec = b.specs[key]
    h = r["cog"]["header"]
    a = {
        "href": url(r["cog"]["path"]),
        "type": COG,
        "roles": ["data"],
        "title": f"{spec['title']} (COG)",
        "description": (f"{spec['about']} The authors' {spec['file']} as a Cloud Optimized "
                        "GeoTIFF: the same Byte cells, checked stripe by stripe, DEFLATE, 512 px "
                        f"tiles, {'mode' if spec['kind'] == 'class' else 'average'} internal "
                        "overviews. EPSG:4326, nodata 0."),
        "file:size": r["cog"]["size"],
        "file:checksum": multihash(r["cog"]["md5"]),
        "nodata": int(h["nodata"]),
        "bands": [band(b, key)],
    }
    if spec["kind"] == "class":
        a["classification:classes"] = class_entries(b)
    return a


def visual_asset(b: Build, key: str) -> dict:
    v = b.state["visuals"][key]
    spec = b.specs[key]
    colour = ("the authors' colour table" if spec["kind"] == "class"
              else "a viridis colour table (0 % purple to 100 % yellow)")
    return {
        "href": url(v["path"]),
        "type": COG,
        "roles": ["visual"],
        "title": f"Visual: {spec['title']} (Web Mercator)",
        "description": (f"The {key} COG on the GoogleMapsCompatible grid at zoom {v['zoom']} "
                        "(152.9 m at the equator, about 100 m at 50 degrees), nearest-neighbour, "
                        f"with {colour} and {'mode' if spec['kind'] == 'class' else 'average'} "
                        "overviews down to zoom 0, for web maps (maplibre-cog-protocol reads "
                        "only EPSG:3857). Read values from the data asset."),
        "file:size": v["size"],
        "file:checksum": multihash(v["md5"]),
        "proj:code": "EPSG:3857",
        "proj:shape": v["shape"],
        "proj:transform": v["transform"],
        "proj:bbox": v["proj_bbox"],
        "nodata": 0,
        "bands": [{"name": key, "data_type": "uint8", "nodata": 0}],
    }


def source_asset(b: Build, key: str, name: str, mime: str) -> dict:
    f = b.rec["files"][name]
    return {"href": f["url"], "type": mime, "roles": ["source"],
            "title": f"Zenodo original, {name}",
            "description": (f"The file this mirror copied, on Zenodo record {b.rec['id']} "
                            f"({b.doi_url}). Its MD5 is the one Zenodo lists."),
            "file:size": f["size"], "file:checksum": multihash(f["md5"])}


def renders(b: Build) -> dict:
    out = {}
    for key, spec in b.specs.items():
        out[key] = {"title": spec["title"], "assets": [key],
                    "colormap": styles.colormap(spec["kind"]), "nodata": 0}
    return out


def item_for(b: Build) -> dict:
    h = b.header
    cp = b.state["classes_parquet"]
    assets = {}
    for key in b.specs:
        assets[key] = data_asset(b, key)
    for key in b.specs:
        assets[f"visual-{key}"] = visual_asset(b, key)
    assets["classes"] = {
        "href": url(cp["path"]),
        "type": PARQUET,
        "roles": ["metadata"],
        "title": "The 17 LCZ classes, with cell counts (Parquet)",
        "description": ("One row per class: code, LCZ label, name, colour, description, and "
                        "its cell count in the filtered and the raw map."),
        "file:size": cp["size"],
        "file:checksum": multihash(cp["md5"]),
        "table:row_count": cp["rows"],
        "table:columns": [{"name": n, "description": d} for n, d in CLASS_COLUMNS],
    }
    for spec in b.defn["extras"]:
        e = b.state["extras"][spec["key"]]
        assets[spec["key"]] = {"href": url(e["copy"]["path"]), "type": spec["type"],
                               "roles": ["metadata"], "title": spec["title"],
                               "description": f"{spec['file']} from the Zenodo record, byte for byte.",
                               "file:size": e["copy"]["size"],
                               "file:checksum": multihash(e["copy"]["md5"])}
    for key, spec in b.specs.items():
        assets[f"source-{key}"] = source_asset(b, key, spec["file"], TIFF)
    geom = {"type": "MultiPolygon", "coordinates": [[[
        [b.bbox[0], b.bbox[1]], [b.bbox[2], b.bbox[1]], [b.bbox[2], b.bbox[3]],
        [b.bbox[0], b.bbox[3]], [b.bbox[0], b.bbox[1]]]]]}
    return {
        "type": "Feature",
        "stac_version": "1.1.0",
        "stac_extensions": [EXT[k] for k in ("portolan", "file", "proj", "raster",
                                             "classification", "table", "render")],
        "id": ITEM,
        "geometry": geom,
        "bbox": b.bbox,
        "properties": {
            "title": f"Local Climate Zones v{b.rec['version'].split('.')[0]}, global, 100 m",
            "description": ("The three rasters of Zenodo record "
                            f"{b.rec['id']} (version {b.rec['version']}) as Cloud Optimized "
                            "GeoTIFFs: the filtered LCZ map (recommended), the raw map, and the "
                            "class probability; with Web Mercator visuals, the class table and "
                            "the authors' readme."),
            "datetime": None,
            "start_datetime": b.start,
            "end_datetime": b.end,
            "created": b.created,
            "updated": b.updated,
            "lcz:version": b.rec["version"],
            "proj:code": "EPSG:4326",
            "proj:shape": h["shape"],
            "proj:transform": h["transform"],
            "proj:bbox": [round(v, 6) for v in h["bounds"]],
            "license": "CC-BY-4.0",
            "renders": renders(b),
        },
        "links": [
            {"rel": "root", "href": "../../catalog.json", "type": "application/json",
             "title": ROOT_TITLE},
            {"rel": "parent", "href": "../collection.json", "type": "application/json",
             "title": COLL_TITLE},
            {"rel": "collection", "href": "../collection.json", "type": "application/json",
             "title": COLL_TITLE},
            {"rel": "license", "href": LICENSE_URL, "type": "text/html",
             "title": "Creative Commons Attribution 4.0 International"},
            {"rel": "via", "href": b.record_url, "type": "text/html",
             "title": f"Zenodo record {b.rec['id']}"},
            {"rel": "cite-as", "href": b.paper_url, "type": "text/html",
             "title": "Demuzere et al. (2022), Earth System Science Data"},
            {"rel": "alternate", "href": browser(f"{COLL}/{ITEM}/{ITEM}.json"),
             "type": "text/html", "title": "Open in the data browser"},
        ],
        "assets": assets,
        "collection": COLL,
    }


def absolute_links(item: dict, rel_path: str) -> dict:
    base = f"{PUBLIC}/{rel_path}"
    row = dict(item)
    row["assets"] = {k: dict(a, href=urllib.parse.urljoin(base, a["href"]))
                     for k, a in item["assets"].items()}
    row["links"] = [{"rel": "self", "href": base, "type": "application/geo+json"}] + [
        dict(link, href=urllib.parse.urljoin(base, link["href"])) for link in item["links"]]
    return row


# -------------------------------------------------------------- collection

def legend(b: Build) -> list[dict]:
    return [{"value": c["value"], "label": f"LCZ {c['lcz']}: {c['title']}", "color": c["color"]}
            for c in b.defn["classes"]]


def probability_legend() -> list[dict]:
    return [{"value": v, "label": f"{v} %", "color": styles.ramp(v / 100)}
            for v in (0, 25, 50, 75, 100)]


def style_for(b: Build, key: str) -> dict:
    spec = b.specs[key]
    v = b.state["visuals"][key]
    entries = legend(b) if spec["kind"] == "class" else probability_legend()
    what = ("in the authors' LCZ colours" if spec["kind"] == "class"
            else "on a viridis ramp from 0 % (purple) to 100 % (yellow)")
    return {
        "version": 8,
        "name": spec["title"],
        "metadata": {
            "description": STYLE_ABOUT[spec["kind"]],
            "portolan:description": (
                f"{spec['title']}, {what}, from the item's Web Mercator visual COG: its internal "
                f"overviews at small scales and its zoom {v['zoom']} cells (about 100 m) when "
                "zoomed in. No data is transparent. Needs maplibre-cog-protocol for cog:// "
                "sources."),
            "portolan:legend": entries,
        },
        "sources": {
            "basemap": {
                "type": "raster", "tileSize": 256,
                "attribution": "Esri, HERE, Garmin, (c) OpenStreetMap contributors",
                "tiles": ["https://services.arcgisonline.com/ArcGIS/rest/services/Canvas/"
                          "World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}"],
            },
            "lcz": {
                "type": "raster", "tileSize": 256, "maxzoom": v["zoom"],
                "url": f"cog://{url(v['path'])}",
                "attribution": "Demuzere et al. (2022), CC BY 4.0",
            },
        },
        "layers": [
            {"id": "basemap", "type": "raster", "source": "basemap"},
            {"id": "lcz", "type": "raster", "source": "lcz",
             "paint": {"raster-resampling": "nearest", "raster-opacity": 0.85}},
        ],
    }


STYLE_ABOUT = {
    "class": "The LCZ classes in the authors' colours, over a light basemap.",
    "probability": "How sure the 50 models were of the raw class, purple (low) to yellow "
                   "(100 %), over a light basemap.",
}


def overview_asset(b: Build) -> dict:
    ov = b.state["overview"]
    return {
        "href": url(ov["path"]),
        "type": COG,
        "roles": ["overview", "visual"],
        "title": "Overview: filtered LCZ map (zoom 6)",
        "description": ("The filtered LCZ map on a zoom 6 Web Mercator grid (about 2.4 km), "
                        "mode-resampled from the 100 m COG, in the authors' colours, as an "
                        "8-bit RGBA COG (transparent where there is no data). A picture of "
                        "the whole map: read values from the item. Built by "
                        "`tools/make_visuals.py`."),
        "file:size": ov["size"],
        "file:checksum": multihash(ov["md5"]),
        "proj:code": "EPSG:3857",
        "proj:shape": ov["shape"],
        "proj:transform": ov["transform"],
        "proj:bbox": ov["proj_bbox"],
        "raster:spatial_resolution": round(ov["transform"][0], 6),
        "start_datetime": b.start,
        "end_datetime": b.end,
        "bands": [{"name": n, "data_type": "uint8"} for n in ("red", "green", "blue", "alpha")],
        "lcz:legend": legend(b),
    }


def collection_for(b: Build, thumb: Path) -> dict:
    assets = {
        "items": {"href": "./items.parquet", "type": PARQUET, "roles": ["collection-mirror"],
                  "title": "Item index (stac-geoparquet)",
                  "description": "Every item of this collection, one row per item."},
        "thumbnail": {"href": "./thumbnail.png", "type": "image/png", "roles": ["thumbnail"],
                      "title": f"Thumbnail: {styles.FRAME[3]}",
                      "description": ("The filtered LCZ map over the Esri World Light Gray "
                                      f"canvas, framed on {styles.FRAME[3]}."),
                      "file:size": thumb.stat().st_size,
                      "file:checksum": multihash(md5_file(thumb))},
        "overview": overview_asset(b),
    }
    for key, spec in b.specs.items():
        assets[f"style-{key}"] = {
            "href": f"./styles/{key}.json", "type": "application/vnd.mapbox.style+json",
            "roles": ["style", "default"] if spec["default"] else ["style"],
            "title": spec["title"],
            "description": f"MapLibre style over the item's visual-{key} COG.",
        }
    item_assets = {key: {k: v for k, v in data_asset(b, key).items()
                         if k in ("type", "roles", "title", "classification:classes")}
                   for key in b.specs}
    item_assets.update({f"visual-{k}": {"type": COG, "roles": ["visual"],
                                        "title": f"Visual: {s['title']} (Web Mercator)"}
                        for k, s in b.specs.items()})
    item_assets["classes"] = {"type": PARQUET, "roles": ["metadata"],
                              "title": "The 17 LCZ classes, with cell counts (Parquet)"}
    return {
        "type": "Collection",
        "stac_version": "1.1.0",
        "stac_extensions": [EXT[k] for k in ("portolan", "item_assets", "file", "proj", "raster",
                                             "classification", "sci", "contacts")],
        "id": COLL,
        "title": COLL_TITLE,
        "description": (
            "The global map of Local Climate Zones (LCZ) by Demuzere et al. (2022), version "
            f"{b.rec['version']}: land cells from {-b.bbox[1]:.0f} S to {b.bbox[3]:.0f} N at "
            "about 100 m classed into one of the 17 zones of Stewart and Oke (2012), ten built types (compact high-rise to heavy industry) "
            f"and seven natural ones, for the nominal year {b.year}. One item holds the "
            "filtered map (recommended), the raw map and the class probability as Cloud "
            "Optimized GeoTIFFs copied from Zenodo, with the class dictionary "
            "(`classification:classes`) and a Parquet class table. `items.parquet` indexes "
            "the item. See the [agent guide](AGENTS.md)."),
        "keywords": ["local climate zones", "LCZ", "urban climate", "urban form",
                     "urban heat island", "land cover", "WUDAPT", "global", "100 m"],
        "license": "CC-BY-4.0",
        "providers": [
            {"name": "Bochum Urban Climate Lab, Ruhr University Bochum",
             "roles": ["producer", "licensor"], "url": LAB,
             "description": ("Matthias Demuzere, Benjamin Bechtel and co-authors produced the "
                             "map (Demuzere et al., 2022) and publish it on Zenodo, record "
                             f"{b.rec['id']} ({b.doi_url}), under CC BY 4.0.")},
            {"name": "Portolan Mirrors", "roles": ["host", "processor"], "url": HOSTING,
             "email": CONTACT,
             "description": ("Converts the GeoTIFFs to COGs and hosts them with Web Mercator "
                             "visuals, an overview, the class table, the item index and the "
                             "documentation.")},
        ],
        "contacts": [{"name": "Portolan Mirrors", "organization": "Portolan Mirrors",
                      "roles": ["maintainer"], "emails": [{"value": CONTACT}]}],
        "extent": {"spatial": {"bbox": [b.bbox]},
                   "temporal": {"interval": [[b.start, b.end]]}},
        "updated": b.updated,
        "lcz:version": b.rec["version"],
        "sci:doi": b.defn["paper"]["doi"],
        "sci:citation": b.citation,
        "sci:publications": [
            {"doi": b.defn["record"]["doi"], "citation": b.data_citation},
            {"doi": b.defn["typology"]["doi"], "citation": b.defn["typology"]["citation"]},
        ],
        "item_assets": item_assets,
        "links": [
            {"rel": "root", "href": "../catalog.json", "type": "application/json",
             "title": ROOT_TITLE},
            {"rel": "parent", "href": "../catalog.json", "type": "application/json",
             "title": ROOT_TITLE},
            *doc_links(),
            {"rel": "license", "href": LICENSE_URL, "type": "text/html",
             "title": "Creative Commons Attribution 4.0 International"},
            {"rel": "via", "href": b.record_url, "type": "text/html",
             "title": f"Zenodo record {b.rec['id']} (version {b.rec['version']})"},
            {"rel": "cite-as", "href": b.paper_url, "type": "text/html",
             "title": "Demuzere et al. (2022), Earth System Science Data"},
            {"rel": "describedby", "href": b.paper_url, "type": "text/html",
             "title": "The paper that describes the map"},
            {"rel": "item", "href": f"./{ITEM}/{ITEM}.json", "type": "application/geo+json",
             "title": f"Local Climate Zones v{b.rec['version'].split('.')[0]}"},
            *nav_links(f"{COLL}/collection.json"),
        ],
        "assets": assets,
    }


# -------------------------------------------------------------------- docs

def class_table(b: Build) -> str:
    f, r = b.counts("lcz_filter"), b.counts("lcz")
    tf, tr = sum(f[1:18]), sum(r[1:18])
    rows = ["| Code | LCZ | Class | Colour | Share of mapped cells, filtered | Raw |",
            "|---|---|---|---|---|---|"]
    for c in b.defn["classes"]:
        v = c["value"]
        rows.append(f"| {v} | {c['lcz']} | {c['title']} | `{c['color']}` | "
                    f"{100 * f[v] / tf:.3f}% | {100 * r[v] / tr:.3f}% |")
    return "\n".join(rows)


def files_table(b: Build) -> str:
    rows = ["| Asset | File | Size | Statistics |", "|---|---|---|---|"]
    for key, spec in b.specs.items():
        r = b.rasters[key]
        st = r["cog"]["header"]["statistics"]
        stat = (f"mean {st['STATISTICS_MEAN']:.1f}, {st['STATISTICS_VALID_PERCENT']:.1f}% "
                "of cells valid" if st else "")
        rows.append(f"| `{key}` | {spec['file']} | {gb(r['cog']['size'])} | {stat} |")
    return "\n".join(rows)


def built_share(b: Build) -> str:
    f = b.counts("lcz_filter")
    return f"{100 * sum(f[1:11]) / sum(f[1:18]):.2f}%"


def point_recipe(b: Build) -> str:
    lon, lat, place = styles.POINT
    item_json = url(f"{COLL}/{ITEM}/{ITEM}.json")
    return f"""```python
import duckdb
import rasterio

lon, lat = {lon}, {lat}  # {place}
con = duckdb.connect()
con.execute("INSTALL httpfs; LOAD httpfs")
# The asset hrefs, from the stac-geoparquet index.
hrefs = con.execute(\"\"\"
    SELECT assets.lcz_filter.href, assets.lcz.href, assets.probability.href,
           assets.classes.href
    FROM read_parquet('{url(f'{COLL}/items.parquet')}')
    WHERE id = '{ITEM}'
\"\"\").fetchall()[0]
codes = []
for href in hrefs[:3]:
    with rasterio.open(href) as ds:  # EPSG:4326, so lon/lat sample directly
        codes.append(int(next(ds.sample([(lon, lat)]))[0]))
lcz, title = con.execute(
    "SELECT lcz, title FROM read_parquet(?) WHERE value = ?", [hrefs[3], codes[0]]
).fetchall()[0]
print(f"filtered LCZ {{codes[0]}} ({{lcz}}: {{title}}), raw LCZ {{codes[1]}}, "
      f"probability {{codes[2]}}%")
```

<!-- output -->
```text
{b.state['point']['output']}
```

The same hrefs are in the item JSON ({item_json}) under `assets`."""


def class_sql(b: Build) -> str:
    cp = url(b.state["classes_parquet"]["path"])
    return f"""```sql
INSTALL httpfs; LOAD httpfs;
SELECT "group",
       round(sum(cells_filter) * 1e-6, 1) AS million_cells,
       round(100 * sum(cells_filter) / sum(sum(cells_filter)) OVER (), 2) AS pct
FROM read_parquet('{cp}')
GROUP BY ALL ORDER BY "group";
```"""


LIMITATIONS = [
    "- The map is the product of crowd-sourced training areas and random forest models, and "
    "the readme says it \"will naturally contain some errors\". The paper reports overall "
    "accuracy scores above 70 % for all its OA metrics from bootstrap cross-validation, about "
    "95 % for built versus natural, and class-wise scores for the built zones from "
    "50 % (LCZ 1, compact high-rise) to 78 % (LCZ 6, open low-rise); LCZ 1, 4, 5, 7 and 10 "
    "are the least accurate. These figures describe the paper's version 1; the record gives "
    "no separate accuracy for version 3.",
    "- The paper notes that the cross-validation checks only the consistency of the training "
    "areas, not their semantic correctness, and that LCZ 7 (lightweight low-rise, often "
    "informal settlements) has a mixed signature that is hard to classify.",
    "- The seven natural classes cannot describe the variety of natural ecosystems; the "
    "readme advises combining the built classes with another land cover product where that "
    "matters.",
    "- The map is \"representative for the nominal year of 2018\" (readme). Version 3 changed "
    "the canopy height input for remote areas such as islands; version 2 added Iceland.",
    "- Open water is mostly no data (0): the sea is masked, and large inland waters are a mix "
    "of no data and LCZ G (water). In the Caspian Sea the source shows rectangular blocks of "
    "each, visible on the overview.",
    "- The colour table in the GeoTIFFs (used here) differs from the hex codes in the authors' "
    "readme table, which the readme calls the official scheme and says is embedded (for "
    "example LCZ 1 is `#8c0000` in the file and `#910613` in the readme). This catalog keeps "
    "the file's colours; the readme's are in `tools/lcz.json` (`readme_color`) in the source "
    "repository.",
]


def lat(v: float) -> str:
    return f"{abs(v):.0f} {'S' if v < 0 else 'N'}"


def lon(v: float) -> str:
    return f"{abs(v):.0f} {'W' if v < 0 else 'E'}"


def extent_limitation(b: Build) -> str:
    w, s, e, n = b.bbox
    return (f"- The grid covers {lon(w)} to {lon(e)} and {lat(s)} to {lat(n)}. Not mapped: longitudes 180 W to {-w:.0f} W (Tonga, Samoa, the "
            "Chatham Islands, eastern Chukotka and the central Aleutians), Antarctica, and land "
            f"north of {n:.0f} N.")


def collection_readme(b: Build) -> str:
    v = b.state["visuals"]["lcz_filter"]
    return f"""# {COLL_TITLE}

{nav_line(f'{COLL}/collection.json')}

A Local Climate Zone (LCZ) is a type of urban or rural landscape with a typical mix of
buildings, paving, vegetation and materials, and so a typical local climate (Stewart and Oke,
2012, [{b.defn['typology']['doi']}](https://doi.org/{b.defn['typology']['doi']})). This map by
Demuzere et al. ([2022]({b.paper_url})) assigns every land cell between {lat(b.bbox[1])} and
{lat(b.bbox[3])} (see the limitations for gaps), at {b.resolution:.6f} degrees
(about 100 m), to one of the 17 zones: ten built (LCZ 1 to 10) and
seven natural (LCZ A to G, stored as 11 to 17). The readme notes that each LCZ type is
associated with generic values of the urban canopy parameters that atmospheric models need. It was made by the Bochum Urban Climate Lab at Ruhr University Bochum and is
published on [Zenodo]({b.record_url}) as version {b.rec['version']}
({b.rec['publication_date']}). Built cells are {built_share(b)} of the mapped cells of the
filtered map. See the [agent guide](AGENTS.md) for recipes.

## Item

One item, [`{ITEM}`]({browser(f'{COLL}/{ITEM}/{ITEM}.json')}), holds the three rasters, each
{fmt_int(b.header['shape'][1])} x {fmt_int(b.header['shape'][0])} cells (columns x rows) in
EPSG:4326, Byte, nodata 0:

{files_table(b)}

- `lcz_filter` is the map the authors recommend; `lcz` is the same map before their
  morphological Gaussian filter.
- `probability` is the share of the 50 LCZ models that chose the raw map's class, in percent.
- `visual-*`: each raster on the Web Mercator zoom {v['zoom']} grid with its colours, for web
  maps.
- `classes`: Parquet, one row per class, with the cell counts of both maps.
- `readme` and `preview`: the authors' readme.txt and figure, byte for byte.
- `source-*`: the Zenodo originals, kept as provenance.

## Classes

The 17 classes, with the colours of the authors' colour table and their share of the mapped
cells (generated from `classes.parquet`):

{class_table(b)}

Each class's `classification:classes` entry on the data assets gives the same code, name,
colour and a short description.

## Quickstart

The three values at one point, and the class name:

{point_recipe(b)}

## Maps

- `styles/lcz_filter.json` (default), `styles/lcz.json`, `styles/probability.json`: each
  draws the item's visual COG over a light basemap, down to its zoom {v['zoom']} cells.
- The item's `renders` draw the 100 m data COGs with the same colours.
- `overview` is a zoom 6 RGBA picture of the whole filtered map.

## Use and limits

- Uses the sources name: the readme says the LCZ typology was "originally designed as a new
  framework for urban heat island studies", and the paper presents the map as input for
  climate model development (each zone has generic urban canopy parameters) and for
  evidence-based urban planning.
- Not suited to: decisions about single buildings or parcels (a cell is about 100 m and
  holds the zone of its surroundings); describing natural ecosystems (seven broad natural
  classes; the readme advises another land cover product); measuring change, since the map is
  one snapshot for the nominal year {b.year}.
- Uncertainty as data: `probability` gives, per cell, the share of the 50 models that chose
  the raw class. Its mean is {b.rasters['probability']['cog']['header']['statistics']['STATISTICS_MEAN']:.1f}%
  over mapped cells. It scores the raw map: mask `lcz` by a threshold that suits the use
  before you rely on the least accurate classes (LCZ 1, 4, 5, 7 and 10, below); with
  `lcz_filter`, the value applies only where both maps give the same class.

## Known limitations

{chr(10).join(LIMITATIONS + [extent_limitation(b)])}

## License

[CC BY 4.0]({LICENSE_URL}). The readme also asks that the authors and WUDAPT contributors be
acknowledged. Cite the paper: {b.citation} The data: {b.data_citation}

## Provenance

`tools/convert.py` downloads each file from the [Zenodo record]({b.record_url}) one request at
a time, checks it against the MD5 Zenodo lists, writes a COG with `gdal_translate -of COG`
(DEFLATE, 512 px tiles), and checks that every {b.rasters['lcz_filter']['stripe_rows']}-row stripe of the COG equals the
source's. `tools/make_visuals.py` writes the visuals, the overview and the thumbnail.
Tracking issue: [portolan-data#56]({ISSUE}).
"""


def collection_agents(b: Build) -> str:
    return f"""# Agent guide: {COLL_TITLE}

{nav_line(f'{COLL}/collection.json')}

The catalog-wide guide is [../AGENTS.md](../AGENTS.md); the [README](README.md) has the point
quickstart and the class table.

## Decoding

- Cell values 1 to 10 are LCZ 1 to 10 (built); 11 to 17 are LCZ A to G (natural); 0 is no
  data. `classes.parquet` maps `value` to `lcz`, `name`, `title`, `group` and `color`, and
  `classification:classes` on the `lcz_filter` and `lcz` assets carries the same.
- `probability` is a percentage (0 to 100) of the 50 models that agreed with the raw class.
  It describes `lcz`, not `lcz_filter`.
- Use `lcz_filter` unless you need the unfiltered classes.

## Recipe: built versus natural cells

{class_sql(b)}

## Recipe: a window, not the whole band

Each raster has {fmt_int(b.header['shape'][0] * b.header['shape'][1])} cells: read windows or
internal overviews. The LCZ classes around central Paris:

```python
import rasterio
from rasterio.windows import from_bounds
import numpy as np

href = "{url(b.rasters['lcz_filter']['cog']['path'])}"
with rasterio.open(href) as ds:
    win = from_bounds(2.25, 48.80, 2.42, 48.92, ds.transform)
    arr = ds.read(1, window=win)
values, counts = np.unique(arr[arr > 0], return_counts=True)
print(dict(zip(values.tolist(), counts.tolist())))
```

## Quirks

- The cells are square in degrees ({b.resolution:.9f}), so they are about 100 m north-south
  everywhere but narrower east-west away from the equator. Weight areas by the cosine of
  latitude, or reproject, before you sum them.
- The visual COGs are pictures on a Web Mercator grid; read values from the data COGs.

## Provenance

The three COGs are the authors' `{FILES['lcz_filter']}`, `{FILES['lcz']}` and
`{FILES['probability']}` from Zenodo record [{b.rec['id']}]({b.record_url}), checked against
Zenodo's MD5s and copied cell for cell (every {b.rasters['lcz_filter']['stripe_rows']}-row
stripe compared); the item's `source-*` assets link the originals. `tools/convert.py` and
`tools/make_visuals.py` in the [source repository]({REPO}) did the work.

## Related

The [ESA WorldCover](https://data.source.coop/portolan-mirrors/esa-worldcover/catalog.json)
mirror maps land cover at 10 m with a wider set of natural classes, which the LCZ readme
suggests combining with the built zones.
"""


def root_catalog(b: Build) -> dict:
    return {
        "type": "Catalog",
        "stac_version": "1.1.0",
        "stac_extensions": [PORTOLAN_SCHEMA],
        "id": SLUG,
        "title": ROOT_TITLE,
        "description": (
            "The global 100 m map of Local Climate Zones by Demuzere et al. (2022), version "
            f"{b.rec['version']}, from the Bochum Urban Climate Lab at Ruhr University Bochum: "
            "17 zones of urban form and land cover, for urban climate research and climate "
            "models. This mirror copies the authors' GeoTIFFs from Zenodo to Cloud Optimized "
            "GeoTIFFs on Source Cooperative. See the [agent guide](AGENTS.md)."),
        "updated": b.updated,
        "links": [
            {"rel": "root", "href": "./catalog.json", "type": "application/json",
             "title": ROOT_TITLE},
            {"rel": "self", "href": f"{PUBLIC}/catalog.json", "type": "application/json"},
            *doc_links(),
            {"rel": "child", "href": f"./{COLL}/collection.json", "type": "application/json",
             "title": COLL_TITLE},
            {"rel": "license", "href": LICENSE_URL, "type": "text/html",
             "title": "Creative Commons Attribution 4.0 International"},
            {"rel": "via", "href": b.record_url, "type": "text/html",
             "title": f"Zenodo record {b.rec['id']}"},
            {"rel": "icon", "href": "./_assets/logo.png", "type": "image/png",
             "title": "Portolan Mirrors logo (the host's)"},
            *nav_links("catalog.json"),
        ],
    }


def root_readme(b: Build) -> str:
    return f"""# {ROOT_TITLE}

{nav_line('catalog.json')}

Which parts of a city are compact high-rise, which are open low-rise, and where do the
natural surfaces begin? The global map of Local Climate Zones answers that for the land
between {-b.bbox[1]:.0f} S and {b.bbox[3]:.0f} N at about 100 m, with the 17-zone typology of Stewart and Oke (2012).
The authors' readme says the typology was designed for urban heat island studies, and the
[paper]({b.paper_url}) presents the map as input for climate model development and climate-sensitive urban
planning (see
the collection's [Use and limits](lcz/README.md#use-and-limits)). Demuzere, Bechtel and co-authors at the Bochum Urban Climate Lab, Ruhr University
Bochum, made it ([Earth System Science Data, 2022]({b.paper_url})) and publish it on
[Zenodo]({b.record_url}).

This catalog mirrors version {b.rec['version']} ({b.rec['publication_date']}): the filtered
map, the raw map and the class probability, copied from Zenodo's GeoTIFFs to Cloud Optimized
GeoTIFFs, so a reader can sample a point or a city window over HTTP without the
{gb(sum(f['size'] for f in b.rec['files'].values()))} download.

| Collection | Docs |
|---|---|
| [{COLL_TITLE}]({browser(f'{COLL}/collection.json')}) | [README]({COLL}/README.md), [agent guide]({COLL}/AGENTS.md) |

## License

[CC BY 4.0]({LICENSE_URL}). Cite: {b.citation}

## How this mirror stays current

The dataset is static: a new version is a new Zenodo version of the same concept
([{b.defn['record']['concept_doi']}]({b.concept_url})). A weekly GitHub Actions job asks
Zenodo for the newest version and the mirrored files' checksums, and opens an issue in the
[source repository]({REPO}) when either changes; a maintainer then reruns the conversion.
"""


def root_agents(b: Build) -> str:
    return f"""# Agent guide: {ROOT_TITLE}

{nav_line('catalog.json')}

One collection, `{COLL}`, with one item, `{ITEM}`, and an index at
`{url(f'{COLL}/items.parquet')}`. Read the [collection guide]({COLL}/AGENTS.md) for the codes
and recipes, and the [collection README]({COLL}/README.md) for the point quickstart.

## Files and keys

- Data assets (COG, EPSG:4326, Byte, nodata 0): `lcz_filter` (recommended LCZ classes),
  `lcz` (raw classes), `probability` (percent).
- `classes` (Parquet): join key `value` = the cell value.
- `visual-*`: Web Mercator pictures for web maps; never read values from them.

## The item from the index

```sql
INSTALL httpfs; LOAD httpfs;
SELECT id, assets.lcz_filter.href AS cog, assets.lcz_filter."file:size" AS bytes
FROM read_parquet('{url(f'{COLL}/items.parquet')}');
```

## Provenance

`tools/convert.py`, `tools/make_visuals.py` and `tools/build_catalog.py` in
[{REPO}]({REPO}) write every file here; see its AGENTS.md. Source: Zenodo record
[{b.rec['id']}]({b.record_url}).
"""


# ------------------------------------------------------------------- build

def build(from_published: bool = False) -> Build:
    import rustac

    if from_published:
        download_published()
    state = json.loads(STATE_FILE.read_text())
    problems = state_problems(state)
    if problems:
        raise SystemExit(f"{STATE_FILE}: {problems[:6]}")
    b = Build(state)
    cdir = CATALOG / COLL
    for sub in cdir.iterdir() if cdir.exists() else []:
        if sub.is_dir() and sub.name != "styles":
            shutil.rmtree(sub)
    item = item_for(b)
    rel = f"{COLL}/{ITEM}/{ITEM}.json"
    dump(CATALOG / rel, item)
    rustac.write_sync(str(cdir / "items.parquet"), [absolute_links(item, rel)])
    for key in b.specs:
        dump(cdir / "styles" / f"{key}.json", style_for(b, key))
    write_text(cdir / "README.md", collection_readme(b))
    write_text(cdir / "AGENTS.md", collection_agents(b))
    thumb = cdir / "thumbnail.png"
    if not thumb.exists() or md5_file(thumb) != state["thumbnail"]["md5"]:
        raise SystemExit(f"{thumb} is not the recorded thumbnail; run tools/make_visuals.py")
    coll = collection_for(b, thumb)
    pq = cdir / "items.parquet"
    coll["assets"]["items"].update({"file:size": pq.stat().st_size,
                                    "file:checksum": multihash(md5_file(pq))})
    for key in b.specs:
        sp = cdir / "styles" / f"{key}.json"
        coll["assets"][f"style-{key}"].update(
            {"file:size": sp.stat().st_size, "file:checksum": multihash(md5_file(sp))})
    dump(cdir / "collection.json", coll)
    dump(CATALOG / "catalog.json", root_catalog(b))
    write_text(CATALOG / "README.md", root_readme(b))
    write_text(CATALOG / "AGENTS.md", root_agents(b))
    print(f"{COLL}: 1 item", flush=True)
    return b


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--from-published", action="store_true",
                    help="download the state from the bucket's sync/ folder first")
    args = ap.parse_args()
    build(args.from_published)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
