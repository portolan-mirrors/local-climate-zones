# Global map of Local Climate Zones v3: Portolan mirror

[Open in data browser](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/local-climate-zones/catalog.json) · [Source repository](https://github.com/portolan-mirrors/local-climate-zones) · [Report a problem](https://github.com/portolan-mirrors/local-climate-zones/issues) · [Hosting repository](https://source.coop/portolan-mirrors/local-climate-zones)

This repository builds and maintains a [Portolan](https://www.portolan-sdi.org/) catalog
of the global 100 m map of Local Climate Zones by Demuzere et al.
([2022](https://doi.org/10.5194/essd-14-3835-2022)), version 3 of
[Zenodo record 8419340](https://zenodo.org/records/8419340), from the Bochum Urban
Climate Lab at Ruhr University Bochum.

The catalog has one collection, `lcz`, with one item, `lcz-v3`, which holds:

| Asset | What |
|---|---|
| `lcz_filter` | The recommended LCZ map (17 classes), COG |
| `lcz` | The raw LCZ map, before the authors' filter, COG |
| `probability` | The share of models that chose the raw class (%), COG |
| `visual-*` | Each raster on the Web Mercator zoom 10 grid, for web maps |
| `classes` | The 17 classes with names, colours and cell counts, Parquet |
| `readme`, `preview` | The authors' readme.txt and figure |
| `source-*` | Links to the Zenodo originals (provenance) |

Zenodo serves plain tiled GeoTIFFs, so this mirror converts each to a Cloud Optimized
GeoTIFF with the same Byte cells (checked stripe by stripe against the source) and the
authors' colour table, and hosts it on Source Cooperative. The collection also has a
zoom 6 RGBA overview, three MapLibre styles and a stac-geoparquet `items.parquet`.

- Catalog: <https://data.source.coop/portolan-mirrors/local-climate-zones/catalog.json>
- License: CC BY 4.0 (Zenodo record and the authors' readme). Cite Demuzere et al.
  (2022), <https://doi.org/10.5194/essd-14-3835-2022>.
- Contact: nissim@radiant.earth
- Tracking issue: [portolan-data#56](https://github.com/portolan-sdi/portolan-data/issues/56)

## Layout

| Path | What |
|---|---|
| `tools/lcz.json` | The Zenodo record, the three rasters and the 17 classes |
| `tools/zenodo.py` | Rate-limited reads of the Zenodo API |
| `tools/convert.py` | Download, MD5 check, COG, lossless check, class table (maintainer's VM) |
| `tools/make_visuals.py` | Visual COGs, overview, thumbnail, documented point sample |
| `tools/styles.py` | Colours and the thumbnail frame |
| `tools/build_catalog.py` | Every STAC object and document under `catalog/` |
| `tools/check_upstream.py` | The weekly change detection |
| `tools/upload_data.py`, `tools/publish.py`, `tools/publish_state.py` | Uploads |
| `catalog/` | The published catalog (tracked metadata; the item is generated) |
| `tests/` | The gates (`python3 tests/run_all.py`) |

See [AGENTS.md](AGENTS.md) for how to rebuild and publish.

## How this mirror stays current

The dataset is static: the authors released v3 in October 2023, and a new version would be
a new Zenodo record of the same concept (DOI 10.5281/zenodo.6364593).
`.github/workflows/sync.yml` runs weekly. It makes two requests to Zenodo's API, a second
apart: the mirrored record (version, file sizes, MD5s) and the concept's newest version. It
compares them with the state the published catalog was built from (`sync/state.json` in
the bucket), writes the result to
[`sync/check.json`](https://data.source.coop/portolan-mirrors/local-climate-zones/sync/check.json)
with the organization's OIDC role, and downloads nothing.

A GitHub-hosted runner cannot rebuild the mirror: the GeoTIFFs are 12 GB and the COGs and
visuals need about twice that again. So when a new version appears, the job opens the issue
"Zenodo record changed upstream: manual rebuild needed", and a maintainer reruns the
conversion (AGENTS.md, Rebuilding). The same weekly run checks that the published metadata
equals this repository's main branch and that every documented query runs; a failure opens
"Scheduled sync check failed", and the next clean run closes it.

Metadata changes publish on merge: `.github/workflows/publish.yml` rebuilds the tree from
the published state and uploads the changed catalog files through the OIDC role.
