"""Detect a new version of the Zenodo record, or a changed file, against the
build state.

The change signal costs two requests to Zenodo's API, a second apart: the
mirrored record (its version, file sizes and MD5s) and the concept's newest
version (``/versions/latest``). They are compared with the state the
published catalog was built from (``sync/state.json`` in the bucket, or
``work/state/state.json`` with ``--local``):

* ``newer``: the concept's newest version is another record;
* ``changed``: a mirrored file's size or MD5, or the record's version, differs
  from the state (Zenodo does not allow that for a published record, so this
  should never fire);
* ``missing``: a mirrored file is no longer on the record.

It never downloads a file. A change needs a rebuild on a machine with room
for 12 GB of GeoTIFFs (tools/convert.py), so this script only reports: it
writes ``work/sync/report.json`` and ``work/sync/report.md`` (the issue
body), and, in GitHub Actions, the ``changed`` output.

    python tools/check_upstream.py            # against the published state
    python tools/check_upstream.py --local    # against work/state/state.json
    python tools/check_upstream.py --publish  # also write sync/check.json to the bucket
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import zenodo  # noqa: E402

PUBLIC = "https://data.source.coop/portolan-mirrors/local-climate-zones"
LOCAL_STATE = ROOT / "work" / "state" / "state.json"
OUT = ROOT / "work" / "sync"


def load_state(local: bool) -> dict:
    if local:
        return json.loads(LOCAL_STATE.read_text())
    with urllib.request.urlopen(f"{PUBLIC}/sync/state.json", timeout=120) as resp:
        return json.loads(resp.read())


def mirrored_files(state: dict) -> list[str]:
    names = [r["file"] for r in state["rasters"].values()]
    names += [e["file"] for e in state.get("extras", {}).values()]
    return sorted(names)


def compare(state: dict, current: dict, latest: str) -> dict:
    report = {"newer": [], "changed": [], "missing": []}
    was = state["record"]
    if latest != was["id"]:
        report["newer"].append({"mirrored": was["id"], "latest": latest,
                                "url": f"https://zenodo.org/records/{latest}"})
    if current.get("version") != was.get("version"):
        report["changed"].append({"file": "(record)", "diffs": {
            "version": [was.get("version"), current.get("version")]}})
    for name in mirrored_files(state):
        old = was["files"].get(name, {})
        new = current["files"].get(name)
        if new is None:
            report["missing"].append({"file": name})
            continue
        diffs = {k: [old.get(k), new.get(k)] for k in ("size", "md5") if old.get(k) != new.get(k)}
        if diffs:
            report["changed"].append({"file": name, "diffs": diffs})
    return report


def markdown(report: dict, record_id: str) -> str:
    lines = [f"The weekly check of Zenodo record {record_id} found a change. GitHub Actions "
             "cannot rebuild the mirror: the GeoTIFFs are 12 GB and their conversion needs "
             "more disk than a runner has. Rebuild on the maintainer's machine as the "
             "repository AGENTS.md says (Rebuilding).", ""]
    if report["newer"]:
        lines += ["### Newer version", ""]
        lines += [f"- mirrored record {r['mirrored']}, newest {r['latest']} ({r['url']})"
                  for r in report["newer"]]
        lines.append("")
    if report["changed"]:
        lines += ["### Changed", ""]
        for r in report["changed"]:
            d = "; ".join(f"{k} {v[0]} -> {v[1]}" for k, v in r["diffs"].items())
            lines.append(f"- `{r['file']}`: {d}")
        lines.append("")
    if report["missing"]:
        lines += ["### No longer on the record", ""]
        lines += [f"- `{r['file']}`" for r in report["missing"]]
        lines.append("")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--local", action="store_true", help="compare with work/state/state.json")
    ap.add_argument("--publish", action="store_true",
                    help="upload the result to sync/check.json (needs AWS credentials)")
    ap.add_argument("--via-proxy", action="store_true",
                    help="with --publish, write through data.source.coop")
    args = ap.parse_args()
    state = load_state(args.local)
    record_id = state["record"]["id"]
    current = zenodo.record(record_id)
    latest = zenodo.latest_id(record_id)
    report = compare(state, current, latest)
    changed = any(report[k] for k in ("newer", "changed", "missing"))
    report.update({"checked": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                   "record": record_id, "version": state["record"]["version"],
                   "files_checked": len(mirrored_files(state))})
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "report.json").write_text(json.dumps(report, indent=1) + "\n")
    (OUT / "report.md").write_text(markdown(report, record_id) if changed else "No change.\n")
    print(f"newer {len(report['newer'])}, changed {len(report['changed'])}, "
          f"missing {len(report['missing'])} of {report['files_checked']} files")
    if args.publish:
        import publish
        config = publish.load_config()
        if args.via_proxy:
            config = publish.via_proxy(config)
        bucket, prefix = publish.split_s3_uri(config["write_prefix"])
        client = publish.s3_client(publish.aws_session(config), config)
        client.upload_file(str(OUT / "report.json"), bucket, f"{prefix}/sync/check.json",
                           ExtraArgs={"ContentType": "application/json"})
        print(f"wrote s3://{bucket}/{prefix}/sync/check.json")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a") as fh:
            fh.write(f"changed={'true' if changed else 'false'}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
