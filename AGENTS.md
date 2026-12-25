<!-- ops-sync:begin — synced from portolan-sdi/portolan-ops. Edit there, not here. -->
# Portolan agent norms

All agents MUST read this document before starting work, with no exceptions, ever. (Claude Code does not read `AGENTS.md` but imports this file via a one-line `CLAUDE.md`.) Most of this content is synced downstream from `portolan-ops`. Put repo-specific instructions in `AGENTS.md`, never in `CLAUDE.md`, which the sync overwrites.

## Ground rules

Before you start work, read [norms/repos.md](https://github.com/portolan-sdi/portolan-ops/blob/main/norms/repos.md). Also read each norm the task touches: [norms/ci.md](https://github.com/portolan-sdi/portolan-ops/blob/main/norms/ci.md) for a workflow or CI change, [norms/prose.md](https://github.com/portolan-sdi/portolan-ops/blob/main/norms/prose.md) for prose you publish, and [norms/docs.md](https://github.com/portolan-sdi/portolan-ops/blob/main/norms/docs.md) for docs. The [policies](https://github.com/portolan-sdi/portolan-ops/blob/main/policies/) cover contribution, conduct, AI use, and security. Read the policy a task touches. Report a vulnerability as [SECURITY.md](https://github.com/portolan-sdi/portolan-ops/blob/main/policies/SECURITY.md) says.

The [portolan-spec](https://github.com/portolan-sdi/portolan-spec) repo is the absolute ground truth for the Portolan spec. All other tools are downstream of it.

Before documenting any command, flag, or API, verify that it exists.

Use conventional commits always.

All tickets and PRs MUST follow the [templates](https://github.com/portolan-sdi/portolan-ops/blob/main/templates/).

GitHub applies issue forms only in the web UI. With `gh issue create`, write each form field as a `### <field label>` heading, in the form's order. Include each field the selected form requires. When the form has a Priority field, give one of `P0` to `P3` from the [priority rubric](https://github.com/portolan-sdi/portolan-ops/blob/main/norms/repos.md#priority). Pass the form's type label with `--label`, and pass the body with `--body-file`.

## Org-wide facts

The canonical homepage is <https://www.portolan-sdi.org/>.

Community discussion happens in the [Portolan Google Group](https://groups.google.com/g/portolan) and the [Portolan channel](https://cloudnativegeo.slack.com/archives/C0A1JBH9529) in Cloud-Native Geo Slack. Planning happens in [org-level GitHub projects](https://github.com/orgs/portolan-sdi/projects/1).

Files between `ops-sync` markers are synced from [portolan-ops](https://github.com/portolan-sdi/portolan-ops). They are overwritten on every sync run. To change one, edit it in portolan-ops.

One canonical home per fact. If a value like a color, URL, or policy line exists in portolan-ops, link to it rather than copying it.
<!-- ops-sync:end -->

# Global map of Local Climate Zones: git-backed Portolan mirror

The tools and the tracked metadata of a Portolan catalog of the global
100 m map of Local Climate Zones v3 (Demuzere et al., 2022), published to
Source Cooperative at `s3://portolan-mirrors/local-climate-zones` and served
at <https://data.source.coop/portolan-mirrors/local-climate-zones/catalog.json>.
Tracking issue: [portolan-data#56](https://github.com/portolan-sdi/portolan-data/issues/56).
Contact: nissim@radiant.earth.

The authors publish three plain GeoTIFFs on Zenodo (record 8419340, 12 GB).
This mirror hosts its own copies: one lossless COG per raster, a Web
Mercator visual COG per raster for web maps, a zoom 6 RGBA overview, a
Parquet class table, and the authors' readme and figure byte for byte, 24 GB
as uploaded on 2026-12-25 (`tools/upload_data.py --force` without `--confirm`
is a dry run that prints the total).

### Edit the generator, not its output

`tools/build_catalog.py` writes every STAC object, `README.md`, `AGENTS.md`
and style under `catalog/`. Nothing there is hand-written. The record, the
rasters and the 17 classes are in `tools/lcz.json`; the colours and the
thumbnail frame in `tools/styles.py`. The item JSON and `items.parquet` are
git-ignored: built and published, never committed. `catalog/lcz/thumbnail.png`
is committed.

### State

`work/state/state.json` records the Zenodo record (version, file sizes and
MD5s), each COG (size, MD5, header, statistics, the cell count of every
value), the visuals, the overview, the class table, the thumbnail and the
documented point sample. It is published at `sync/state.json`.
`tools/build_catalog.py --from-published` rebuilds the tree from it, so CI
needs no data. Never hand-edit the state.

### Publishing

Metadata: `.github/workflows/publish.yml` publishes every push to main (while
it is the tip) with the org's OIDC role; it uploads the catalog only. Data
(COGs, visuals, overview, tables) and the state are uploaded from the VM:

```bash
.venv/bin/python tools/upload_data.py --via-proxy --confirm \
  && .venv/bin/python tools/publish.py --via-proxy --confirm \
  && .venv/bin/python tools/publish_state.py --via-proxy --confirm
```

`--via-proxy` writes through the data.source.coop gateway with the AWS
profile `source-coop-proxy` (`credential_process = source-coop creds`,
`endpoint_url = https://data.source.coop`), so credentials refresh during a
long upload. Do not export `source-coop creds` into the shell: exported keys
override the profile.

Order matters: data, then catalog, then state. `tools/publish.py` runs
`tools/preflight.py` first and never deletes. This repository does not use
`portolan push`. Both upload scripts record each file's MD5 as `md5` object
metadata, but the data.source.coop gateway drops it. `tools/upload_data.py`
then compares a same-size multipart object with the MD5 the published
`sync/state.json` records for its path; `tools/publish.py` (small catalog
files, single-part) uses the ETag. An object with neither is uploaded again.

### Rebuilding (a new Zenodo version)

`.github/workflows/sync.yml` asks Zenodo weekly and opens the issue
"Zenodo record changed upstream: manual rebuild needed". Rebuild on a
machine with GDAL and about 60 GB of disk:

1. In `tools/lcz.json`, set `record.id`, `record.doi`, `record.version` and
   `record.version_label` (the item id `lcz-<label>`, its folder and the
   collection title follow from it), the raster and extra `file` names as the
   new record lists them, and `nominal_year` if the readme changes it.
   `tools/convert.py` refuses a record whose version, DOI, concept DOI or
   licence differ from these, and `build_catalog.state_problems` a state from
   another record or version.
2. `python tools/convert.py` (download one file at a time, MD5 check, COG,
   stripe-by-stripe comparison; about an hour per raster on 16 cores).
   Zenodo is a shared host: never parallelize the downloads, and stop if it
   answers 403 or 429.
3. `python tools/make_visuals.py` (visuals, overview, thumbnail, point sample).
4. `python tools/build_catalog.py`, then `python tests/run_all.py`. Run
   `tests/test_doc_queries.py` after publishing: it reads the published files.
5. Measure the upload (`tools/upload_data.py` dry run prints the GB), then
   publish as above, commit the tracked files, and let CI verify.

### Validation

`python3 tests/run_all.py` after a build (rashid, stac-node-validator, links,
the generated tree, the conversion check, the change detection, the publish
contract). `tests/test_doc_queries.py` runs every documented query against
the published files and compares the point recipe's output with the docs.

### Upstream facts that are easy to get wrong

- The rasters are EPSG:4326 at 0.000898315 degrees (about 100 m), 389,620 x
  155,995 cells, from 170 W to 180 E and 60 S to 80 N. They are plain tiled
  BigTIFFs (LZW, 256 px tiles, no overviews), not COGs.
- Cell values 11 to 17 are LCZ A to G.
- The embedded colour table and the hex codes in the readme's table differ;
  the catalog uses the embedded table (`tools/lcz.json`, `color`), and
  `tools/convert.py` refuses a COG whose table differs from it.
- `probability` describes the raw map, not the filtered one.
