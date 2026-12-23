"""Hideout upgrades: what the next levels cost and the summed items of the upgrades the user plans.

The game does not log the hideout levels, so the user enters the current level of each station (profile.json). The data
comes from json.tarkov.dev (see docs/api.md). A station has levels 1..N, level 0 means "not built".
"""
import re


def top(station):
    return max((lv["level"] for lv in station["levels"]), default=0)


def current(hideout, saved):
    """{station id: current level}, clamped to what the station has. Unknown or broken entries count as 0."""
    levels = {}
    for station_id, station in hideout.items():
        try:
            number = int((saved or {}).get(station_id, 0))
        except (TypeError, ValueError):
            number = 0
        levels[station_id] = max(0, min(number, top(station)))
    return levels


def _level(station, number):
    return next((lv for lv in station["levels"] if lv["level"] == number), None)


def _skill_name(skill):
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", str(skill))  # "HideoutManagement" -> "Hideout Management"


def _item_row(catalog, entry):
    info = catalog.items.get(entry["item"]) or {}
    return {"item": entry["item"], "name": info.get("name") or entry["item"], "short": info.get("short") or "",
            "count": entry["count"], "fir": entry["fir"]}


def _station_name(hideout, station_id):
    return hideout.get(station_id, {}).get("name", "?")


def _trader_name(catalog, trader_id):
    return catalog.traders.get(trader_id, {}).get("name", "?")


def view(catalog, saved):
    """All stations with the current level and what the next level needs."""
    have = current(catalog.hideout, saved)
    rows = []
    for station_id, station in catalog.hideout.items():
        level = have[station_id]
        nxt = _level(station, level + 1)
        row = {"id": station_id, "name": station["name"], "level": level, "max": top(station), "next": None, "blocked": False}
        if nxt:
            row["next"] = {
                "level": nxt["level"], "time": nxt["time"],
                "items": sorted((_item_row(catalog, e) for e in nxt["items"]), key=lambda r: (not r["fir"], r["name"].lower())),
                "stations": [{"name": _station_name(catalog.hideout, r["station"]), "level": r["level"],
                              "met": have.get(r["station"], 0) >= r["level"]} for r in nxt["stations"]],
                "traders": [{"name": _trader_name(catalog, r["trader"]), "level": r["level"]} for r in nxt["traders"]],
                "skills": [{"name": _skill_name(r["skill"]), "level": r["level"]} for r in nxt["skills"]],
            }
            row["blocked"] = any(not r["met"] for r in row["next"]["stations"])  # another station has to be built first
        rows.append(row)
    rows.sort(key=lambda r: r["name"].lower())
    return {"available": True, "stations": rows}


def plan_next(catalog, saved, station_ids):
    """What the NEXT level of each of these stations needs (the planner assumes everything is built up to the maximum, one
    level after the other). Unknown stations and stations that are already at the top are ignored."""
    have = current(catalog.hideout, saved)
    targets = {}
    for station_id in station_ids if isinstance(station_ids, list) else []:
        if isinstance(station_id, str) and station_id in have and have[station_id] < top(catalog.hideout[station_id]):
            targets[station_id] = have[station_id] + 1
    return plan(catalog, saved, targets)


def plan(catalog, saved, targets):
    """Sums everything that is needed to bring the chosen stations to their target levels.

    `targets` is {station id: target level}. Levels at or below the current level and unknown stations are ignored.
    Items are split into "find" (found in raid) and "other" (buy, barter, any origin). Station requirements that the plan
    itself fulfils count as "in plan"; trader levels and skills are only listed (the planner cannot see them).
    """
    have = current(catalog.hideout, saved)
    wanted = {}
    for station_id, target in (targets or {}).items():
        station = catalog.hideout.get(station_id)
        try:
            target = min(int(target), top(station)) if station else 0
        except (TypeError, ValueError):
            continue
        if station and target > have[station_id]:
            wanted[station_id] = target

    totals, upgrades, total_time = {}, [], 0
    stations_needed, traders_needed, skills_needed = {}, {}, {}
    for station_id in sorted(wanted, key=lambda s: catalog.hideout[s]["name"].lower()):
        station = catalog.hideout[station_id]
        seconds = 0
        for number in range(have[station_id] + 1, wanted[station_id] + 1):
            level = _level(station, number)
            if level is None:
                continue
            seconds += level["time"]
            for entry in level["items"]:
                key = (entry["item"], entry["fir"])
                totals[key] = totals.get(key, 0) + entry["count"]
            for r in level["stations"]:
                if r["station"] == station_id or have.get(r["station"], 0) >= r["level"]:
                    continue  # the previous level of the same station, or already built
                status = "plan" if wanted.get(r["station"], 0) >= r["level"] else "missing"
                stations_needed.setdefault((r["station"], r["level"]), {"status": status, "for": set()})["for"].add(station["name"])
            for r in level["traders"]:
                traders_needed.setdefault((r["trader"], r["level"]), set()).add(station["name"])
            for r in level["skills"]:
                skills_needed.setdefault((r["skill"], r["level"]), set()).add(station["name"])
        total_time += seconds
        upgrades.append({"id": station_id, "name": station["name"], "from": have[station_id], "to": wanted[station_id], "time": seconds})

    rows = [dict(_item_row(catalog, {"item": item, "count": count, "fir": fir})) for (item, fir), count in totals.items()]
    rows.sort(key=lambda r: r["name"].lower())
    return {
        "upgrades": upgrades, "time": total_time,
        "find": [r for r in rows if r["fir"]], "other": [r for r in rows if not r["fir"]],
        "stations": [{"name": _station_name(catalog.hideout, s), "level": n, "status": v["status"], "for": sorted(v["for"])}
                     for (s, n), v in sorted(stations_needed.items(), key=lambda kv: (_station_name(catalog.hideout, kv[0][0]).lower(), kv[0][1]))],
        "traders": [{"name": _trader_name(catalog, t), "level": n, "for": sorted(names)}
                    for (t, n), names in sorted(traders_needed.items(), key=lambda kv: (_trader_name(catalog, kv[0][0]).lower(), kv[0][1]))],
        "skills": [{"name": _skill_name(s), "level": n, "for": sorted(names)}
                   for (s, n), names in sorted(skills_needed.items(), key=lambda kv: (_skill_name(kv[0][0]).lower(), kv[0][1]))],
    }
