"""profile.json: manual quest overrides. They win over the log parser and are never overwritten by it.

Format: {"overrides": {"<questId>": {"state": "done"|"active"|"ready"|"failed", "via": "<questId>"|null,
                                     "ts": <Unix seconds>, "at": "<time>"}}}
"ts" is the time of the mark: a log event that happens afterwards (e.g. the hand-in after "objectives done")
replaces the mark. Marks without "ts" always count.
"via" remembers which quest caused this mark through "mark all prerequisites as done". That way such bulk
marks can be hidden in the UI or undone together.
"""
import json
import os
import time

STATES = ("done", "active", "ready", "failed")  # ready = "objectives done", cannot be derived from the log


def load(path):
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        if isinstance(data.get("overrides"), dict):
            if not isinstance(data.get("anywhere"), dict):
                data["anywhere"] = {}
            if not isinstance(data.get("hideout"), dict):
                data["hideout"] = {}
            return data
    except (OSError, ValueError):
        pass
    return {"overrides": {}, "anywhere": {}, "hideout": {}}


def set_hideout_level(profile, station_id, level):
    """Current level of a hideout station (the logs do not know it, so the user enters it). 0 = not built, not stored."""
    if level > 0:
        profile.setdefault("hideout", {})[station_id] = level
    else:
        profile.setdefault("hideout", {}).pop(station_id, None)


def set_anywhere(profile, quest_id, flag):
    """Marks a quest as "any location": it then shows up on every map and all of its objectives count."""
    if flag:
        profile.setdefault("anywhere", {})[quest_id] = True
    else:
        profile.setdefault("anywhere", {}).pop(quest_id, None)


def save(path, profile):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(profile, handle, indent=2)
    os.replace(tmp, path)


def set_override(profile, quest_id, state, via=None):
    if state not in STATES:
        raise ValueError(f"Unbekannter Status: {state}")
    profile["overrides"][quest_id] = {"state": state, "via": via, "ts": int(time.time()),
                                      "at": time.strftime("%Y-%m-%dT%H:%M:%S")}


def clear_override(profile, quest_id):
    profile["overrides"].pop(quest_id, None)


def mark_predecessors_done(profile, catalog, quest_id):
    """Marks all prerequisites as done, except those that already have an override of their own."""
    marked = []
    for pred in sorted(catalog.predecessors(quest_id)):
        if pred not in profile["overrides"]:
            set_override(profile, pred, "done", via=quest_id)
            marked.append(pred)
    return marked


def clear_bulk(profile, via):
    """Undoes all marks that this quest caused through "prerequisites done"."""
    for quest_id in [q for q, o in profile["overrides"].items() if o.get("via") == via]:
        del profile["overrides"][quest_id]
