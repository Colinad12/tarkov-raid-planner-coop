"""Creates the finished plan as a standalone HTML file (for the second monitor).

Everything is inline: map as data URI, style, route, items. No JavaScript, no external files, no network.
Contains only game data and your selection, no account or log data.
"""
import base64
import html

PALETTE = ["#e6b422", "#4fb3ff", "#ff6b6b", "#7ddc7d", "#c58bff", "#ff9f43", "#3dd6d0", "#f78fb3"]
SECTION_TITLES = {
    "keys": "Keys", "bring": "Bring", "find": "Find in raid",
    "handin": "Obtain & hand in (no raid needed)", "notes": "Weapons & gear",
}

STYLE = """
:root{color-scheme:dark;--bg:#14161a;--panel:#1c1f25;--line:#2f343d;--text:#e6e8eb;--muted:#8b93a0;--accent:#c9a24a;--ok:#5aa469}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:15px/1.4 "Segoe UI",system-ui,sans-serif;padding:14px}
h1{font-size:20px;margin:0 0 2px;color:var(--accent)}h2{font-size:13px;letter-spacing:.08em;text-transform:uppercase;color:var(--muted);margin:0 0 8px}
h3{font-size:15px;margin:0 0 4px;color:var(--accent)}.muted{color:var(--muted)}.small{font-size:13px}
.layout{display:grid;grid-template-columns:minmax(0,1.5fr) minmax(300px,1fr);gap:14px;align-items:start}
@media(max-width:1000px){.layout{grid-template-columns:1fr}}
.card{background:var(--panel);border:1px solid var(--line);border-radius:6px;padding:10px 12px;margin-bottom:12px}
.mapbox{position:relative;width:100%;background:#0d0f12;border:1px solid var(--line);border-radius:6px;overflow:hidden}
.mapbox img{position:absolute;inset:0;width:100%;height:100%;object-fit:contain}
.grid{position:absolute;inset:0;background-image:linear-gradient(var(--line) 1px,transparent 1px),linear-gradient(90deg,var(--line) 1px,transparent 1px);background-size:10% 10%}
.pin{position:absolute;transform:translate(-50%,-50%);border-radius:50%;display:flex;align-items:center;justify-content:center;font-weight:700;font-size:12px;color:#111;border:2px solid #000;width:24px;height:24px}
.pin.alt{width:12px;height:12px;opacity:.7;font-size:0}.pin.extract{border-radius:4px;background:var(--ok);width:26px;height:26px;color:#fff}
.pin.spawn{background:#4fb3ff;color:#fff;border-radius:4px;width:26px;height:26px}.pin.switch{background:#fff;width:14px;height:14px;font-size:0;border-radius:2px}
svg.lines{position:absolute;inset:0;width:100%;height:100%}svg.lines polyline{fill:none;stroke:#fff;stroke-opacity:.55;stroke-width:2;stroke-dasharray:6 5;vector-effect:non-scaling-stroke}
ol.stops{margin:0;padding:0;list-style:none}ol.stops li{display:flex;gap:8px;padding:6px 0;border-bottom:1px solid var(--line)}
.num{flex:none;width:24px;height:24px;border-radius:50%;border:2px solid #000;color:#111;font-weight:700;font-size:12px;display:flex;align-items:center;justify-content:center}
label{cursor:pointer}ol.stops input,.pack input{accent-color:var(--accent);width:17px;height:17px;flex:none;margin-top:3px}
.stops .what{flex:1}.stops .q{color:var(--muted);font-size:13px;display:block}.optional{color:var(--muted)}
.need-title{font-size:12px;letter-spacing:.06em;text-transform:uppercase;color:var(--muted);margin:8px 0 2px}.need{padding:1px 0}
.count{color:var(--accent);font-weight:600}.fir{font-size:11px;color:var(--ok);border:1px solid var(--ok);border-radius:8px;padding:0 5px;margin-left:4px}
ul.pack{list-style:none;padding:0;margin:0}ul.pack li{padding:4px 0;border-bottom:1px solid var(--line)}ul.pack label{display:flex;gap:8px}
.for{display:block;color:var(--muted);font-size:12.5px}details ul{margin:3px 0 3px 16px;padding:0;color:var(--muted);font-size:13px}
.cond{margin:3px 0 0 16px;padding:0;color:var(--muted);font-size:13.5px}footer{margin-top:14px;color:var(--muted);font-size:12px}
@media print{body{background:#fff;color:#000}.card{break-inside:avoid}}
"""


def _e(value):
    return html.escape(str(value), quote=True)


def _label(text, alternatives):
    """Name of an item. With many alternatives the list unfolds (without JavaScript)."""
    label = _e(text)
    if alternatives:
        label = f"<details style='display:inline'><summary style='display:inline;cursor:pointer'>{label}</summary><ul>" \
                + "".join(f"<li>{_e(a)}</li>" for a in alternatives) + "</ul></details>"
    return label


def _need(need):
    label = _label(need["label"], need["alts"])
    count = f"<span class=count>{need['count']}× </span>" if need["count"] > 1 else ""
    fir = "<span class=fir>FiR</span>" if need["fir"] else ""
    optional = " <span class=muted>(optional)</span>" if need["optional"] else ""
    return f"<div class=need>{count}{label}{fir}{optional}</div>"


def _pin(point, cls, text, color=None, title=""):
    style = f"left:{point['u'] * 100:.2f}%;top:{point['v'] * 100:.2f}%" + (f";background:{color}" if color else "")
    return f"<span class='pin {cls}' style='{style}' title='{_e(title)}'>{_e(text)}</span>"


def render(data):
    """data: {"title", "generated", "image_bytes", "aspect", "route": route_view-Ergebnis, "spawn", "extract", "plan"}."""
    route, plan = data["route"], data["plan"]
    stops = route["stops"]
    pins, lines = [], []
    if data.get("spawn"):
        pins.append(_pin(data["spawn"], "spawn", "S", title=f"Spawn: {data['spawn']['label']}"))
    for stop in stops:
        color = PALETTE[stop["color"]]
        for index, point in enumerate(stop["points"]):
            pins.append(_pin(point, "" if index == 0 else "alt", stop["n"], color, stop["text"]))
    extract = data.get("extract")
    if extract:
        pins.append(_pin(extract, "extract", "E", title=f"Extract: {extract['label']}"))
        pins.extend(_pin(p, "switch", "", title=f"Switch: {p['name']}") for p in extract["switch_points"])
    path = ([data["spawn"]] if data.get("spawn") else []) + [s["visit"] for s in stops] + ([extract] if extract else [])
    if len(path) > 1:
        lines.append("<svg class=lines viewBox='0 0 1 1' preserveAspectRatio='none'><polyline points='"
                     + " ".join(f"{p['u']:.4f},{p['v']:.4f}" for p in path) + "'/></svg>")
    if data.get("image_bytes"):
        background = "<img alt='' src='data:image/svg+xml;base64," + base64.b64encode(data["image_bytes"]).decode() + "'>"
    else:
        background = "<div class=grid></div>"  # maps without an image: coordinate grid

    stop_items = []
    for stop in stops:
        optional = " <span class=optional>(optional)</span>" if stop["optional"] else ""
        stop_items.append(
            f"<li><span class=num style='background:{PALETTE[stop['color']]}'>{stop['n']}</span>"
            f"<label class=what><input type=checkbox> {_e(stop['text'])}{optional}"
            f"<span class=q>{_e(stop['quest_name'])}</span></label></li>")
    unplaced_items = []
    for goal in route.get("unplaced", []):
        optional = " <span class=optional>(optional)</span>" if goal["optional"] else ""
        unplaced_items.append(
            f"<li><span class=num style='background:{PALETTE[goal['color']]};opacity:.55' title='No location'>–</span>"
            f"<label class=what><input type=checkbox> {_e(goal['text'])}{optional}<span class=q>{_e(goal['quest_name'])}</span></label></li>")
    unplaced_block = (f"<div class=need-title>No fixed location (no marker)</div><ol class=stops>{''.join(unplaced_items)}</ol>"
                      if unplaced_items else "")
    extract_card = ""
    if extract:
        conditions = extract["conditions"] or ["No special condition in the data (flare requirements are not recorded there)"]
        required = f"<div class=small>Required by: {_e(', '.join(extract['required_by']))}</div>" if extract["required_by"] else ""
        extract_card = (f"<div class=card><h2>Extract</h2><h3>{_e(extract['label'])}</h3>{required}"
                        "<ul class=cond>" + "".join(f"<li>{_e(c)}</li>" for c in conditions) + "</ul></div>")
    quest_cards = []
    for quest in plan["quests"]:
        body = ""
        for section, title in SECTION_TITLES.items():
            needs = quest["needs"][section]
            if needs:
                body += f"<div class=need-title>{_e(title)}</div>" + "".join(
                    f"<div class=need>{_e(n['text'])}</div>" if section == "notes" and n["text"] else _need(n) for n in needs)
        quest_cards.append(f"<div class=card><h3>{_e(quest['name'])}</h3>{body or '<span class=muted small>No items needed.</span>'}</div>")
    pack = []
    for row in plan["packing"]:
        label = _label(row["label"], row["alts"]) + ("<span class=fir>FiR</span>" if row["fir"] else "")
        pack.append(f"<li><label><input type=checkbox><span><span class=count>{row['count']}× </span>{label}"
                    f"<span class=for>{_e(SECTION_TITLES[row['section']].split(' (')[0])} · {_e(', '.join(row['quests']))}</span></span></label></li>")
    access = "".join(_need(n) for n in plan["access"])
    spawn_line = f"Spawn: {_e(data['spawn']['label'])} · " if data.get("spawn") else ""
    return (f"<!doctype html><html lang=en><head><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
            f"<title>Raid plan {_e(data['title'])}</title><style>{STYLE}</style></head><body>"
            f"<h1>Raid plan · {_e(data['title'])}</h1><div class='muted small'>{spawn_line}{len(stops)} stops · ~{route['length_m']} m · created {_e(data['generated'])}</div>"
            f"<div class=layout style='margin-top:10px'><div><div class=mapbox style='aspect-ratio:{data['aspect']:.4f}'>{background}{''.join(lines)}{''.join(pins)}</div></div>"
            f"<div>{extract_card}<div class=card><h2>Route</h2><ol class=stops>{''.join(stop_items) or '<li class=muted>No goals with a position on this map.</li>'}</ol>{unplaced_block}</div>"
            f"<div class=card><h2>Packing list</h2>{('<div class=need-title>Map access</div>' + access) if access else ''}"
            f"<ul class=pack>{''.join(pack) or '<li class=muted>Nothing to bring.</li>'}</ul></div></div></div>"
            f"<h2 style='margin-top:6px'>Quests</h2><div style='columns:320px;column-gap:12px'>{''.join(quest_cards)}</div>"
            "<footer>Map images: tarkov.dev SVG Maps (CC BY-NC-SA 4.0), game data: tarkov.dev.</footer></body></html>")
