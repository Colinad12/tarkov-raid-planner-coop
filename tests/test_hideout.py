import http.client
import json
import os
import sys
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import server  # noqa: E402
from app import hideout, profile, quests, service, tarkovdata  # noqa: E402
from test_quests import BuildCache  # noqa: E402
from test_service import Base, make_cache  # noqa: E402


def raw_station(station_id, name, levels):
    return {"id": station_id, "name": name, "normalizedName": name, "areaType": 1, "levels": levels}


def raw_level(number, items=(), stations=(), traders=(), skills=(), seconds=3600):
    return {"id": f"l{number}", "level": number, "constructionTime": seconds,
            "itemRequirements": [{"id": "r", "item": i, "count": c, "attributes": {"foundInRaid": fir}} for i, c, fir in items],
            "stationLevelRequirements": [{"id": "s", "station": s, "level": n} for s, n in stations],
            "traderRequirements": [{"id": "t", "requirementType": "level", "compareMethod": ">=", "value": n, "trader": t} for t, n in traders],
            "skillRequirements": [{"id": "k", "skill": s, "level": n} for s, n in skills]}


# Generator needs 2 FiR items for level 1 and an item for level 2; Workbench level 1 needs Generator 1 and a trader level.
HIDEOUT_RAW = {
    "gen": raw_station("gen", "hideout_area_gen_name", [
        raw_level(1, items=[("i1", 2, True), ("i2", 1000, False)], seconds=100),
        raw_level(2, items=[("i1", 3, False), ("i2", 500, False)], skills=[("HideoutManagement", 5)], seconds=200)]),
    "wb": raw_station("wb", "hideout_area_wb_name", [
        raw_level(1, items=[("i1", 4, True)], stations=[("gen", 1)], traders=[("tr", 2)], seconds=50)]),
}


def catalog_with_hideout():
    cache = make_cache()
    cache["items"].update({"i1": {"name": "Bolts", "short": "", "quest": False}, "i2": {"name": "Roubles", "short": "", "quest": False}})
    cache["hideout"] = tarkovdata.build_cache(_raw_with_hideout(), "pve", "en")["hideout"]
    return quests.Catalog(cache)


def _raw_with_hideout():
    raw = BuildCache().raw()
    raw["items"]["items"].update({"i1": {"id": "i1", "name": "i1 Name", "shortName": "i1 Short"}, "i2": {"id": "i2", "name": "i2 Name", "shortName": "x"}})
    raw["items_en"].update({"i1 Name": "Bolts", "i2 Name": "Roubles"})
    raw["hideout"] = HIDEOUT_RAW
    raw["hideout_en"] = {"hideout_area_gen_name": "Generator", "hideout_area_wb_name": "Workbench"}
    return raw


class BuildTests(unittest.TestCase):
    def test_stations_are_slimmed_and_translated(self):
        cache = tarkovdata.build_cache(_raw_with_hideout(), "pve", "en")
        gen = cache["hideout"]["gen"]
        self.assertEqual(gen["name"], "Generator")
        self.assertEqual([lv["level"] for lv in gen["levels"]], [1, 2])
        self.assertEqual(gen["levels"][0]["items"], [{"item": "i1", "count": 2, "fir": True}, {"item": "i2", "count": 1000, "fir": False}])
        self.assertEqual(gen["levels"][1]["skills"], [{"skill": "HideoutManagement", "level": 5}])
        wb = cache["hideout"]["wb"]["levels"][0]
        self.assertEqual((wb["stations"], wb["traders"], wb["time"]), ([{"station": "gen", "level": 1}], [{"trader": "tr", "level": 2}], 50))
        self.assertIn("i1", cache["items"])  # the items of the upgrades are in the cache with their names
        self.assertEqual(cache["items"]["i1"]["name"], "Bolts")

    def test_missing_hideout_file_gives_an_empty_dict(self):
        self.assertEqual(tarkovdata.build_cache(BuildCache().raw(), "pve", "en")["hideout"], {})

    def test_hideout_files_are_downloaded_with_translations(self):
        asked = []
        original = tarkovdata.fetch
        tarkovdata.fetch = lambda path: (asked.append(path) or {}, None)
        try:
            tarkovdata.fetch_all("pve", "de", progress=lambda _: None)
        finally:
            tarkovdata.fetch = original
        self.assertTrue({"/pve/hideout", "/pve/hideout_de", "/pve/hideout_en"} <= set(asked))

    def test_old_cache_without_hideout_still_loads(self):
        cache = make_cache()
        self.assertEqual(quests.Catalog(cache).hideout, {})


class LogicTests(unittest.TestCase):
    def setUp(self):
        self.cat = catalog_with_hideout()

    def test_levels_are_clamped_and_broken_values_count_as_zero(self):
        self.assertEqual(hideout.current(self.cat.hideout, {"gen": 99, "wb": -4}), {"gen": 2, "wb": 0})
        self.assertEqual(hideout.current(self.cat.hideout, {"gen": "x", "wb": None}), {"gen": 0, "wb": 0})
        self.assertEqual(hideout.current(self.cat.hideout, None), {"gen": 0, "wb": 0})

    def test_view_shows_the_next_level_of_every_station(self):
        stations = {s["id"]: s for s in hideout.view(self.cat, {"gen": 1})["stations"]}
        gen, wb = stations["gen"], stations["wb"]
        self.assertEqual((gen["level"], gen["max"], gen["next"]["level"]), (1, 2, 2))
        self.assertEqual([(i["name"], i["count"], i["fir"]) for i in gen["next"]["items"]], [("Bolts", 3, False), ("Roubles", 500, False)])  # found in raid first, then by name
        self.assertEqual(gen["next"]["skills"], [{"name": "Hideout Management", "level": 5}])
        self.assertEqual(wb["next"]["stations"], [{"name": "Generator", "level": 1, "met": True}])
        self.assertEqual(wb["next"]["traders"], [{"name": "Prapor", "level": 2}])

    def test_view_without_the_prerequisite_marks_it_unmet(self):
        wb = next(s for s in hideout.view(self.cat, {})["stations"] if s["id"] == "wb")
        self.assertEqual(wb["next"]["stations"][0]["met"], False)

    def test_a_station_is_blocked_while_another_one_must_be_built_first(self):
        by_id = lambda saved: {s["id"]: s for s in hideout.view(self.cat, saved)["stations"]}  # noqa: E731
        self.assertEqual((by_id({})["wb"]["blocked"], by_id({})["gen"]["blocked"]), (True, False))
        self.assertFalse(by_id({"gen": 1})["wb"]["blocked"])
        self.assertFalse(by_id({"gen": 2})["gen"]["blocked"])  # finished: nothing to wait for

    def test_next_plan_only_looks_one_level_ahead(self):
        plan = hideout.plan_next(self.cat, {}, ["gen"])
        self.assertEqual(plan["upgrades"], [{"id": "gen", "name": "Generator", "from": 0, "to": 1, "time": 100}])
        self.assertEqual([(r["name"], r["count"]) for r in plan["find"]], [("Bolts", 2)])
        self.assertEqual([(r["name"], r["count"]) for r in plan["other"]], [("Roubles", 1000)])  # nothing of level 2
        later = hideout.plan_next(self.cat, {"gen": 1}, ["gen"])
        self.assertEqual((later["upgrades"][0]["from"], later["upgrades"][0]["to"]), (1, 2))

    def test_next_plan_adds_up_several_stations_and_skips_finished_or_unknown_ones(self):
        plan = hideout.plan_next(self.cat, {"gen": 2}, ["gen", "wb", "nope", 5, None])
        self.assertEqual([u["id"] for u in plan["upgrades"]], ["wb"])  # the generator is at its maximum
        both = hideout.plan_next(self.cat, {}, ["gen", "wb"])
        self.assertEqual([(r["name"], r["count"]) for r in both["find"]], [("Bolts", 6)])
        self.assertEqual(both["stations"][0]["status"], "plan")  # the workbench waits for the generator, which is in the list
        self.assertEqual(hideout.plan_next(self.cat, {}, "gen")["upgrades"], [])  # not a list

    def test_finished_station_has_no_next_level_and_rows_are_sorted_by_name(self):
        view = hideout.view(self.cat, {"gen": 2})
        self.assertEqual([s["name"] for s in view["stations"]], ["Generator", "Workbench"])
        self.assertIsNone(view["stations"][0]["next"])

    def test_plan_sums_levels_and_splits_found_in_raid(self):
        plan = hideout.plan(self.cat, {}, {"gen": 2})
        self.assertEqual([(r["name"], r["count"]) for r in plan["find"]], [("Bolts", 2)])
        self.assertEqual([(r["name"], r["count"]) for r in plan["other"]], [("Bolts", 3), ("Roubles", 1500)])  # same item, other origin: separate rows
        self.assertEqual(plan["upgrades"], [{"id": "gen", "name": "Generator", "from": 0, "to": 2, "time": 300}])
        self.assertEqual(plan["time"], 300)

    def test_plan_starts_after_the_current_level(self):
        plan = hideout.plan(self.cat, {"gen": 1}, {"gen": 2})
        self.assertEqual(plan["find"], [])
        self.assertEqual([(r["name"], r["count"]) for r in plan["other"]], [("Bolts", 3), ("Roubles", 500)])
        self.assertEqual(plan["upgrades"][0]["from"], 1)

    def test_prerequisites_are_in_plan_missing_or_met(self):
        missing = hideout.plan(self.cat, {}, {"wb": 1})
        self.assertEqual(missing["stations"], [{"name": "Generator", "level": 1, "status": "missing", "for": ["Workbench"]}])
        inside = hideout.plan(self.cat, {}, {"wb": 1, "gen": 1})
        self.assertEqual(inside["stations"], [{"name": "Generator", "level": 1, "status": "plan", "for": ["Workbench"]}])
        met = hideout.plan(self.cat, {"gen": 1}, {"wb": 1})
        self.assertEqual(met["stations"], [])
        self.assertEqual(met["traders"], [{"name": "Prapor", "level": 2, "for": ["Workbench"]}])  # only listed, not checked

    def test_skills_are_listed_with_the_station_they_are_for(self):
        plan = hideout.plan(self.cat, {}, {"gen": 2})
        self.assertEqual(plan["skills"], [{"name": "Hideout Management", "level": 5, "for": ["Generator"]}])

    def test_invalid_targets_are_ignored(self):
        for targets in (None, {}, {"nope": 3}, {"gen": 0}, {"gen": "x"}, {"gen": None}):
            plan = hideout.plan(self.cat, {}, targets)
            self.assertEqual((plan["upgrades"], plan["find"], plan["other"]), ([], [], []), repr(targets))
        self.assertEqual(hideout.plan(self.cat, {"gen": 2}, {"gen": 2})["upgrades"], [])  # already there
        self.assertEqual(hideout.plan(self.cat, {}, {"gen": 99})["upgrades"][0]["to"], 2)  # capped at the top level


class ProfileTests(unittest.TestCase):
    def test_levels_are_stored_and_zero_removes_the_entry(self):
        data = profile.load("/does/not/exist.json")
        self.assertEqual(data["hideout"], {})
        profile.set_hideout_level(data, "gen", 2)
        self.assertEqual(data["hideout"], {"gen": 2})
        profile.set_hideout_level(data, "gen", 0)
        self.assertEqual(data["hideout"], {})

    def test_an_old_profile_file_gets_the_new_section(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "profile.json")
            with open(path, "w", encoding="utf-8") as handle:
                json.dump({"overrides": {"q": {"state": "done"}}}, handle)
            data = profile.load(path)
        self.assertEqual((data["hideout"], data["anywhere"]), ({}, {}))
        self.assertIn("q", data["overrides"])


class HideoutServiceBase(Base):
    def setUp(self):
        super().setUp()
        path = os.path.join(self.root, "data", "cache.json")
        with open(path, encoding="utf-8") as handle:
            cache = json.load(handle)
        cache["items"].update({"i1": {"name": "Bolts", "short": "", "quest": False}, "i2": {"name": "Roubles", "short": "", "quest": False}})
        cache["hideout"] = tarkovdata.build_cache(_raw_with_hideout(), "pve", "en")["hideout"]
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(cache, handle)
        self.planner = service.Planner(self.root)
        self.planner.setup({"pmc_level": 42, "faction": "BEAR", "mode": "pve", "log_dir": self.logs})


class HideoutServiceTests(HideoutServiceBase):
    def test_level_is_saved_in_the_profile_and_changes_the_view(self):
        self.planner.set_hideout_level("gen", 1)
        with open(self.planner.profile_path, encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["hideout"], {"gen": 1})
        gen = next(s for s in self.planner.hideout_view()["stations"] if s["id"] == "gen")
        self.assertEqual((gen["level"], gen["next"]["level"]), (1, 2))

    def test_level_is_clamped_and_bad_input_is_refused(self):
        self.planner.set_hideout_level("gen", 50)
        self.assertEqual(profile.load(self.planner.profile_path)["hideout"], {"gen": 2})
        self.planner.set_hideout_level("gen", -3)
        self.assertEqual(profile.load(self.planner.profile_path)["hideout"], {})
        for station, level in (("nope", 1), ("gen", "x"), (None, 1), ("gen", None)):
            with self.assertRaises(service.SetupError):
                self.planner.set_hideout_level(station, level)

    def test_marks_survive_and_do_not_touch_quest_overrides(self):
        self.planner.set_override("a", "done")
        self.planner.set_hideout_level("gen", 1)
        self.planner.set_override("b", "active")
        data = profile.load(self.planner.profile_path)
        self.assertEqual((sorted(data["overrides"]), data["hideout"]), (["a", "b"], {"gen": 1}))

    def test_state_says_whether_the_data_has_a_hideout(self):
        self.assertTrue(self.planner.state()["has_hideout"])
        self.assertTrue(self.planner.hideout_view()["available"])

    def test_plan_uses_the_saved_levels(self):
        self.planner.set_hideout_level("gen", 1)
        plan = self.planner.hideout_plan({"gen": 2})
        self.assertEqual(plan["upgrades"][0]["from"], 1)
        self.assertEqual(self.planner.hideout_plan("garbage")["upgrades"], [])
        nxt = self.planner.hideout_plan(next_ids=["gen"])
        self.assertEqual((nxt["upgrades"][0]["from"], nxt["upgrades"][0]["to"]), (1, 2))


class WithoutHideoutDataTests(Base):
    def test_old_cache_asks_for_an_update(self):
        self.assertFalse(self.planner.state()["has_hideout"])
        self.assertEqual(self.planner.hideout_view(), {"available": False, "stations": []})
        self.assertIsNone(self.planner.hideout_plan({"gen": 1}))
        with self.assertRaises(service.SetupError):
            self.planner.set_hideout_level("gen", 1)


class HideoutServerTests(HideoutServiceBase):
    def setUp(self):
        super().setUp()
        self.httpd = server.create_server(self.planner, 0)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def request(self, method, path, body=None, csrf=True):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        headers = {"Content-Type": "application/json", **({"X-Planner": "1"} if csrf else {})}
        conn.request(method, path, json.dumps(body) if body is not None else None, headers)
        response = conn.getresponse()
        data = response.read()
        conn.close()
        return response.status, json.loads(data)

    def test_roundtrip(self):
        status, view = self.request("GET", "/api/hideout")
        self.assertEqual((status, [s["level"] for s in view["stations"]]), (200, [0, 0]))
        status, view = self.request("POST", "/api/hideout/level", {"station": "gen", "level": 2})
        self.assertEqual((status, view["stations"][0]["level"]), (200, 2))
        status, plan = self.request("POST", "/api/hideout/plan", {"targets": {"wb": 1}})
        self.assertEqual(status, 200)
        self.assertEqual(plan["upgrades"][0]["name"], "Workbench")
        self.assertEqual(plan["stations"], [])  # the generator is built
        status, plan = self.request("POST", "/api/hideout/plan", {"next": ["gen"]})
        self.assertEqual((status, plan["upgrades"]), (200, []))  # the generator is at its maximum now
        self.request("POST", "/api/hideout/level", {"station": "gen", "level": 0})
        status, plan = self.request("POST", "/api/hideout/plan", {"next": ["gen"]})
        self.assertEqual((status, plan["upgrades"][0]["to"]), (200, 1))

    def test_errors_and_csrf(self):
        self.assertEqual(self.request("POST", "/api/hideout/level", {"station": "gen", "level": 1}, csrf=False)[0], 403)
        self.assertEqual(self.request("POST", "/api/hideout/level", {"station": "nope", "level": 1})[0], 400)
        self.assertEqual(self.request("POST", "/api/hideout/plan", {"targets": "x"})[0], 200)


if __name__ == "__main__":
    unittest.main()
