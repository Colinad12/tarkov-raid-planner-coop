"""Downloads map images (SVG) and map metadata for the display. After that everything runs offline.

BREAKS ON PATCHES FIRST: source and format of maps.json at tarkov.dev (see geo.py).
Images: the-hideout/tarkov-dev-svg-maps, CC BY-NC-SA 4.0 (attribution in data/maps/ATTRIBUTION.txt).
Metadata (bounds, transform, rotation): the-hideout/tarkov-dev, MIT license.
Only the ground level of each map is shown, the other floors are hidden.
"""
import json
import os
import xml.etree.ElementTree as ET

from . import net

MAPS_JSON_URL = "https://raw.githubusercontent.com/the-hideout/tarkov-dev/main/src/data/maps.json"
SVG_NS = "http://www.w3.org/2000/svg"

# The Lab: tarkov.dev shows it as map tiles and lists no SVG for it, but the SVG project has Labs.svg (3 floors, first floor shown).
# The position of that drawing in game coordinates (svgBounds) was measured by laying its first floor over tarkov.dev's calibrated
# tile map (outlines overlap 70 %, checked on screenshots with the real spawns and extracts). The calibration only fits this exact
# drawing, so the file is pinned to a commit. When tarkov.dev lists an svgPath of its own for a map, that one is used instead.
SUPPLEMENTAL_SVGS = {
    "the-lab": {
        "svgPath": "https://raw.githubusercontent.com/the-hideout/tarkov-dev-svg-maps/61cf07588af345b2606ff7ee0895bfcb2308be72/Labs.svg",
        "svgLayer": "First_Level",
        "svgBounds": [[-279.91, -438.17], [-94.43, -210.28]],
    },
}

ATTRIBUTION = """Map images and map metadata
================================

The SVG maps in this folder come from the project "Escape from Tarkov SVG Maps"
(https://github.com/the-hideout/tarkov-dev-svg-maps) of the tarkov.dev community, authors include Shebuka.
License: Creative Commons Attribution-NonCommercial-ShareAlike 4.0 (CC BY-NC-SA 4.0),
https://creativecommons.org/licenses/by-nc-sa/4.0/

This means: use and sharing only non-commercially, with this attribution, and adaptations under
the same license. The files were modified: floors other than the ground level are hidden with CSS.
The Lab (Labs.svg, first floor) was placed on the game coordinates by this project: its position in maps.json
(svgBounds) is our own measurement, shared under the same license.

Bounds, transform and rotation in maps.json come from https://github.com/the-hideout/tarkov-dev (MIT license).
Game data: https://tarkov.dev. Escape from Tarkov is a trademark of Battlestate Games.
"""


def _get(url):
    return net.get(url)[0]  # with retries, raises net.DownloadError


def process_svg(text, base_layer):
    """Hides all top-level layers except the base layer. Returns (svg_text, view_box)."""
    ET.register_namespace("", SVG_NS)
    ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")
    root = ET.fromstring(text)
    for child in list(root):
        if child.tag != f"{{{SVG_NS}}}g" or not child.get("id"):
            continue
        if child.get("id") == base_layer or child.get("data-keep-with-group") == base_layer:
            continue
        child.set("class", (child.get("class", "") + " hidden-layer").strip())
    style = ET.Element(f"{{{SVG_NS}}}style")
    style.text = ".hidden-layer{display:none}"
    root.insert(0, style)
    view_box = [float(v) for v in root.get("viewBox", "").replace(",", " ").split()]
    return ET.tostring(root, encoding="unicode"), view_box if len(view_box) == 4 else None


def update(dest_dir, progress=print):
    """Downloads maps.json and all SVGs into dest_dir. Returns the metadata."""
    os.makedirs(dest_dir, exist_ok=True)
    entries = json.loads(_get(MAPS_JSON_URL))
    result = {}
    for entry in entries:
        for variant in entry["maps"]:
            if variant.get("projection") != "interactive":
                continue
            if not variant.get("svgPath") and entry["normalizedName"] in SUPPLEMENTAL_SVGS:
                variant = {**variant, **SUPPLEMENTAL_SVGS[entry["normalizedName"]]}
            info = {key: variant.get(key) for key in ("bounds", "svgBounds", "transform", "coordinateRotation", "svgLayer")}
            info.update(svg=None, viewBox=None)
            if variant.get("svgPath"):
                progress(f"  loading map {entry['normalizedName']} ...")
                svg, view_box = process_svg(_get(variant["svgPath"]).decode("utf-8"), variant.get("svgLayer"))
                name = entry["normalizedName"] + ".svg"
                with open(os.path.join(dest_dir, name), "w", encoding="utf-8") as handle:
                    handle.write(svg)
                info.update(svg=name, viewBox=view_box)
            result[entry["normalizedName"]] = info
    with open(os.path.join(dest_dir, "maps.json"), "w", encoding="utf-8") as handle:
        json.dump(result, handle, indent=1)
    with open(os.path.join(dest_dir, "ATTRIBUTION.txt"), "w", encoding="utf-8") as handle:
        handle.write(ATTRIBUTION)
    return result


def load(dest_dir):
    """Map metadata, or {} if not downloaded yet."""
    try:
        with open(os.path.join(dest_dir, "maps.json"), encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return {}
