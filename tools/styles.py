"""Colours of the three rasters: one place for the overviews, renders, styles
and legends.

* The two class maps use the colour table the authors embedded in their
  GeoTIFFs (``color`` in ``tools/lcz.json``; tools/convert.py checks that the
  COG still carries it). The authors' readme lists other hex codes; see the
  collection README, Known limitations.
* The probability map (0 to 100 %) uses a viridis ramp, written out as one
  colour per integer percent, because portolan-browser reads an explicit
  colormap and the visual COG needs a colour table.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

DEF = json.loads((Path(__file__).resolve().parent / "lcz.json").read_text())

# Matplotlib's viridis at 0, 0.25, 0.5, 0.75 and 1.
VIRIDIS = [(0.0, "#440154"), (0.25, "#3b528b"), (0.5, "#21918c"), (0.75, "#5ec962"),
           (1.0, "#fde725")]

# The thumbnail frame: (centre lon, centre lat, width in degrees, place).
FRAME = (5.6, 51.6, 5.0, "the Netherlands, Belgium and the Ruhr")

# The documented point recipe samples here.
POINT = (-73.9855, 40.7580, "Midtown Manhattan, New York")


def rgb(hexc: str) -> tuple[int, int, int]:
    return int(hexc[1:3], 16), int(hexc[3:5], 16), int(hexc[5:7], 16)


def class_colours() -> dict[int, str]:
    return {c["value"]: c["color"] for c in DEF["classes"]}


def ramp(t: float) -> str:
    """The viridis colour at t in [0, 1], linear between the stops."""
    t = min(1.0, max(0.0, t))
    for (t0, c0), (t1, c1) in zip(VIRIDIS, VIRIDIS[1:]):
        if t <= t1:
            f = (t - t0) / (t1 - t0)
            a, b = rgb(c0), rgb(c1)
            return "#" + "".join(f"{round(x + (y - x) * f):02x}" for x, y in zip(a, b))
    return VIRIDIS[-1][1]


def probability_colours() -> dict[int, str]:
    return {v: ramp(v / 100) for v in range(0, 101)}


def colours(kind: str) -> dict[int, str]:
    return class_colours() if kind == "class" else probability_colours()


def colormap(kind: str) -> dict[str, list[int]]:
    """A render extension colormap: value -> [r, g, b, a]."""
    return {str(v): [*rgb(c), 255] for v, c in sorted(colours(kind).items())}


def _digest(blob) -> str:
    return hashlib.sha256(json.dumps(blob, sort_keys=True).encode()).hexdigest()[:16]


def definition_digest() -> str:
    """Changes when a colour changes, so stale visuals and overviews are caught."""
    return _digest([class_colours(), VIRIDIS, 1])


def thumbnail_digest() -> str:
    """Changes when a colour or the thumbnail frame changes."""
    return _digest([class_colours(), FRAME, 1])


def classes_digest() -> str:
    """Changes when any class definition in tools/lcz.json changes."""
    return _digest(DEF["classes"])
