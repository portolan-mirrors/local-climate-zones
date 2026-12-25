# Global Local Climate Zones, 100 m (v3)

[Open in data browser](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/local-climate-zones/lcz/collection.json) · [Source repository](https://github.com/portolan-mirrors/local-climate-zones) · [Report a problem](https://github.com/portolan-mirrors/local-climate-zones/issues) · [Hosting repository](https://source.coop/portolan-mirrors/local-climate-zones)

A Local Climate Zone (LCZ) is a type of urban or rural landscape with a typical mix of
buildings, paving, vegetation and materials, and so a typical local climate (Stewart and Oke,
2012, [10.1175/BAMS-D-11-00019.1](https://doi.org/10.1175/BAMS-D-11-00019.1)). This map by
Demuzere et al. ([2022](https://doi.org/10.5194/essd-14-3835-2022)) assigns every land cell between 60 S and
80 N (see the limitations for gaps), at 0.000898 degrees
(about 100 m), to one of the 17 zones: ten built (LCZ 1 to 10) and
seven natural (LCZ A to G, stored as 11 to 17). Each zone comes with generic urban canopy
parameters, which is what makes the map useful for urban heat studies and to set up climate
models. It was made by the Bochum Urban Climate Lab at Ruhr University Bochum and is
published on [Zenodo](https://zenodo.org/records/8419340) as version 3.0.0
(2023-10-08). Built cells are 2.82% of the mapped cells of the
filtered map. See the [agent guide](AGENTS.md) for recipes.

## Item

One item, [`lcz-v3`](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/local-climate-zones/lcz/lcz-v3/lcz-v3.json), holds the three rasters, each
389,620 x 155,995 cells (columns x rows) in
EPSG:4326, Byte, nodata 0:

| Asset | File | Size | Statistics |
|---|---|---|---|
| `lcz_filter` | lcz_filter_v3.tif | 1.70 GB | mean 13.2, 29.1% of cells valid |
| `lcz` | lcz_v3.tif | 2.19 GB | mean 13.2, 29.1% of cells valid |
| `probability` | lcz_probability_v3.tif | 10.85 GB | mean 82.2, 29.1% of cells valid |

- `lcz_filter` is the map the authors recommend; `lcz` is the same map before their
  morphological Gaussian filter.
- `probability` is the share of the 50 LCZ models that chose the raw map's class, in percent.
- `visual-*`: each raster on the Web Mercator zoom 10 grid with its colours, for web
  maps.
- `classes`: Parquet, one row per class, with the cell counts of both maps.
- `readme` and `preview`: the authors' readme.txt and figure, byte for byte.
- `source-*`: the Zenodo originals, kept as provenance.

## Classes

The 17 classes, with the colours of the authors' colour table and their share of the mapped
cells (generated from `classes.parquet`):

| Code | LCZ | Class | Colour | Share of mapped cells, filtered | Raw |
|---|---|---|---|---|---|
| 1 | 1 | Compact highrise | `#8c0000` | 0.001% | 0.001% |
| 2 | 2 | Compact midrise | `#d10000` | 0.008% | 0.009% |
| 3 | 3 | Compact lowrise | `#ff0000` | 0.045% | 0.055% |
| 4 | 4 | Open highrise | `#bf4d00` | 0.006% | 0.010% |
| 5 | 5 | Open midrise | `#ff6600` | 0.022% | 0.026% |
| 6 | 6 | Open lowrise | `#ff9955` | 0.566% | 0.627% |
| 7 | 7 | Lightweight low-rise | `#faee05` | 0.001% | 0.002% |
| 8 | 8 | Large lowrise | `#bcbcbc` | 0.200% | 0.235% |
| 9 | 9 | Sparsely built | `#ffccaa` | 1.966% | 2.389% |
| 10 | 10 | Heavy industry | `#555555` | 0.003% | 0.004% |
| 11 | A | Dense trees | `#006a00` | 30.633% | 30.301% |
| 12 | B | Scattered trees | `#00aa00` | 8.097% | 8.093% |
| 13 | C | Bush, scrub | `#648525` | 6.668% | 6.691% |
| 14 | D | Low plants | `#b9db79` | 23.762% | 23.488% |
| 15 | E | Bare rock or paved | `#000000` | 9.500% | 9.516% |
| 16 | F | Bare soil or sand | `#fbf7ae` | 15.290% | 15.320% |
| 17 | G | Water | `#6a6aff` | 3.232% | 3.232% |

Each class's `classification:classes` entry on the data assets gives the same code, name,
colour and a short description.

## Quickstart

The three values at one point, and the class name:

```python
import duckdb
import rasterio

lon, lat = -73.9855, 40.758  # Midtown Manhattan, New York
con = duckdb.connect()
con.execute("INSTALL httpfs; LOAD httpfs")
# The asset hrefs, from the stac-geoparquet index.
hrefs = con.execute("""
    SELECT assets.lcz_filter.href, assets.lcz.href, assets.probability.href,
           assets.classes.href
    FROM read_parquet('https://data.source.coop/portolan-mirrors/local-climate-zones/lcz/items.parquet')
    WHERE id = 'lcz-v3'
""").fetchall()[0]
codes = []
for href in hrefs[:3]:
    with rasterio.open(href) as ds:  # EPSG:4326, so lon/lat sample directly
        codes.append(int(next(ds.sample([(lon, lat)]))[0]))
lcz, title = con.execute(
    "SELECT lcz, title FROM read_parquet(?) WHERE value = ?", [hrefs[3], codes[0]]
).fetchall()[0]
print(f"filtered LCZ {codes[0]} ({lcz}: {title}), raw LCZ {codes[1]}, "
      f"probability {codes[2]}%")
```

<!-- output -->
```text
filtered LCZ 1 (1: Compact highrise), raw LCZ 1, probability 100%
```

The same hrefs are in the item JSON (https://data.source.coop/portolan-mirrors/local-climate-zones/lcz/lcz-v3/lcz-v3.json) under `assets`.

## Maps

- `styles/lcz_filter.json` (default), `styles/lcz.json`, `styles/probability.json`: each
  draws the item's visual COG over a light basemap, down to its zoom 10 cells.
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
  one snapshot for the nominal year 2018.
- Uncertainty as data: `probability` gives, per cell, the share of the 50 models that chose
  the raw class. Its mean is 82.2%
  over mapped cells. It scores the raw map: mask `lcz` by a threshold that suits the use
  before you rely on the least accurate classes (LCZ 1, 4, 5, 7 and 10, below); with
  `lcz_filter`, the value applies only where both maps give the same class.

## Known limitations

- The map is the product of crowd-sourced training areas and random forest models, and the readme says it "will naturally contain some errors". The paper reports overall accuracy scores above 70 % for all its OA metrics from bootstrap cross-validation, about 95 % for built versus natural, and class-wise scores for the built zones from 50 % (LCZ 1, compact high-rise) to 78 % (LCZ 6, open low-rise); LCZ 1, 4, 5, 7 and 10 are the least accurate. These figures describe the paper's version 1; the record gives no separate accuracy for version 3.
- The paper notes that the cross-validation checks only the consistency of the training areas, not their semantic correctness, and that LCZ 7 (lightweight low-rise, often informal settlements) has a mixed signature that is hard to classify.
- The seven natural classes cannot describe the variety of natural ecosystems; the readme advises combining the built classes with another land cover product where that matters.
- The map is "representative for the nominal year of 2018" (readme). Version 3 changed the canopy height input for remote areas such as islands; version 2 added Iceland.
- Open water is mostly no data (0): the sea is masked, and large inland waters are a mix of no data and LCZ G (water). In the Caspian Sea the source shows rectangular blocks of each, visible on the overview.
- The colour table in the GeoTIFFs (used here) differs from the hex codes in the authors' readme table, which the readme calls the official scheme and says is embedded (for example LCZ 1 is `#8c0000` in the file and `#910613` in the readme). This catalog keeps the file's colours; the readme's are in `tools/lcz.json` (`readme_color`) in the source repository.
- The grid covers 170 W to 180 E and 60 S to 80 N. Not mapped: longitudes 180 W to 170 W (Tonga, Samoa, the Chatham Islands, eastern Chukotka and the central Aleutians), Antarctica, and land north of 80 N.

## License

[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The readme also asks that the authors and WUDAPT contributors be
acknowledged. Cite the paper: Demuzere, M., Kittner, J., Martilli, A., Mills, G., Moede, C., Stewart, I. D., van Vliet, J., and Bechtel, B.: A global map of local climate zones to support earth system modelling and urban-scale environmental science, Earth Syst. Sci. Data, 14, 3835-3873, https://doi.org/10.5194/essd-14-3835-2022, 2022. The data: Demuzere, M., Kittner, J., Martilli, A., Mills, G., Moede, C., Stewart, I. D., van Vliet, J., and Bechtel, B.: Global map of Local Climate Zones (version 3.0.0), Zenodo, https://doi.org/10.5281/zenodo.8419340, 2023.

## Provenance

`tools/convert.py` downloads each file from the [Zenodo record](https://zenodo.org/records/8419340) one request at
a time, checks it against the MD5 Zenodo lists, writes a COG with `gdal_translate -of COG`
(DEFLATE, 512 px tiles), and checks that every 512-row stripe of the COG equals the
source's. `tools/make_visuals.py` writes the visuals, the overview and the thumbnail.
Tracking issue: [portolan-data#56](https://github.com/portolan-sdi/portolan-data/issues/56).
