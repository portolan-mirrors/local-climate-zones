# Agent guide: Global Local Climate Zones, 100 m (v3)

[Open in data browser](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/local-climate-zones/lcz/collection.json) · [Source repository](https://github.com/portolan-mirrors/local-climate-zones) · [Report a problem](https://github.com/portolan-mirrors/local-climate-zones/issues) · [Hosting repository](https://source.coop/portolan-mirrors/local-climate-zones)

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

```sql
INSTALL httpfs; LOAD httpfs;
SELECT "group",
       round(sum(cells_filter) * 1e-6, 1) AS million_cells,
       round(100 * sum(cells_filter) / sum(sum(cells_filter)) OVER (), 2) AS pct
FROM read_parquet('https://data.source.coop/portolan-mirrors/local-climate-zones/lcz/lcz-v3/classes.parquet')
GROUP BY ALL ORDER BY "group";
```

## Recipe: a window, not the whole band

Each raster has 60,778,771,900 cells: read windows or
internal overviews. The LCZ classes around central Paris:

```python
import rasterio
from rasterio.windows import from_bounds
import numpy as np

href = "https://data.source.coop/portolan-mirrors/local-climate-zones/lcz/lcz-v3/lcz_filter_v3.tif"
with rasterio.open(href) as ds:
    win = from_bounds(2.25, 48.80, 2.42, 48.92, ds.transform)
    arr = ds.read(1, window=win)
values, counts = np.unique(arr[arr > 0], return_counts=True)
print(dict(zip(values.tolist(), counts.tolist())))
```

## Quirks

- The cells are square in degrees (0.000898315), so they are about 100 m north-south
  everywhere but narrower east-west away from the equator. Weight areas by the cosine of
  latitude, or reproject, before you sum them.
- The visual COGs are pictures on a Web Mercator grid; read values from the data COGs.

## Provenance

The three COGs are the authors' `lcz_filter_v3.tif`, `lcz_v3.tif` and
`lcz_probability_v3.tif` from Zenodo record [8419340](https://zenodo.org/records/8419340), checked against
Zenodo's MD5s and copied cell for cell (every 512-row
stripe compared); the item's `source-*` assets link the originals. `tools/convert.py` and
`tools/make_visuals.py` in the [source repository](https://github.com/portolan-mirrors/local-climate-zones) did the work.

## Related

The [ESA WorldCover](https://data.source.coop/portolan-mirrors/esa-worldcover/catalog.json)
mirror maps land cover at 10 m with a wider set of natural classes, which the LCZ readme
suggests combining with the built zones.
