"""Needed items per quest and map, split into bring / find in raid.

Items in the objectives are alternatives ("one of ..."). A row therefore stands for a set of alternatives
with a count, not for a single item. Objective descriptions (weapon, ammo, place) are carried along as a note.
"""

# How the objective types are sorted into "bring" and "find in raid".
_BRING_TYPES = {"plantItem", "plantQuestItem"}
_FIND_TYPES = {"findItem", "findQuestItem"}


SECTIONS = ("keys", "bring", "find", "handin", "notes")


def needs_for_task(catalog, task, group, anywhere=False):
    """Returns {"keys", "bring", "find", "handin", "notes"} for one quest on one map.

    keys    keys for the map
    bring   take into the raid (markers, items to place)
    find    find in raid
    handin  obtain and hand in at the trader, no raid needed (giveItem/findItem without FiR)
    notes   weapon/gear requirements from the objectives
    "Find X" and "Hand in X" with the same item set are one single need and are counted once.
    """
    needs = {section: [] for section in SECTIONS}
    for needed in task.get("neededKeys", []):
        if catalog.group_of.get(needed.get("map")) == group:
            needs["keys"].append(_need("key", needed["keys"], 1, task, reusable=True))
    # anywhere: the quest was marked as "any location", so all objectives count regardless of the map.
    objectives = [o for o in task["objectives"] if anywhere or _on_group(catalog, o, group)]
    found_sets = {frozenset(o["items"]): None for o in task["objectives"] if o["type"] == "findItem" and o.get("items")}
    for objective in objectives:
        kind = objective["type"]
        count = objective.get("count") or 1
        for alternatives in objective.get("requiredKeys", []):
            needs["keys"].append(_need("key", alternatives, 1, task, objective, reusable=True))
        if kind in _BRING_TYPES:
            alts = objective.get("items") or ([objective["questItem"]] if objective.get("questItem") else [])
            needs["bring"].append(_need("bring", alts, count, task, objective))
        elif kind == "mark" and objective.get("markerItem"):
            needs["bring"].append(_need("bring", [objective["markerItem"]], 1, task, objective, reusable=True))  # a marker is not used up
        elif kind == "giveItem":
            if objective.get("items") and frozenset(objective["items"]) in found_sets:
                continue  # already covered by the matching "Find" objective
            section = "find" if objective.get("foundInRaid") else "handin"
            needs[section].append(_need(section, objective.get("items"), count, task, objective,
                                        fir=bool(objective.get("foundInRaid"))))
        elif kind == "useItem" and objective.get("useAny"):
            needs["bring"].append(_need("bring", objective["useAny"], count, task, objective))  # z. B. Signalpatrone
        elif kind in _FIND_TYPES:
            alts = objective.get("items") or ([objective["questItem"]] if objective.get("questItem") else [])
            fir = bool(objective.get("foundInRaid")) or any(
                o["type"] == "giveItem" and o.get("foundInRaid") and o.get("items")
                and frozenset(o["items"]) == frozenset(alts) for o in task["objectives"])
            # Quest items only exist in a raid. Normal items without a FiR requirement can also be bought.
            section = "find" if fir or kind == "findQuestItem" else "handin"
            needs[section].append(_need(section, alts, count, task, objective, fir=fir))
        elif kind == "shoot" and any(objective.get(k) for k in ("usingWeapon", "usingWeaponMods", "wearing", "notWearing")):
            needs["notes"].append(_need("weapon", objective.get("usingWeapon"), 1, task, objective))
        elif kind == "buildWeapon" and objective.get("item"):
            needs["notes"].append(_need("build", [objective["item"]], 1, task, objective))
    return needs


def map_access(catalog, group):
    """Keycards needed to get into the map itself (Lab, Labyrinth, Icebreaker)."""
    result = {section: [] for section in SECTIONS}
    for map_id, entry in catalog.maps.items():
        if catalog.group_of[map_id] == group and entry.get("accessKeys"):
            result["keys"].append({"kind": "key", "alts": sorted(entry["accessKeys"]), "count": 1, "fir": False,
                                   "quest": None, "text": "Access to the map", "optional": False, "reusable": True})
    return result


def _on_group(catalog, objective, group):
    """An objective counts for the map if it names it or is tied to no map."""
    groups = catalog.objective_groups(objective)
    return not groups or group in groups


def _need(kind, alternatives, count, task, objective=None, fir=False, reusable=False):
    """reusable: the item is not used up (a key, a marker), so one is enough for every objective and quest."""
    return {"kind": kind, "alts": sorted(alternatives) if alternatives else None, "count": count, "fir": fir,
            "quest": task["id"], "text": objective["description"] if objective else None,
            "optional": bool(objective and objective.get("optional")), "reusable": reusable}


def packing_list(catalog, plan):
    """Combines the items of several quests. plan: {questId: needs}. Same set of alternatives = one row.

    Keys and markers (reusable, not used up): count = maximum, one serves every objective and quest.
    Everything else is used up (items you plant, flares, items to find): count = sum over all objectives and quests,
    e.g. three objectives "plant a WI-FI Camera" need three cameras.
    """
    rows = {}
    for quest_id, needs in plan.items():
        for section in ("keys", "bring", "find"):  # "handin" and "notes" do not belong on the packing list
            for need in needs[section]:
                if not need["alts"]:
                    continue
                key = (section, tuple(need["alts"]), need["fir"])
                row = rows.setdefault(key, {"section": section, "alts": need["alts"], "fir": need["fir"],
                                            "count": 0, "quests": []})
                reusable = section == "keys" or need.get("reusable")
                row["count"] = max(row["count"], need["count"]) if reusable else row["count"] + need["count"]
                if quest_id not in row["quests"]:
                    row["quests"].append(quest_id)
    order = {"keys": 0, "bring": 1, "find": 2}
    return sorted(rows.values(), key=lambda r: (order[r["section"]], describe(catalog, r["alts"]).lower()))


def describe(catalog, alternatives, limit=3):
    """Human readable: one name, "A / B / C" or "one of N items"."""
    if not alternatives:
        return "(any item, see description)"
    names = [catalog.items.get(i, {}).get("name", i) for i in alternatives]
    return " / ".join(names) if len(names) <= limit else f"one of {len(names)} items (e.g. {names[0]})"
