"""Fetches the game data from json.tarkov.dev and writes the slim offline cache data/cache.json.

BREAKS ON PATCHES FIRST: endpoints and field names. The GraphQL server api.tarkov.dev is retired
(HTTP 410), the flat JSON files are the replacement. Fields and sizes are described in docs/api.md.

The cache only holds what the planner needs, with the texts already translated. After that
everything runs offline. Nothing personal goes to the API, only GET requests for public files.
"""
import gzip
import json
import os
import time

from . import net

BASE = "https://json.tarkov.dev"
DATASETS = ("tasks", "maps", "items", "traders", "hideout")

# Lists with more entries (e.g. "any item", sellItem with 3500 items) are not stored.
MAX_ALTERNATIVES = 60

# Removed from the objectives because they are heavy and not needed for planning (zones/possibleLocations get trimmed).
_OBJECTIVE_DROP = {"zones", "possibleLocations"}


def fetch(path):
    """Downloads a JSON file (gzip, with retries) and returns (data, Last-Modified). Raises net.DownloadError."""
    body, headers = net.get(BASE + path, {"Accept-Encoding": "gzip"}, timeout=180)
    if headers.get("Content-Encoding") == "gzip":
        body = gzip.decompress(body)
    try:
        payload = json.loads(body)
    except ValueError:
        raise net.DownloadError(f"{BASE + path} did not return JSON. A proxy or captive portal may be in the way.")
    return payload.get("data", payload), headers.get("Last-Modified")


def fetch_all(mode, lang, progress=print):
    """Downloads all datasets with their translations (chosen language, English as fallback)."""
    raw, stamps = {}, {}
    # Main file, chosen language and English as fallback. If English is chosen it is only included once.
    suffixes = ["", f"_{lang}"] + (["_en"] if lang != "en" else [])
    for name in DATASETS:
        for suffix in suffixes:
            key = name + suffix
            progress(f"  loading /{mode}/{key} ...")
            raw[key], stamps[key] = fetch(f"/{mode}/{key}")
    return raw, stamps


def build_cache(raw, mode, lang):
    """Pure function: raw data -> slim cache. Testable without network."""
    strings = {}
    for name in DATASETS:
        strings[name] = {**raw.get(f"{name}_en", {}), **raw.get(f"{name}_{lang}", {})}

    def text(dataset, key):
        return strings[dataset].get(key) or key

    task_data = raw["tasks"]
    quest_items = _as_dict(task_data.get("questItems"))
    item_table = {**_as_dict(raw["items"].get("items")), **quest_items}

    maps = {}
    for map_id, entry in _as_dict(raw["maps"].get("maps")).items():
        maps[map_id] = {
            "id": map_id,
            "normalizedName": entry.get("normalizedName"),
            "name": text("maps", entry["name"]),
            "players": entry.get("players"),
            "raidDuration": entry.get("raidDuration"),
            "rotation": entry.get("coordinateToCardinalRotation"),
            "accessKeys": entry.get("accessKeys") or [],
            "minLevel": entry.get("minPlayerLevel"), "maxLevel": entry.get("maxPlayerLevel"),
            "extracts": [_extract(e, lambda key: text("maps", key)) for e in entry.get("extracts", [])],
            "switches": [{"id": s.get("id"), "name": text("maps", s.get("name") or ""), "position": s.get("position"),
                          "switchType": s.get("switchType")} for s in entry.get("switches", [])],
            "spawns": [{"position": s["position"], "zone": s.get("zoneName")} for s in entry.get("spawns", [])
                       if "player" in s.get("categories", []) and set(s.get("sides", [])) & {"pmc", "all"}],
        }

    tasks, used = {}, set()
    for task_id, task in _as_dict(task_data["tasks"]).items():
        slim = _slim_task(task, lambda key: text("tasks", key))
        tasks[task_id] = slim
        _collect_ids(slim["objectives"], item_table, used)
        _collect_ids(slim.get("neededKeys", []), item_table, used)
    for entry in maps.values():  # access keys of the map and payment items of the extracts
        _collect_ids([entry["accessKeys"], [e["transferItem"] for e in entry["extracts"]]], item_table, used)

    hideout = _hideout(raw.get("hideout"), lambda key: text("hideout", key), item_table, used)

    # Normal items are translated in items_<language>, quest items in tasks_<language>.
    item_strings = {**strings["tasks"], **strings["items"]}
    items = {}
    for item_id in used:
        source = item_table[item_id]
        items[item_id] = {"name": item_strings.get(source.get("name", "")) or source.get("normalizedName") or item_id,
                          "short": item_strings.get(source.get("shortName", "")) or "",
                          "quest": item_id in quest_items}

    traders = {tid: {"name": text("traders", t["name"])} for tid, t in _as_dict(raw["traders"]).items()
               if isinstance(t, dict) and "name" in t}

    return {"meta": {"mode": mode, "lang": lang, "source": BASE, "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%S")},
            "maps": maps, "tasks": tasks, "items": items, "traders": traders, "hideout": hideout}


def _hideout(raw, text, item_table, used):
    """Stations with their levels: items (found in raid or not), required station levels, trader levels, skills, build time.
    A cache from an older version or a missing file gives an empty dict, the planner then asks for a data update."""
    stations = {}
    for station_id, station in _as_dict(raw).items():
        levels = []
        for level in station.get("levels") or []:
            items = []
            for need in level.get("itemRequirements") or []:
                if need.get("item"):
                    items.append({"item": need["item"], "count": need.get("count") or 1,
                                  "fir": bool((need.get("attributes") or {}).get("foundInRaid"))})
                    if need["item"] in item_table:
                        used.add(need["item"])
            levels.append({
                "level": level["level"], "time": level.get("constructionTime") or 0, "items": items,
                "stations": [{"station": r["station"], "level": r["level"]} for r in level.get("stationLevelRequirements") or []],
                "traders": [{"trader": r["trader"], "level": r["value"]} for r in level.get("traderRequirements") or []
                            if r.get("requirementType") == "level" and r.get("trader")],
                "skills": [{"skill": r["skill"], "level": r["level"]} for r in level.get("skillRequirements") or []],
            })
        if levels:
            stations[station_id] = {"id": station_id, "name": text(station.get("name") or station_id),
                                    "levels": sorted(levels, key=lambda lv: lv["level"])}
    return stations


def _as_dict(value):
    """Some files deliver dicts by id, others lists. Brings both into a dict by id."""
    if isinstance(value, dict):
        return value
    return {entry["id"]: entry for entry in value or []}


def _extract(entry, text):
    """"key" is the internal name (quests refer to it by exitName), "name" the translated display name."""
    return {"id": entry["id"], "key": entry.get("name"), "name": text(entry.get("name") or ""),
            "faction": entry.get("faction"),
            "position": entry.get("position"), "switches": entry.get("switches") or [],
            "transferItem": entry.get("transferItem")}


def _slim_task(task, text):
    objectives = []
    for objective in task.get("objectives", []):
        slim = {k: v for k, v in objective.items() if k not in _OBJECTIVE_DROP and v not in (None, [], {})}
        slim["description"] = text(objective["description"])
        if len(slim.get("items", [])) > MAX_ALTERNATIVES:
            slim["items"], slim["itemsAny"] = None, True
        zones = [{"map": z["map"], "position": z["position"]} for z in objective.get("zones") or [] if z.get("position")]
        if zones:
            slim["zones"] = zones
        spots = [{"map": p["map"], "positions": p["positions"]} for p in objective.get("possibleLocations") or []]
        if spots:
            slim["spots"] = spots
        objectives.append(slim)
    fail_on = [{"task": c["task"], "status": c["status"]} for c in task.get("failConditions", [])
               if c.get("type") == "taskStatus" and c.get("task")]
    result = {k: task.get(k) for k in ("id", "trader", "factionName", "minPlayerLevel", "kappaRequired",
                                       "lightkeeperRequired", "wikiLink", "map", "taskRequirements",
                                       "traderRequirements", "neededKeys")}
    # Only the kinds ("globalVariable", "dialogue") of the extra requirements are kept: the planner cannot evaluate them,
    # it only needs to know that a quest has them.
    other = [r.get("type") for r in task.get("otherRequirements") or []]
    result.update(name=text(task["name"]), objectives=objectives, failOn=fail_on, otherRequirements=other)
    return {k: v for k, v in result.items() if v not in (None, [])}


def _collect_ids(value, item_table, used):
    """Collects all item ids that occur anywhere in a nested structure as a string or id field."""
    if isinstance(value, str):
        if value in item_table:
            used.add(value)
    elif isinstance(value, dict):
        for child in value.values():
            _collect_ids(child, item_table, used)
    elif isinstance(value, list):
        for child in value:
            _collect_ids(child, item_table, used)


def update(cache_path, mode, lang, progress=print, maps_dir=None):
    """Downloads game data and (if maps_dir is set) map images. An error with the images leaves the data valid."""
    raw, stamps = fetch_all(mode, lang, progress)
    cache = build_cache(raw, mode, lang)
    if maps_dir:
        try:
            from . import mapassets
            mapassets.update(maps_dir, progress)
        except Exception as error:  # images are display only, planning also works without them
            progress(f"  Map images could not be loaded: {error}")
    cache["meta"]["upstream"] = {k: v for k, v in stamps.items() if v}
    os.makedirs(os.path.dirname(cache_path), exist_ok=True)
    tmp = cache_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(cache, handle, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, cache_path)
    return cache


def load(cache_path):
    with open(cache_path, encoding="utf-8") as handle:
        return json.load(handle)
