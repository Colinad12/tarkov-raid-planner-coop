"""The logic behind the web interface. The server (server.py) only passes requests on to this module.

All paths hang off one root folder so that the planner runs from any unpacked folder without hard-coded paths.
"""
import os
import re
import secrets
import threading
import time

from . import config, exporter, geo, hideout, logparser, mapassets, mapgroups, needs, net, profile, quests, route, tarkovdata, updater, wiki

TRADER_ORDER = ["Prapor", "Therapist", "Skier", "Peacekeeper", "Mechanic", "Ragman", "Jaeger", "Fence",
                "Lightkeeper", "Ref", "BTR Driver"]
CATEGORY_SHOWN = ("active", "available")
SECTIONS = ("keys", "bring", "find", "handin", "notes")
# Objective types that are done in a raid. Trader hand-ins, levels, skills etc. do not belong into the route.
RAID_TYPES = {"shoot", "extract", "findItem", "findQuestItem", "plantItem", "plantQuestItem", "mark", "useItem", "visit"}


class SetupError(ValueError):
    """Invalid input, e.g. during the first setup. The message is meant for the interface."""


class Planner:
    def __init__(self, root):
        self.root = root
        self.config_path = os.path.join(root, "user", "config.json")
        self.profile_path = os.path.join(root, "user", "profile.json")
        self.log_cache_path = os.path.join(root, "user", "log_cache.json")
        self.cache_path = os.path.join(root, "data", "cache.json")
        self.maps_dir = os.path.join(root, "data", "maps")
        self._lock = threading.RLock()
        self._catalog = None
        self._catalog_stamp = None
        self._detected = None  # (time, log folders found) of the last search
        self.update_info = None  # result of the last update check (see updater.check)
        self.update_error = None
        self.request_exit = None  # set by server.py: stops the server after an update was installed
        self._level = None  # PMC level entered during this run, never written to disk
        self.session_id = secrets.token_hex(8)  # changes with every start, the browser uses it to forget old per-run state

    # --- Basics -----------------------------------------------------------------------------------------------

    def config(self):
        """Saved settings plus the PMC level of this run. The level is deliberately kept in memory only: the user
        enters it at every start, so the quest lists always match the current level."""
        cfg = config.load(self.config_path)
        cfg["pmc_level"] = self._level
        return cfg

    def catalog(self):
        """Catalog from data/cache.json, reloaded when the file changes. None if there is no data."""
        try:
            stamp = os.stat(self.cache_path).st_mtime
        except OSError:
            return None
        with self._lock:
            if self._catalog is None or stamp != self._catalog_stamp:
                self._meta = tarkovdata.load(self.cache_path)
                self._catalog = quests.Catalog(self._meta)
                self._catalog_stamp = stamp
            return self._catalog

    def log_dir(self):
        """Configured log folder. It is found automatically once and then saved, so that not every
        map change searches all drives (a disconnected network drive would slow that down)."""
        cfg = self.config()
        if cfg["log_dir"] and os.path.isdir(cfg["log_dir"]):
            return cfg["log_dir"]
        found = self.detected_log_dirs()
        if found:
            with self._lock:
                cfg["log_dir"] = found[0]["path"]
                config.save(cfg, self.config_path)
            return found[0]["path"]
        return None

    def version(self):
        """Commit date and hash, filled in by git archive when the zip is built. "dev" when run from the repository."""
        try:
            with open(os.path.join(self.root, "VERSION"), encoding="utf-8") as handle:
                text = handle.read().strip()
        except OSError:
            return "dev"
        return "dev" if not text or "$Format" in text else text

    # --- Updates ----------------------------------------------------------------------------------------------

    def check_updates(self, timeout=8):
        """Asks GitHub whether a newer release exists. The result is kept in update_info / update_error."""
        try:
            info = updater.check(self.root, timeout)
            error = None
        except updater.UpdateError as caught:
            info, error = None, str(caught)
        self.update_info, self.update_error = info, error
        return {"update": info, "update_error": error}

    def install_update(self):
        """Installs the update found by check_updates and asks the server to stop, so that it can start again."""
        if not self.update_info or not self.update_info.get("available"):
            raise SetupError("There is no update to install.")
        try:
            self.install_update_files()
        except SetupError as caught:
            self.update_error = str(caught)
            raise
        if self.request_exit:
            self.request_exit()
        return {"restarting": True}

    def install_update_files(self):
        """Used at the start, before the server runs: installs the update and starts the helper that restarts the planner."""
        try:
            updater.update_and_restart(self.root, self.update_info["url"], print)
        except updater.UpdateError as caught:
            raise SetupError(str(caught))

    def detected_log_dirs(self):
        """Log folders found on this PC, newest first. The search is cached for a minute (it is only needed for the setup)."""
        with self._lock:
            now = time.time()
            if self._detected is None or now - self._detected[0] > 60:
                self._detected = (now, config.find_log_dirs())
            return self._detected[1]

    def state(self):
        cfg = self.config()
        catalog = self.catalog()
        found = self.detected_log_dirs()
        return {
            "version": self.version(),
            "session": self.session_id,
            "configured": cfg["pmc_level"] is not None and cfg["faction"] in ("USEC", "BEAR"),
            "config": {k: cfg[k] for k in ("log_dir", "mode", "pmc_level", "faction", "auto_update")},
            "update": self.update_info, "update_error": self.update_error,
            "detected_log_dir": found[0]["path"] if found else None,
            "detected_log_dirs": [{"path": f["path"], "sessions": f["sessions"],
                                   "newest_text": time.strftime("%d.%m.%Y %H:%M", time.localtime(f["newest"])) if f["newest"] else None}
                                  for f in found],
            "coop": {"url": cfg["coop_url"], "name": cfg["coop_name"]},
            "has_data": catalog is not None,
            "has_hideout": bool(catalog is not None and catalog.hideout),
            "has_maps": bool(mapassets.load(self.maps_dir)),
            "data": ({k: self._meta["meta"].get(k) for k in ("mode", "lang", "fetched_at")} if catalog else None),
        }

    # --- Setup ------------------------------------------------------------------------------------------------

    def check_log_dir(self, path):
        """Checks a folder the user typed. A game folder is accepted too: the log folder below it is found and returned."""
        if not path or not os.path.isdir(path):
            return {"ok": False, "sessions": 0, "exists": False}
        resolved = config.resolve_log_dir(path)
        if resolved is None:
            return {"ok": False, "sessions": 0, "exists": True}
        return {"ok": True, "sessions": len(logparser.find_push_logs(resolved)), "exists": True, "resolved": resolved}

    def setup(self, payload):
        try:
            level = int(payload.get("pmc_level"))
        except (TypeError, ValueError):
            raise SetupError("Please enter the PMC level as a number.")
        if not 1 <= level <= 79:
            raise SetupError("The PMC level must be between 1 and 79.")
        if payload.get("faction") not in ("USEC", "BEAR"):
            raise SetupError("Please choose USEC or BEAR.")
        if payload.get("mode", "pve") not in ("pve", "pvp"):
            raise SetupError("Unknown game mode.")
        log_dir = (payload.get("log_dir") or "").strip() or None
        if log_dir and not os.path.isdir(log_dir):
            raise SetupError("The log folder does not exist.")
        if log_dir:
            log_dir = config.resolve_log_dir(log_dir) or log_dir  # a game folder becomes the Logs folder inside it
        with self._lock:
            self._level = level  # memory only, config.save leaves it out
            cfg = self.config()
            cfg.update(faction=payload["faction"], mode=payload.get("mode", "pve"), log_dir=log_dir,
                       auto_update=bool(payload.get("auto_update", cfg["auto_update"])))
            config.save(cfg, self.config_path)
        return self.state()

    # --- Hideout ----------------------------------------------------------------------------------------------

    def hideout_view(self):
        catalog = self.catalog()
        if catalog is None or not catalog.hideout:
            return {"available": False, "stations": []}
        return hideout.view(catalog, profile.load(self.profile_path)["hideout"])

    def set_hideout_level(self, station_id, level):
        """The user tells the planner the current level of a station (it is in no log file). Out of range is clamped."""
        catalog = self.catalog()
        if catalog is None or station_id not in catalog.hideout:
            raise SetupError("Unknown hideout station.")
        try:
            level = max(0, min(int(level), hideout.top(catalog.hideout[station_id])))
        except (TypeError, ValueError):
            raise SetupError("The level must be a number.")
        with self._lock:
            data = profile.load(self.profile_path)
            profile.set_hideout_level(data, station_id, level)
            profile.save(self.profile_path, data)

    def hideout_plan(self, targets=None, next_ids=None):
        """Sums the items of the planned upgrades. `next_ids` = the next level of these stations (what the interface uses),
        `targets` = {station: level to reach} for any number of levels."""
        catalog = self.catalog()
        if catalog is None or not catalog.hideout:
            return None
        saved = profile.load(self.profile_path)["hideout"]
        if next_ids is not None:
            return hideout.plan_next(catalog, saved, next_ids)
        return hideout.plan(catalog, saved, targets if isinstance(targets, dict) else {})

    # --- Co-op ------------------------------------------------------------------------------------------------

    def set_coop(self, url, name):
        """Remembers the co-op server and the player name. The server origin also becomes part of the page's
        Content-Security-Policy (see coop_connect_src), so only that one server can be contacted by the page."""
        origin = config.coop_origin(url) if url else None
        if url and origin is None:
            raise SetupError("Please enter the server address like https://coop.example.com")
        with self._lock:
            cfg = self.config()
            cfg["coop_url"] = origin
            cfg["coop_name"] = " ".join(str(name or "").split())[:24] or None
            config.save(cfg, self.config_path)
        return {"url": cfg["coop_url"], "name": cfg["coop_name"]}

    def coop_connect_src(self):
        """Extra connect-src sources for the CSP: the configured co-op server over http(s) and ws(s), or nothing."""
        origin = config.coop_origin(self.config().get("coop_url"))
        if not origin:
            return ""
        return f" {origin} {'ws' + origin[4:]}"

    def coop_quests(self):
        """The player's own quest status for the room: {quest id: "started" | "done" | "failed"}. Only the status
        leaves the PC, never log lines. Quests the planner only guesses (locked, available ...) are left out."""
        catalog = self.catalog()
        if catalog is None:
            return {}
        _, _, _, _, info = self._states(catalog)
        names = {"active": "started", "done": "done", "failed": "failed"}
        return {quest_id: names[row["category"]] for quest_id, row in info.items() if row["category"] in names}

    # --- Log sync ---------------------------------------------------------------------------------------------

    def sync(self):
        """Incremental sync with the logs. Without a log folder the planner keeps working with manual marks only."""
        started = time.perf_counter()
        log_dir = self.log_dir()
        if not log_dir or not os.path.isdir(log_dir):
            return {"found": False, "stand": None, "stand_text": None, "files": 0, "read": 0, "new_events": 0,
                    "ms": 0}, {"version": logparser.CACHE_VERSION, "files": {}}
        with self._lock:
            cache, stats = logparser.sync(log_dir, self.log_cache_path)
        stand = logparser.log_stand(cache)
        stats.update(found=True, stand=stand, ms=round((time.perf_counter() - started) * 1000),
                     stand_text=time.strftime("%d.%m. %H:%M", time.localtime(stand)) if stand else None)
        return stats, cache

    def _states(self, catalog):
        cfg = self.config()
        stats, cache = self.sync()
        data = profile.load(self.profile_path)
        log_status = logparser.derive_status(cache, cfg["mode"], since=data.get("quests_since") or 0)
        overrides = data["overrides"]
        states = quests.infer(catalog, quests.known_states(log_status, overrides))
        info = quests.classify(catalog, states, cfg["pmc_level"], cfg["faction"])
        return stats, log_status, overrides, states, info

    # --- Views ------------------------------------------------------------------------------------------------

    def maps(self):
        catalog = self.catalog()
        if catalog is None:
            return []
        return [{"key": key, "name": name} for key, name in catalog.map_choices()]

    def anywhere_ids(self):
        """Quests the user has marked as "any location"."""
        return set(profile.load(self.profile_path)["anywhere"])

    def _quest_row(self, catalog, task, info, overrides, flagged=(), automatic=False):  # automatic: location is "any"
        row = info[task["id"]]
        trader = catalog.traders.get(task["trader"], {}).get("name", "?")
        # any_location: "manual" = marked by the user, "auto" = tied to no map by the data, otherwise None
        any_location = "manual" if task["id"] in flagged else ("auto" if automatic else None)
        return {"id": task["id"], "name": task["name"], "trader": trader, "level": task.get("minPlayerLevel", 0),
                "category": row["category"], "source": row["source"], "ready": bool(row.get("ready")),
                "override": task["id"] in overrides, "trader_hint": row["trader_hint"], "any_location": any_location,
                "gate": row.get("gate"),
                "wiki": task.get("wikiLink"), "has_preds": bool(task.get("taskRequirements"))}

    @staticmethod
    def _sorted(rows):
        def key(row):
            trader = row["trader"]
            return (TRADER_ORDER.index(trader) if trader in TRADER_ORDER else 99, trader, row["name"].lower())
        return sorted(rows, key=key)

    def map_view(self, group):
        """Everything for the quest list of a map. Syncs with the log first."""
        catalog = self.catalog()
        if catalog is None or group not in dict(catalog.map_choices()):
            return None
        stats, log_status, overrides, states, info = self._states(catalog)
        view = {"map": {"key": group, "name": catalog.group_names[group]}, "log": stats,
                "level_known": self.config()["pmc_level"] is not None,
                "unknown_quests": sorted(q for q in log_status if q not in catalog.tasks),
                "active": [], "available": [], "anywhere_active": [], "anywhere_available": [], "gated": [], "hidden": {}}
        flagged = self.anywhere_ids()
        free = {t["id"]: t for t in catalog.tasks_anywhere()}  # tied to no map by the data
        free.update({i: catalog.tasks[i] for i in flagged if i in catalog.tasks})  # marked as any location by the user
        bound = [t for t in catalog.tasks_on(group) if t["id"] not in flagged]
        for bucket, tasks in (("", bound), ("anywhere_", list(free.values()))):
            for task in tasks:
                category = info[task["id"]]["category"]
                if category in CATEGORY_SHOWN:
                    view[bucket + category].append(self._quest_row(catalog, task, info, overrides, flagged, bool(bucket)))
                elif category == "gated" and not bucket:  # any-location quests would repeat on every map
                    view["gated"].append(self._quest_row(catalog, task, info, overrides, flagged, False))
                elif not bucket:
                    view["hidden"][category] = view["hidden"].get(category, 0) + 1
        for key in ("active", "available", "anywhere_active", "anywhere_available", "gated"):
            view[key] = self._sorted(view[key])
        return view

    def search(self, text, limit=60):
        """Quests of every map and every state (also done, failed, locked) whose name or trader matches the text."""
        catalog = self.catalog()
        words = (text or "").lower().split()
        if catalog is None or not words:
            return {"query": text, "results": [], "total": 0}
        _, _, overrides, _, info = self._states(catalog)
        flagged = self.anywhere_ids()
        found = []
        for task in catalog.tasks.values():
            trader = catalog.traders.get(task["trader"], {}).get("name", "?")
            haystack = f"{task['name']} {trader}".lower()
            if all(word in haystack for word in words):
                row = self._quest_row(catalog, task, info, overrides, flagged)
                groups = catalog.groups(task["id"])
                row["map"] = ", ".join(catalog.group_names[g] for g in sorted(groups)) if groups else "Any location"
                found.append(row)
        found = self._sorted(found)
        return {"query": text, "results": found[:limit], "total": len(found)}

    def wiki_images(self, quest_id):
        """Guide images of a quest from the Tarkov wiki, for the route mode. Raises SetupError with a readable message."""
        catalog = self.catalog()
        task = catalog.tasks.get(quest_id) if catalog else None
        if task is None:
            raise SetupError("Unknown quest.")
        title = wiki.title_from_link(task.get("wikiLink"))
        if title is None:
            raise SetupError("There is no wiki page for this quest in the game data.")
        try:
            return {"quest": quest_id, "wiki": task["wikiLink"], "images": wiki.images(title)}
        except wiki.WikiError as error:
            raise SetupError(str(error))

    def predecessors(self, quest_id):
        """Prerequisites of a quest with their current state, only shown on request."""
        catalog = self.catalog()
        if catalog is None or quest_id not in catalog.tasks:
            return None
        _, _, overrides, _, info = self._states(catalog)
        rows = [self._quest_row(catalog, catalog.tasks[p], info, overrides) for p in catalog.predecessors(quest_id)]
        return {"quest": quest_id, "predecessors": self._sorted(rows),
                "bulk_marked": sum(1 for o in overrides.values() if o.get("via") == quest_id)}

    def quest_info(self, quest_id):
        """What a quest asks for: all its objectives with the maps they are on (the data has no story text)."""
        catalog = self.catalog()
        task = catalog.tasks.get(quest_id) if catalog else None
        if task is None:
            return None
        objectives = []
        for o in task["objectives"]:
            maps = [catalog.maps[m]["name"] for m in o.get("maps") or [] if m in catalog.maps]
            objectives.append({"text": o["description"], "optional": bool(o.get("optional")), "maps": maps})
        return {"quest": quest_id, "name": task["name"], "objectives": objectives}

    def plan(self, group, quest_ids):
        """Needed items per chosen quest and the combined packing list."""
        catalog = self.catalog()
        if catalog is None or group not in dict(catalog.map_choices()):
            return None
        tasks = [catalog.tasks[q] for q in quest_ids if q in catalog.tasks]
        flagged = self.anywhere_ids()
        plan = {t["id"]: needs.needs_for_task(catalog, t, group, anywhere=t["id"] in flagged) for t in tasks}
        access = needs.map_access(catalog, group)
        if access["keys"]:
            plan["_map"] = access

        def render(need):
            alts = need["alts"] or []
            return {"label": needs.describe(catalog, need["alts"]), "count": need["count"], "fir": need["fir"],
                    "text": need["text"], "optional": need["optional"],
                    "alts": [catalog.items.get(i, {}).get("name", i) for i in alts] if len(alts) > 3 else []}

        result = {"quests": [], "access": [render(n) for n in access["keys"]], "packing": []}
        for task in tasks:
            on_map = [o for o in task["objectives"] if task["id"] in flagged or self._on_map(catalog, o, group)]
            result["quests"].append({
                "id": task["id"], "name": task["name"], "wiki": task.get("wikiLink"),
                "trader": catalog.traders.get(task["trader"], {}).get("name", "?"), "needs": {s: [render(n) for n in plan[task["id"]][s]] for s in SECTIONS},
                "objectives": [{"text": o["description"], "optional": bool(o.get("optional")), "here": o in on_map}
                               for o in task["objectives"]]})
        titles = {t["id"]: t["name"] for t in tasks}
        for row in needs.packing_list(catalog, plan):
            result["packing"].append({"section": row["section"], "count": row["count"], "fir": row["fir"],
                                      "label": needs.describe(catalog, row["alts"]),
                                      "alts": [catalog.items.get(i, {}).get("name", i) for i in row["alts"]]
                                      if len(row["alts"]) > 3 else [],
                                      "quests": [titles.get(q, "Map access") for q in row["quests"]],
                                      "key": f"{row['section']}:{'|'.join(row['alts'])}:{int(row['fir'])}"})
        return result

    # --- Map and route ----------------------------------------------------------------------------------------

    def _geo(self, group):
        meta = mapassets.load(self.maps_dir).get(group)
        return (geo.MapGeo(meta), meta) if meta and meta.get("bounds") else (None, None)

    @staticmethod
    def _point(mapgeo, x, z):
        u, v = mapgeo.project(x, z)
        outside = not (0 <= u <= 1 and 0 <= v <= 1)
        return {"x": x, "z": z, "u": min(1, max(0, u)), "v": min(1, max(0, v)), "outside": outside}

    @staticmethod
    def _is_btr(catalog, task, objective):
        """BTR driver quests and objectives that mention the BTR. The BTR drives around, so there is no exact place."""
        return catalog.traders.get(task["trader"], {}).get("name") == "BTR Driver" \
            or re.search(r"\bBTR\b", objective.get("description", "")) is not None

    @staticmethod
    def _objective_points(catalog, objective, group, mapgeo):
        raw = [z["position"] for z in objective.get("zones", []) if catalog.group_of.get(z["map"]) == group]
        for spot in objective.get("spots", []):
            if catalog.group_of.get(spot["map"]) == group:
                raw += spot["positions"]
        seen, points = set(), []
        for position in raw:  # the same position on map variants (e.g. Ground Zero / 21+) only once
            key = (round(position["x"]), round(position["z"]))
            if key not in seen:
                seen.add(key)
                points.append(Planner._point(mapgeo, position["x"], position["z"]))
        return points

    def _stops(self, catalog, tasks, group, mapgeo):
        """One stop per objective with a position on this map. Several points of one objective are alternatives.
        BTR objectives are no stops: they are listed without a fixed location, see _unplaced."""
        stops = []
        for index, task in enumerate(tasks):
            for objective in task["objectives"]:
                if self._is_btr(catalog, task, objective):
                    continue
                points = self._objective_points(catalog, objective, group, mapgeo)
                if points:
                    stops.append({"id": f"{task['id']}:{objective['id']}", "quest": task["id"], "quest_name": task["name"],
                                  "text": objective["description"], "type": objective["type"],
                                  "optional": bool(objective.get("optional")), "color": index % 8, "points": points})
        return stops

    def _unplaced(self, catalog, tasks, group, placed_ids, flagged=(), mapgeo=None):
        """Raid objectives of this map without a fixed position. They are listed, not part of the route line.
        BTR objectives ("btr": True) carry the points where they are on the map, they are only shown as markers."""
        result = []
        for index, task in enumerate(tasks):
            found_sets = {frozenset(o["items"]) for o in task["objectives"] if o["type"] == "findItem" and o.get("items")}
            for objective in task["objectives"]:
                kind = objective["type"]
                stop_id = f"{task['id']}:{objective['id']}"
                if stop_id in placed_ids or not (task["id"] in flagged or self._on_map(catalog, objective, group)):
                    continue
                if kind not in RAID_TYPES and not (kind == "giveItem" and objective.get("foundInRaid")):
                    continue
                if kind == "giveItem" and objective.get("items") and frozenset(objective["items"]) in found_sets:
                    continue  # "Hand in X" is already covered by the matching "Find X"
                btr = self._is_btr(catalog, task, objective)
                result.append({"id": stop_id, "quest": task["id"], "quest_name": task["name"], "text": objective["description"],
                               "type": kind, "optional": bool(objective.get("optional")), "color": index % 8, "btr": btr,
                               "points": self._objective_points(catalog, objective, group, mapgeo) if btr and mapgeo else []})
        return result

    def _variants(self, catalog, group):
        """Map variants that apply to the configured level (e.g. Ground Zero up to level 20, or from 21)."""
        level = self.config()["pmc_level"]
        maps = [m for m in catalog.maps.values()
                if catalog.group_of[m["id"]] == group and m["normalizedName"] not in mapgroups.HIDDEN]
        if level is not None:
            fitting = [m for m in maps if (m.get("minLevel") or 0) <= level <= (m.get("maxLevel") or 100)]
            maps = fitting or maps
        return maps

    def _extracts(self, catalog, group, mapgeo, tasks):
        variants = [m for m in self._variants(catalog, group) if m["extracts"]]
        required = {}
        for task in tasks:
            for objective in task["objectives"]:
                if objective["type"] == "extract" and objective.get("exitName"):
                    required.setdefault(objective["exitName"], []).append(task["name"])
        result = []
        for entry in variants:
            switches = {s["id"]: s for s in entry["switches"]}
            # A switch that hangs on every extract of the map (Customs: 28 of 28) is a data artifact and
            # not a real condition. It is only shown as a weak hint.
            on_every_extract = set.intersection(*[set(e.get("switches") or []) for e in entry["extracts"]]) \
                if len(entry["extracts"]) > 1 else set()
            for extract in entry["extracts"]:
                if not extract.get("position") or extract.get("faction") not in ("pmc", "shared", None):
                    continue
                conditions, hard = [], 0
                if extract.get("faction") == "shared":
                    conditions.append("Shared extract (scavs can use it too)")
                if extract.get("faction") is None:
                    conditions.append("Faction not given in the data")
                if "flare" in (extract.get("key") or "").lower():
                    conditions.append("Flare needed (derived from the extract name, not from the data)")
                    hard += 1
                switch_points = []
                for switch_id in extract.get("switches") or []:
                    switch = switches.get(switch_id)
                    if switch and switch.get("position"):
                        name = switch["name"] if switch.get("name") and not switch["name"].startswith("switch_") \
                            else "Switch (white marker on the map)"
                        if switch_id in on_every_extract:
                            conditions.append(f"Switch per data: {name} (listed for every extract on this map, "
                                              "probably not needed everywhere)")
                        else:
                            conditions.append(f"Switch needed: {name}")
                            hard += 1
                        switch_points.append({"name": name, **self._point(mapgeo, switch["position"]["x"], switch["position"]["z"])})
                transfer = extract.get("transferItem")
                if transfer:
                    item = catalog.items.get(transfer["item"], {}).get("name", transfer["item"])
                    conditions.append(f"Hand-in needed: {transfer.get('count', 1)}× {item}")
                    hard += 1
                label = extract["name"] + (f" ({entry['name']})" if len(variants) > 1 else "")
                result.append({"id": extract["id"], "label": label, "faction": extract.get("faction"),
                               "conditions": conditions, "warn": hard > 0, "switch_points": switch_points,
                               "required_by": required.get(extract.get("key"), []),
                               **self._point(mapgeo, extract["position"]["x"], extract["position"]["z"])})
        return sorted(result, key=lambda e: e["label"].lower())

    def route_view(self, group, quest_ids, spawn_key=None, extract_id=None, order=None):
        """Map, stops, spawn areas and extracts. The order is optimised (see route.py) or comes from `order`."""
        catalog = self.catalog()
        if catalog is None or group not in dict(catalog.map_choices()):
            return None
        mapgeo, meta = self._geo(group)
        if mapgeo is None:
            return {"geo": {"available": False}, "stops": [], "unplaced": [], "spawn_areas": [], "extracts": [],
                    "spawn": None, "extract": None, "length_m": 0}
        tasks = [catalog.tasks[q] for q in quest_ids if q in catalog.tasks]
        stops = {s["id"]: s for s in self._stops(catalog, tasks, group, mapgeo)}
        extracts = self._extracts(catalog, group, mapgeo, tasks)
        spawns = [s for m in self._variants(catalog, group) for s in m["spawns"]]
        areas = route.spawn_areas(spawns, mapgeo.project)
        extract = next((e for e in extracts if e["id"] == extract_id), None)
        if extract is None and extract_id is None:  # not chosen (unlike "" = deliberately none): suggest the extract a quest requires
            wanted = [e for e in extracts if e["required_by"]]
            extract = wanted[0] if len(wanted) == 1 else None
        area = next((a for a in areas if a["key"] == spawn_key), None)
        start = (area["x"], area["z"]) if area else None
        end = (extract["x"], extract["z"]) if extract else None
        if order:  # manual order (drag and drop): every stop is visited at its nearest point
            ids = [i for i in order if i in stops] + [i for i in stops if i not in order]
            ordered, here = [], start
            for stop_id in ids:
                points = stops[stop_id]["points"]
                point = points[0] if here is None else min(points, key=lambda p: route.distance(here, (p["x"], p["z"])))
                ordered.append((stops[stop_id], point))
                here = (point["x"], point["z"])
        else:
            ordered = route.order_stops([{**s, "points": [(p["x"], p["z"]) for p in s["points"]]} for s in stops.values()],
                                        start, end)
            ordered = [(stops[s["id"]], next(p for p in stops[s["id"]]["points"] if (p["x"], p["z"]) == pt))
                       for s, pt in ordered]
        result_stops = [{**{k: v for k, v in s.items()}, "n": n, "visit": {"u": p["u"], "v": p["v"]}}
                        for n, (s, p) in enumerate(ordered, 1)]
        image = f"/maps/{meta['svg']}" if meta.get("svg") else None
        return {"geo": {"available": True, "image": image, "aspect": mapgeo.aspect}, "stops": result_stops,
                "unplaced": self._unplaced(catalog, tasks, group, set(stops), self.anywhere_ids(), mapgeo), "spawn_areas": areas, "spawn": area["key"] if area else None, "extracts": extracts,
                "extract": extract["id"] if extract else None,
                "length_m": round(route.total_length([(s, (p["x"], p["z"])) for s, p in ordered], start, end))}

    def export_html(self, group, quest_ids, spawn_key=None, extract_id=None, order=None):
        """Builds the standalone HTML file and saves a copy in export/. Returns (file name, HTML)."""
        catalog = self.catalog()
        plan = self.plan(group, quest_ids)
        view = self.route_view(group, quest_ids, spawn_key, extract_id, order)
        if catalog is None or plan is None or view is None or not view["geo"]["available"]:
            raise SetupError("Map data is missing. Please run \"Update data\" first.")
        meta = mapassets.load(self.maps_dir)[group]
        image = None
        if meta.get("svg"):
            with open(os.path.join(self.maps_dir, meta["svg"]), "rb") as handle:
                image = handle.read()
        document = exporter.render({
            "title": catalog.group_names[group], "generated": time.strftime("%d.%m.%Y %H:%M"), "image_bytes": image,
            "aspect": view["geo"]["aspect"], "route": view, "plan": plan,
            "spawn": next((a for a in view["spawn_areas"] if a["key"] == view["spawn"]), None),
            "extract": next((e for e in view["extracts"] if e["id"] == view["extract"]), None)})
        filename = f"raid-{group}-{time.strftime('%Y%m%d-%H%M%S')}.html"
        os.makedirs(os.path.join(self.root, "export"), exist_ok=True)
        with open(os.path.join(self.root, "export", filename), "w", encoding="utf-8") as handle:
            handle.write(document)
        return filename, document

    @staticmethod
    def _on_map(catalog, objective, group):
        groups = catalog.objective_groups(objective)
        return not groups or group in groups

    # --- Marks ------------------------------------------------------------------------------------------------

    def set_override(self, quest_id, state):
        catalog = self.catalog()
        if catalog is None or quest_id not in catalog.tasks:
            raise SetupError("Unknown quest.")
        with self._lock:
            data = profile.load(self.profile_path)
            if state == "clear":
                profile.clear_override(data, quest_id)
            else:
                profile.set_override(data, quest_id, state)
            profile.save(self.profile_path, data)

    def reset_quests(self):
        """After a prestige: forget everything the logs and the manual marks said about quests until now.
        Later log events count again. Hideout levels and the "any location" marks are kept."""
        with self._lock:
            data = profile.load(self.profile_path)
            data["quests_since"] = int(time.time())
            data["overrides"] = {}
            profile.save(self.profile_path, data)

    def set_overrides(self, quest_ids, state):
        """Sets several quests at once (e.g. "Mark all done"). Same rules as set_override."""
        catalog = self.catalog()
        known = [q for q in quest_ids if catalog is not None and q in catalog.tasks]
        with self._lock:
            data = profile.load(self.profile_path)
            for quest_id in known:
                profile.set_override(data, quest_id, state)
            profile.save(self.profile_path, data)
        return len(known)

    def set_anywhere(self, quest_id, flag):
        catalog = self.catalog()
        if catalog is None or quest_id not in catalog.tasks:
            raise SetupError("Unknown quest.")
        with self._lock:
            data = profile.load(self.profile_path)
            profile.set_anywhere(data, quest_id, bool(flag))
            profile.save(self.profile_path, data)

    def mark_predecessors(self, quest_id):
        catalog = self.catalog()
        if catalog is None or quest_id not in catalog.tasks:
            raise SetupError("Unknown quest.")
        with self._lock:
            data = profile.load(self.profile_path)
            marked = profile.mark_predecessors_done(data, catalog, quest_id)
            profile.save(self.profile_path, data)
        return len(marked)

    def unmark_predecessors(self, quest_id):
        with self._lock:
            data = profile.load(self.profile_path)
            profile.clear_bulk(data, quest_id)
            profile.save(self.profile_path, data)

    # --- Game data --------------------------------------------------------------------------------------------

    def update_data(self):
        """Downloads game data and map images. A failed download becomes a message the user can act on, the existing
        data stays untouched. Problems with the map images alone are reported as a warning."""
        cfg = self.config()
        warnings = []
        try:
            with self._lock:
                cache = tarkovdata.update(self.cache_path, cfg["mode"], cfg["lang"],
                                          progress=lambda line: warnings.append(line.strip()) if "could not be" in line else None,
                                          maps_dir=self.maps_dir)
        except net.DownloadError as error:
            raise SetupError(str(error))
        self._catalog = None
        result = {"quests": len(cache["tasks"]), "maps": len(cache["maps"]), "items": len(cache["items"])}
        if warnings:
            result["warning"] = warnings[0]
        return result
