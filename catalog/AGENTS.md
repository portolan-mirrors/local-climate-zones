# Agent guide: Global map of Local Climate Zones

[Open in data browser](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/local-climate-zones/catalog.json) · [Source repository](https://github.com/portolan-mirrors/local-climate-zones) · [Report a problem](https://github.com/portolan-mirrors/local-climate-zones/issues) · [Hosting repository](https://source.coop/portolan-mirrors/local-climate-zones)

One collection, `lcz`, with one item, `lcz-v3`, and an index at
`https://data.source.coop/portolan-mirrors/local-climate-zones/lcz/items.parquet`. Read the [collection guide](lcz/AGENTS.md) for the codes
and recipes, and the [collection README](lcz/README.md) for the point quickstart.

## Files and keys

- Data assets (COG, EPSG:4326, Byte, nodata 0): `lcz_filter` (recommended LCZ classes),
  `lcz` (raw classes), `probability` (percent).
- `classes` (Parquet): join key `value` = the cell value.
- `visual-*`: Web Mercator pictures for web maps; never read values from them.

## The item from the index

```sql
INSTALL httpfs; LOAD httpfs;
SELECT id, assets.lcz_filter.href AS cog, assets.lcz_filter."file:size" AS bytes
FROM read_parquet('https://data.source.coop/portolan-mirrors/local-climate-zones/lcz/items.parquet');
```

## Provenance

`tools/convert.py`, `tools/make_visuals.py` and `tools/build_catalog.py` in
[https://github.com/portolan-mirrors/local-climate-zones](https://github.com/portolan-mirrors/local-climate-zones) write every file here; see its AGENTS.md. Source: Zenodo record
[8419340](https://zenodo.org/records/8419340).
