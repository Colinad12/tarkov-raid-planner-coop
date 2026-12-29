import http.client
import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import server  # noqa: E402
from app import service  # noqa: E402
from test_logparser import chat  # noqa: E402

CUSTOMS = "m-customs"


def objective(kind, **extra):
    return {"id": "o-" + kind, "type": kind, "description": kind + " Text", "maps": [CUSTOMS], **extra}


def make_cache():
    def task(tid, reqs=(), level=1, objectives=None, **extra):
        return {"id": tid, "name": "Quest " + tid, "trader": "tr", "minPlayerLevel": level, "failOn": [], "map": CUSTOMS,
                "taskRequirements": [{"task": r, "status": ["complete"]} for r in reqs],
                "objectives": objectives or [objective("visit")], **extra}
    def zoned(oid, x, z):
        return {**objective("visit"), "id": oid, "description": f"Place {oid}", "zones": [{"map": CUSTOMS, "position": {"x": x, "y": 0, "z": z}}]}

    tasks = {t["id"]: t for t in (
        task("a"), task("b", ["a"]), task("c", ["b"]), task("high", level=60),
        task("pack", objectives=[objective("plantItem", items=["i1"], count=2)]),
        task("anywhere", map=None, objectives=[{"id": "o", "type": "giveItem", "description": "give", "items": ["i1"], "count": 1}]),
        task("route1", objectives=[zoned("far", 90, 50), zoned("near", 10, 50),
                                   {**objective("extract"), "id": "ex", "description": "Leave the map", "exitName": "ex_gate"}]),
    )}
    point = lambda x, z: {"x": x, "y": 0, "z": z}
    extracts = [
        {"id": "e1", "key": "ex_gate", "name": "Gate", "faction": "pmc", "position": point(95, 50), "switches": [], "transferItem": None},
        {"id": "e2", "key": "ex_scav", "name": "Scav hole", "faction": "scav", "position": point(5, 5), "switches": [], "transferItem": None},
        {"id": "e3", "key": "ex_pay", "name": "Paid", "faction": "shared", "position": point(50, 95), "switches": ["s1"],
         "transferItem": {"item": "i1", "count": 3}},
        {"id": "e4", "key": "ex_pmc_flare", "name": "Flare exit", "faction": "pmc", "position": point(50, 5), "switches": [],
         "transferItem": None},
    ]
    variant = lambda mid, name, low, high: {"id": mid, "normalizedName": name, "name": name, "extracts": [], "spawns": [],
                                            "switches": [], "accessKeys": [], "minLevel": low, "maxLevel": high}
    spawns = [{"position": point(5, 50), "zone": "z1"}, {"position": point(8, 52), "zone": "z2"}, {"position": point(95, 95), "zone": "z3"}]
    return {"meta": {"mode": "pve", "lang": "de", "fetched_at": "2026-12-22T12:00:00"},
            "maps": {CUSTOMS: {"id": CUSTOMS, "normalizedName": "customs", "name": "Customs", "extracts": extracts, "spawns": spawns,
                               "switches": [{"id": "s1", "name": "switch_power_lever", "position": point(60, 60)}], "accessKeys": []},
                     "gz-low": variant("gz-low", "ground-zero", 0, 20), "gz-high": variant("gz-high", "ground-zero-21", 0, 100),
                     "gz-tut": variant("gz-tut", "ground-zero-tutorial", 0, 100)},
            "tasks": tasks, "items": {"i1": {"name": "Marker"}}, "traders": {"tr": {"name": "Prapor"}, "btr": {"name": "BTR Driver"}}}  # "btr" is only used by the BTR test


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        os.makedirs(os.path.join(self.root, "data"))
        with open(os.path.join(self.root, "data", "cache.json"), "w", encoding="utf-8") as handle:
            json.dump(make_cache(), handle)
        os.makedirs(os.path.join(self.root, "data", "maps"))
        with open(os.path.join(self.root, "data", "maps", "maps.json"), "w", encoding="utf-8") as handle:
            json.dump({"customs": {"bounds": [[0, 0], [100, 100]], "svgBounds": None, "transform": [1, 0, 1, 0],
                                   "coordinateRotation": 0, "svg": "customs.svg", "viewBox": [0, 0, 100, 100]}}, handle)
        with open(os.path.join(self.root, "data", "maps", "customs.svg"), "w", encoding="utf-8") as handle:
            handle.write("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'><rect width='100' height='100'/></svg>")
        self.logs = os.path.join(self.root, "Logs")
        self.push = self.write_session("2025.03.13_16-47-52", chat("2025-03-13 20:00:00.000", 10, "b", "description", 100))
        self.planner = service.Planner(self.root)
        self.planner.setup({"pmc_level": 42, "faction": "BEAR", "mode": "pve", "log_dir": self.logs})

    def write_session(self, name, text):
        folder = os.path.join(self.logs, f"log_{name}_1.3.5.1.49322")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, f"{name} backend_000.log"), "w") as handle:
            handle.write("https://gw-pve.escapefromtarkov.com/x\n")
        path = os.path.join(folder, f"{name} push-notifications_000.log")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def ids(self, rows):
        return [row["id"] for row in rows]


class ServiceTests(Base):
    def test_setup_validation(self):
        planner = service.Planner(self.root)
        for payload in ({"pmc_level": "x", "faction": "USEC"}, {"pmc_level": 99, "faction": "USEC"},
                        {"pmc_level": 30, "faction": "SCAV"}, {"pmc_level": 30, "faction": "BEAR", "log_dir": "/does/not/exist"},
                        {"pmc_level": 30, "faction": "BEAR", "mode": "xyz"}):
            with self.assertRaises(service.SetupError):
                planner.setup(payload)

    def test_pmc_level_lives_only_in_memory_of_one_run(self):
        self.planner.setup({"pmc_level": 42, "faction": "BEAR", "mode": "pve", "log_dir": self.logs})
        self.assertEqual(self.planner.config()["pmc_level"], 42)
        self.assertTrue(self.planner.state()["configured"])
        with open(self.planner.config_path, encoding="utf-8") as handle:
            self.assertNotIn("pmc_level", json.load(handle))
        restarted = service.Planner(self.root)  # a new start does not know the level any more and asks for it
        self.assertIsNone(restarted.config()["pmc_level"])
        self.assertFalse(restarted.state()["configured"])
        self.assertNotEqual(restarted.session_id, self.planner.session_id)

    def test_old_config_with_a_saved_level_is_ignored(self):
        with open(self.planner.config_path, "w", encoding="utf-8") as handle:
            json.dump({"pmc_level": 30, "faction": "USEC", "mode": "pve"}, handle)
        self.assertIsNone(service.config.load(self.planner.config_path)["pmc_level"])

    def test_setup_turns_a_game_folder_into_its_logs_folder(self):
        game = os.path.join(self.root, "SteamLibrary", "Escape from Tarkov")
        logs = os.path.join(game, "Logs")
        os.makedirs(os.path.join(logs, "log_2025.03.12_18-20-10_1.0.0.0.1"))
        check = self.planner.check_log_dir(game)
        self.assertEqual((check["ok"], check["exists"], check["resolved"]), (True, True, logs))
        self.planner.setup({"pmc_level": 42, "faction": "BEAR", "mode": "pve", "log_dir": game})
        self.assertEqual(self.planner.config()["log_dir"], logs)

    def test_check_log_dir_tells_apart_missing_and_wrong_folders(self):
        empty = os.path.join(self.root, "empty")
        os.makedirs(empty)
        self.assertEqual(self.planner.check_log_dir(empty), {"ok": False, "sessions": 0, "exists": True})
        self.assertEqual(self.planner.check_log_dir(os.path.join(self.root, "gone")), {"ok": False, "sessions": 0, "exists": False})

    def test_state_lists_the_log_folders_found_on_this_pc(self):
        found = [{"path": "X:\\Games\\Escape from Tarkov\\Logs", "sessions": 3, "newest": 1_700_000_000.0}]
        self.planner._detected = (time.time(), found)
        state = self.planner.state()
        self.assertEqual(state["detected_log_dir"], found[0]["path"])
        self.assertEqual((state["detected_log_dirs"][0]["sessions"], bool(state["detected_log_dirs"][0]["newest_text"])), (3, True))

    def test_first_found_log_folder_is_remembered_when_none_is_configured(self):
        self.planner.setup({"pmc_level": 42, "faction": "BEAR", "mode": "pve", "log_dir": ""})
        found = [{"path": self.logs, "sessions": 1, "newest": 1.0}]
        self.planner._detected = (time.time(), found)
        self.assertEqual(self.planner.log_dir(), self.logs)
        self.assertEqual(self.planner.config()["log_dir"], self.logs)

    def test_failed_download_becomes_a_clear_message_and_keeps_the_data(self):
        before = self.planner.catalog()
        with mock.patch.object(service.tarkovdata, "update", side_effect=service.net.DownloadError("json.tarkov.dev answered HTTP 502 Bad Gateway.")):
            with self.assertRaises(service.SetupError) as caught:
                self.planner.update_data()
        self.assertIn("502", str(caught.exception))
        self.assertIs(self.planner.catalog(), before)  # nothing was thrown away

    def test_map_image_problem_is_a_warning_not_a_failure(self):
        def fake_update(path, mode, lang, progress, maps_dir):
            progress("  Map images could not be loaded: boom")
            return {"tasks": {}, "maps": {}, "items": {}}
        with mock.patch.object(service.tarkovdata, "update", side_effect=fake_update):
            result = self.planner.update_data()
        self.assertEqual(result["quests"], 0)
        self.assertIn("could not be loaded", result["warning"])

    def test_version_label(self):
        self.assertEqual(self.planner.version(), "dev")  # no VERSION file in the test root
        path = os.path.join(self.root, "VERSION")
        for content, expected in (("$Format:%cs$ $Format:%h$\n", "dev"), ("2026-12-22 abc1234\n", "2026-12-22 abc1234"), ("", "dev")):
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(content)
            self.assertEqual(self.planner.version(), expected)
        self.assertEqual(self.planner.state()["version"], "dev")

    def test_state_before_and_after_setup(self):
        fresh = tempfile.TemporaryDirectory()
        self.addCleanup(fresh.cleanup)
        state = service.Planner(fresh.name).state()
        self.assertFalse(state["configured"])
        self.assertFalse(state["has_data"])
        self.assertTrue(self.planner.state()["configured"])
        self.assertTrue(self.planner.state()["has_data"])

    def test_map_view_lists_active_and_available(self):
        view = self.planner.map_view("customs")
        self.assertEqual(self.ids(view["active"]), ["b"])
        self.assertEqual(view["active"][0]["source"], "log")
        self.assertEqual(sorted(self.ids(view["available"])), ["pack", "route1"])  # a derived done, c locked, high too high a level
        self.assertEqual(view["hidden"], {"done": 1, "locked": 1, "level": 1})
        self.assertEqual(self.ids(view["anywhere_available"]), ["anywhere"])
        self.assertTrue(view["log"]["found"])

    def test_every_map_view_syncs_new_log_events(self):
        self.assertEqual(self.ids(self.planner.map_view("customs")["active"]), ["b"])
        with open(self.push, "a", encoding="utf-8") as handle:
            handle.write(chat("2025-03-13 20:05:00.000", 10, "pack", "description", 200))
        self.assertEqual(self.ids(self.planner.map_view("customs")["active"]), ["b", "pack"])

    def test_reset_quests_after_a_prestige_forgets_old_events_and_marks(self):
        self.planner.set_override("pack", "done")
        self.planner.reset_quests()
        self.assertEqual(self.planner.coop_quests(), {})  # nothing is shared as started or done any more
        self.assertEqual(self.ids(self.planner.map_view("customs")["active"]), [])
        future = int(time.time()) + 1000  # a quest accepted after the reset counts again
        with open(self.push, "a", encoding="utf-8") as handle:
            handle.write(chat("2025-03-13 20:05:00.000", 10, "pack", "description", future))
        self.assertEqual(self.ids(self.planner.map_view("customs")["active"]), ["pack"])

    def test_override_wins_over_log_and_is_never_overwritten_by_sync(self):
        self.planner.set_override("b", "ready")
        with open(self.push, "a", encoding="utf-8") as handle:
            handle.write(chat("2025-03-13 20:05:00.000", 12, "b", "successMessageText", 300))
        row = self.planner.map_view("customs")["active"][0]
        self.assertEqual((row["id"], row["ready"], row["override"]), ("b", True, True))
        self.planner.set_override("b", "clear")
        self.assertEqual(self.ids(self.planner.map_view("customs")["active"]), [])  # now the log counts: handed in

    def test_newer_log_event_supersedes_override_without_touching_profile(self):
        def profile_text():
            with open(self.planner.profile_path, encoding="utf-8") as handle:
                return handle.read()

        self.planner.set_override("b", "ready")
        before = profile_text()
        future = int(time.time()) + 1000  # hand-in that happens after "objectives done" was marked
        with open(self.push, "a", encoding="utf-8") as handle:
            handle.write(chat("2025-03-13 20:05:00.000", 12, "b", "successMessageText", future))
        self.assertEqual(self.ids(self.planner.map_view("customs")["active"]), [])
        self.assertEqual(profile_text(), before)  # the override stays saved, the sync never changes it

    def test_quest_info_lists_the_objectives(self):
        info = self.planner.quest_info("a")
        self.assertEqual(info["name"], "Quest a")
        self.assertTrue(info["objectives"] and info["objectives"][0]["text"])
        self.assertIsNone(self.planner.quest_info("nope"))

    def test_predecessors_only_on_request_and_bulk_mark(self):
        view = self.planner.map_view("customs")
        self.assertNotIn("predecessors", view)
        info = self.planner.predecessors("c")
        self.assertEqual(self.ids(info["predecessors"]), ["a", "b"])
        self.planner.set_override("a", "active")  # an own override is left alone by the bulk mark
        self.assertEqual(self.planner.mark_predecessors("c"), 1)
        self.assertEqual(self.planner.predecessors("c")["bulk_marked"], 1)
        self.planner.unmark_predecessors("c")
        self.assertEqual(self.planner.predecessors("c")["bulk_marked"], 0)

    def test_quests_needing_story_progress_are_listed_as_probably_not_available(self):
        catalog = self.planner.catalog()
        catalog.tasks["pack"]["otherRequirements"] = ["dialogue"]
        view = self.planner.map_view("customs")
        self.assertNotIn("pack", self.ids(view["available"]))
        row = next(q for q in view["gated"] if q["id"] == "pack")
        self.assertEqual(row["gate"], "story or trader progress")
        self.assertIsNone(next(q for q in view["available"] if q["id"] == "route1")["gate"])

    def test_search_finds_quests_in_every_state_by_name_or_trader(self):
        self.planner.set_override("route1", "done")
        view = self.planner.map_view("customs")
        self.assertNotIn("route1", self.ids(view["active"] + view["available"]))  # hidden in the normal list ...
        found = self.planner.search("quest route1")
        self.assertEqual([q["id"] for q in found["results"]], ["route1"])  # ... but the search finds it
        self.assertEqual((found["results"][0]["category"], found["results"][0]["map"]), ("done", "Customs"))
        self.assertGreater(self.planner.search("PRAPOR")["total"], 1)  # trader name, any case
        self.assertEqual(self.planner.search("quest nonsense-xyz")["results"], [])

    def test_search_edge_cases(self):
        self.assertEqual(self.planner.search("")["results"], [])
        self.assertEqual(self.planner.search("   ")["total"], 0)
        everything = self.planner.search("quest", limit=2)
        self.assertEqual((len(everything["results"]), everything["total"] > 2), (2, True))

    def test_any_location_flag_moves_quest_to_the_free_list(self):
        before = self.planner.map_view("customs")
        self.assertIn("route1", self.ids(before["available"]))
        self.planner.set_anywhere("route1", True)
        after = self.planner.map_view("customs")
        self.assertNotIn("route1", self.ids(after["available"]))  # not listed twice
        row = next(q for q in after["anywhere_available"] if q["id"] == "route1")
        self.assertEqual(row["any_location"], "manual")
        auto = next(q for q in after["anywhere_available"] if q["id"] == "anywhere")
        self.assertEqual(auto["any_location"], "auto")  # tied to no map by the data itself
        self.planner.set_anywhere("route1", False)
        self.assertIn("route1", self.ids(self.planner.map_view("customs")["available"]))
        self.assertTrue(all(q["any_location"] is None for q in self.planner.map_view("customs")["available"]))

    def test_any_location_flag_keeps_objectives_that_name_other_maps(self):
        catalog = self.planner.catalog()
        other_objective = {**objective("findItem"), "id": "elsewhere", "maps": ["gz-high"], "items": ["i1"], "foundInRaid": True,
                           "description": "Find it on Ground Zero"}
        catalog.tasks["route1"]["objectives"].append(other_objective)
        catalog._groups["route1"] = catalog._task_groups(catalog.tasks["route1"])
        self.assertEqual(self.planner.route_view("customs", ["route1"])["unplaced"][-1]["text"], "Leave the map")  # other map hidden
        self.planner.set_anywhere("route1", True)
        texts = [g["text"] for g in self.planner.route_view("customs", ["route1"])["unplaced"]]
        self.assertIn("Find it on Ground Zero", texts)

    def test_mark_all_done_and_invalid_input(self):
        self.assertEqual(self.planner.set_overrides(["pack", "route1", "nope"], "done"), 2)  # unknown ids are ignored
        view = self.planner.map_view("customs")
        self.assertEqual(self.ids(view["available"]), [])
        self.assertEqual(view["hidden"]["done"], 3)  # a (inferred), pack and route1
        with self.assertRaises(ValueError):
            self.planner.set_overrides(["pack"], "kaputt")

    def test_unknown_quest_raises(self):
        with self.assertRaises(service.SetupError):
            self.planner.set_override("nope", "done")

    def test_plan_and_packing_list(self):
        plan = self.planner.plan("customs", ["pack", "anywhere", "nope"])
        self.assertEqual([q["id"] for q in plan["quests"]], ["pack", "anywhere"])
        self.assertEqual(plan["quests"][0]["needs"]["bring"][0]["count"], 2)
        self.assertEqual(plan["quests"][1]["needs"]["handin"][0]["label"], "Marker")
        self.assertEqual([(r["section"], r["count"]) for r in plan["packing"]], [("bring", 2)])  # trader hand-ins are not packed
        self.assertIsNone(self.planner.plan("gibtsnicht", []))

    def test_route_orders_nearest_first_and_projects_to_image(self):
        route = self.planner.route_view("customs", ["route1"])
        self.assertTrue(route["geo"]["available"])
        self.assertEqual(route["geo"]["image"], "/maps/customs.svg")
        near = route["stops"][0]
        self.assertEqual((near["text"], near["n"]), ("Place near", 1))  # without a spawn it starts far from the extract (gate at x=95)
        self.assertEqual((near["points"][0]["u"], near["points"][0]["v"]), (0.1, 0.5))

    def test_btr_objectives_are_listed_with_a_marker_but_not_in_the_route(self):
        catalog = self.planner.catalog()
        zone = lambda oid, x, z, text: {**objective("visit"), "id": oid, "description": text,
                                        "zones": [{"map": CUSTOMS, "position": {"x": x, "y": 0, "z": z}}]}
        base = catalog.tasks["route1"]
        # a BTR driver quest (the BTR drives around), and an objective of another trader that only mentions the BTR
        catalog.tasks["btrq"] = {**base, "id": "btrq", "trader": "btr", "taskRequirements": [], "objectives": [
            zone("depot", 50, 50, "Place depot"), {**objective("shoot"), "id": "kill", "description": "Eliminate Scavs"}]}
        catalog.tasks["btrmention"] = {**base, "id": "btrmention", "taskRequirements": [],
                                       "objectives": [zone("wheels", 30, 30, "Mark the spare BTR wheels")]}
        for task_id in ("btrq", "btrmention"):
            catalog._groups[task_id] = catalog.groups("route1")
        route =self.planner.route_view("customs", ["route1", "btrq", "btrmention"])
        self.assertEqual({s["quest"] for s in route["stops"]}, {"route1"})  # no BTR stop, no number, not in the line
        btr = {g["text"]: g for g in route["unplaced"] if g["btr"]}
        self.assertEqual(set(btr), {"Place depot", "Eliminate Scavs", "Mark the spare BTR wheels"})
        self.assertEqual((btr["Place depot"]["points"][0]["u"], btr["Place depot"]["points"][0]["v"]), (0.5, 0.5))  # marker position
        self.assertEqual(len(btr["Mark the spare BTR wheels"]["points"]), 1)  # also found by the word BTR
        self.assertEqual(btr["Eliminate Scavs"]["points"], [])  # nothing to mark, still listed
        self.assertTrue(all(not g["btr"] and g["points"] == [] for g in route["unplaced"] if g["quest"] == "route1"))
        self.assertEqual(route["length_m"], self.planner.route_view("customs", ["route1"])["length_m"])  # length ignores BTR

    def test_route_with_spawn_and_extract(self):
        areas = {a["label"]: a for a in self.planner.route_view("customs", ["route1"])["spawn_areas"]}
        self.assertEqual(areas["Left"]["count"], 2)
        route = self.planner.route_view("customs", ["route1"], spawn_key=areas["Left"]["key"], extract_id="e1")
        self.assertEqual([s["text"] for s in route["stops"]], ["Place near", "Place far"])
        self.assertEqual(route["extract"], "e1")
        self.assertGreater(route["length_m"], 80)

    def test_extract_list_conditions_and_required_extract(self):
        route = self.planner.route_view("customs", ["route1"])
        extracts = {e["label"]: e for e in route["extracts"]}
        self.assertNotIn("Scav hole", extracts)  # scav extracts cannot be chosen by PMCs
        self.assertEqual(extracts["Gate"]["required_by"], ["Quest route1"])
        self.assertEqual(route["extract"], "e1")  # exactly one required extract is suggested
        self.assertIn("Switch needed: Switch (white marker on the map)", extracts["Paid"]["conditions"])  # raw name
        self.assertTrue(any("Flare needed" in c for c in extracts["Flare exit"]["conditions"]))
        self.assertIn("Hand-in needed: 3× Marker", extracts["Paid"]["conditions"])
        self.assertEqual(len(extracts["Paid"]["switch_points"]), 1)
        self.assertEqual(extracts["Gate"]["conditions"], [])
        self.assertEqual(self.planner.route_view("customs", ["route1"], extract_id="")["extract"], None)  # bewusst keiner

    def test_goals_without_position_are_listed_without_marker(self):
        route = self.planner.route_view("customs", ["route1", "anywhere"])
        self.assertEqual([g["text"] for g in route["unplaced"]], ["Leave the map"])  # trader hand-in (giveItem without FiR) is not listed
        self.assertEqual(route["unplaced"][0]["quest_name"], "Quest route1")
        self.assertEqual({s["id"] for s in route["stops"]}, {"route1:far", "route1:near"})  # placed ones are not listed twice

    def test_map_variants_follow_level_and_hide_tutorial(self):
        catalog = self.planner.catalog()
        names = lambda: sorted(m["normalizedName"] for m in self.planner._variants(catalog, "ground-zero"))
        self.assertEqual(names(), ["ground-zero-21"])  # level 42: neither the variant up to level 20 nor the tutorial
        self.planner.setup({"pmc_level": 10, "faction": "USEC", "mode": "pve", "log_dir": self.logs})
        self.assertEqual(names(), ["ground-zero", "ground-zero-21"])

    def test_switch_on_every_extract_is_only_a_weak_hint(self):
        catalog = self.planner.catalog()
        for extract in catalog.maps[CUSTOMS]["extracts"]:
            extract["switches"] = ["s1"]  # like on Customs: the same switch on all extracts
        extracts = {e["label"]: e for e in self.planner.route_view("customs", ["route1"])["extracts"]}
        self.assertFalse(extracts["Gate"]["warn"])
        self.assertTrue(extracts["Gate"]["conditions"][0].startswith("Switch per data"))
        self.assertTrue(extracts["Paid"]["warn"])  # the payment stays a hard condition
        self.assertTrue(extracts["Flare exit"]["warn"])  # and so does the flare

    def test_real_switch_is_a_hard_condition(self):
        extracts = {e["label"]: e for e in self.planner.route_view("customs", ["route1"])["extracts"]}
        self.assertTrue(extracts["Paid"]["warn"])
        self.assertFalse(extracts["Gate"]["warn"])

    def test_manual_order_is_kept(self):
        order = ["route1:far", "route1:near"]
        route = self.planner.route_view("customs", ["route1"], order=order)
        self.assertEqual([s["id"] for s in route["stops"]], order)
        self.assertEqual([s["n"] for s in route["stops"]], [1, 2])

    def test_route_without_map_files(self):
        os.remove(os.path.join(self.root, "data", "maps", "maps.json"))
        self.assertEqual(self.planner.route_view("customs", ["route1"])["geo"], {"available": False})
        with self.assertRaises(service.SetupError):
            self.planner.export_html("customs", ["route1"])

    def test_export_writes_file_and_returns_html(self):
        filename, document = self.planner.export_html("customs", ["route1", "pack"], order=["route1:far", "route1:near"])
        self.assertTrue(os.path.isfile(os.path.join(self.root, "export", filename)))
        self.assertIn("Raid plan · Customs", document)
        self.assertLess(document.index("Place far"), document.index("Place near"))
        self.assertNotIn("<script", document)

    def test_missing_log_dir_degrades_gracefully(self):
        self.planner.setup({"pmc_level": 42, "faction": "BEAR", "mode": "pve", "log_dir": ""})
        planner = service.Planner(self.root)
        planner.log_dir = lambda: None
        view = planner.map_view("customs")
        self.assertFalse(view["log"]["found"])
        self.assertEqual(view["active"], [])


class PortFallback(Base):
    def test_busy_port_moves_to_the_next_free_one(self):
        blocker = socket.socket()
        self.addCleanup(blocker.close)
        blocker.bind(("127.0.0.1", 0))
        blocker.listen()
        busy = blocker.getsockname()[1]
        httpd = server.create_server(self.planner, busy)
        self.addCleanup(httpd.server_close)
        self.assertNotEqual(httpd.server_address[1], busy)
        self.assertEqual(httpd.server_address[0], "127.0.0.1")


class ServerTests(Base):
    def setUp(self):
        super().setUp()
        self.httpd = server.create_server(self.planner, 0)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def request(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        merged = {"Content-Type": "application/json", **(headers or {})}
        conn.request(method, path, json.dumps(body) if body is not None else None, merged)
        response = conn.getresponse()
        data = response.read()
        conn.close()
        return response.status, data

    def test_binds_only_to_loopback(self):
        self.assertEqual(self.httpd.server_address[0], "127.0.0.1")

    def test_api_roundtrip_and_static(self):
        status, data = self.request("GET", "/api/map/customs")
        self.assertEqual(status, 200)
        self.assertEqual([q["id"] for q in json.loads(data)["active"]], ["b"])
        status, data = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"Raid Planner", data)
        status, _ = self.request("POST", "/api/override", {"quest": "a", "state": "done"}, {"X-Planner": "1"})
        self.assertEqual(status, 200)

    def test_static_files_use_fixed_content_types(self):
        # Independent of the Windows registry, otherwise nosniff blocks the script on some PCs.
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        for path, expected in (("/app.js", "text/javascript"), ("/style.css", "text/css"), ("/", "text/html")):
            conn.request("GET", path)
            response = conn.getresponse()
            response.read()
            self.assertTrue(response.getheader("Content-Type").startswith(expected), path)
        conn.close()

    def test_map_images_route_and_export_endpoints(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        conn.request("GET", "/maps/customs.svg")
        response = conn.getresponse()
        body = response.read()
        self.assertEqual((response.status, response.getheader("Content-Type")), (200, "image/svg+xml"))
        self.assertIn(b"<svg", body)
        conn.close()
        for path in ("/maps/../maps.json", "/maps/..%2fmaps.json", "/maps/nope.svg", "/maps/maps.json"):
            self.assertEqual(self.request("GET", path)[0], 404, path)
        headers = {"X-Planner": "1"}
        status, data = self.request("POST", "/api/route", {"map": "customs", "quests": ["route1"], "spawn": None, "extract": None}, headers)
        self.assertEqual((status, len(json.loads(data)["stops"])), (200, 2))
        status, data = self.request("POST", "/api/export", {"map": "customs", "quests": ["route1"]}, headers)
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(data)["filename"].endswith(".html"))
        self.assertEqual(self.request("POST", "/api/route", {"map": "gibtsnicht", "quests": []}, headers)[0], 404)
        self.assertEqual(self.request("POST", "/api/route", {"map": "customs", "quests": ["route1"]})[0], 403)  # without the header

    def test_search_endpoint(self):
        status, data = self.request("POST", "/api/search", {"q": "quest route1"}, {"X-Planner": "1"})
        self.assertEqual((status, json.loads(data)["results"][0]["id"]), (200, "route1"))
        status, _ = self.request("POST", "/api/search", {"q": "x"}, {})
        self.assertEqual(status, 403)  # needs the header like every POST

    def test_wiki_endpoint_returns_images_or_a_readable_error(self):
        catalog = self.planner.catalog()
        catalog.tasks["a"]["wikiLink"] = "https://escapefromtarkov.fandom.com/wiki/Some_Quest"
        images = [{"label": "Some Quest Map", "url": "https://static.wikia.nocookie.net/x/a.png", "full": "https://static.wikia.nocookie.net/x/a.png"}]
        with mock.patch.object(service.wiki, "images", return_value=images) as lookup:
            status, data = self.request("POST", "/api/wiki", {"quest": "a"}, {"X-Planner": "1"})
        self.assertEqual((status, json.loads(data)["images"]), (200, images))
        lookup.assert_called_once_with("Some_Quest")
        catalog.tasks["b"]["wikiLink"] = "https://evil.example/wiki/X"  # only the Tarkov wiki is asked
        status, data = self.request("POST", "/api/wiki", {"quest": "b"}, {"X-Planner": "1"})
        self.assertEqual(status, 400)
        self.assertIn("no wiki page", json.loads(data)["error"])
        with mock.patch.object(service.wiki, "images", side_effect=service.wiki.WikiError("The wiki is down.")):
            status, data = self.request("POST", "/api/wiki", {"quest": "a"}, {"X-Planner": "1"})
        self.assertEqual((status, json.loads(data)["error"]), (400, "The wiki is down."))

    def test_plan_quests_carry_trader_and_wiki_link_for_the_route_mode(self):
        self.planner.catalog().tasks["a"]["wikiLink"] = "https://escapefromtarkov.fandom.com/wiki/A"
        quest = self.planner.plan("customs", ["a"])["quests"][0]
        self.assertEqual((quest["trader"], quest["wiki"]), ("Prapor", "https://escapefromtarkov.fandom.com/wiki/A"))

    def test_update_failure_reaches_the_browser_as_a_readable_message(self):
        headers = {"X-Planner": "1"}
        error = service.net.DownloadError("json.tarkov.dev answered HTTP 502 Bad Gateway. Try again in a minute.")
        with mock.patch.object(service.tarkovdata, "update", side_effect=error):
            status, data = self.request("POST", "/api/update-data", {}, headers)
        self.assertEqual(status, 400)
        self.assertIn("502 Bad Gateway", json.loads(data)["error"])

    def test_anywhere_and_override_many_endpoints(self):
        headers = {"X-Planner": "1"}
        self.assertEqual(self.request("POST", "/api/anywhere", {"quest": "route1", "value": True}, headers)[0], 200)
        status, data = self.request("GET", "/api/map/customs")
        self.assertEqual([q["id"] for q in json.loads(data)["anywhere_available"] if q["any_location"] == "manual"], ["route1"])
        status, data = self.request("POST", "/api/override-many", {"quests": ["pack"], "state": "done"}, headers)
        self.assertEqual((status, json.loads(data)["marked"]), (200, 1))
        self.assertEqual(self.request("POST", "/api/override-many", {"quests": ["pack"], "state": "kaputt"}, headers)[0], 400)
        self.assertEqual(self.request("POST", "/api/anywhere", {"quest": "nope", "value": True}, headers)[0], 400)
        self.assertEqual(self.request("POST", "/api/anywhere", {"quest": "route1", "value": True})[0], 403)  # no header

    def test_foreign_host_is_rejected(self):
        status, _ = self.request("GET", "/api/state", headers={"Host": "evil.example.com"})
        self.assertEqual(status, 403)

    def test_post_needs_header_and_local_origin(self):
        body = {"quest": "a", "state": "done"}
        self.assertEqual(self.request("POST", "/api/override", body)[0], 403)
        self.assertEqual(self.request("POST", "/api/override", body, {"X-Planner": "1", "Origin": "https://evil.example.com"})[0], 403)
        self.assertEqual(self.request("POST", "/api/override", body, {"X-Planner": "1", "Origin": "http://localhost:1234"})[0], 200)

    def test_path_traversal_is_blocked(self):
        for path in ("/../server.py", "/..%2fserver.py", "/%2e%2e/server.py", "/..\\server.py"):
            self.assertEqual(self.request("GET", path)[0], 404, path)

    def test_bad_input_gives_clean_errors(self):
        status, data = self.request("POST", "/api/setup", {"pmc_level": "abc", "faction": "USEC"}, {"X-Planner": "1"})
        self.assertEqual(status, 400)
        self.assertIn("PMC level", json.loads(data)["error"])
        self.assertEqual(self.request("POST", "/api/override", {"quest": "nope", "state": "done"}, {"X-Planner": "1"})[0], 400)
        self.assertEqual(self.request("GET", "/api/map/gibtsnicht")[0], 404)

    def test_responses_contain_no_account_data(self):
        with open(self.push, "a", encoding="utf-8") as handle:
            handle.write('2025-03-13 20:06:00.000|1.3.5.1.49322|Info|push-notifications|Got notification | GroupMatchInviteSend\n'
                         '{ "type": "groupMatchInviteSend", "from": 99999999, "aid": 99999999 }\n')
        text = "".join(self.request("GET", p)[1].decode() for p in ("/api/state", "/api/map/customs"))
        self.assertNotIn("99999999", text)


if __name__ == "__main__":
    unittest.main()
