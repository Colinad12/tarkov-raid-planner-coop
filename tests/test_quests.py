import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import needs, profile, quests, tarkovdata  # noqa: E402

CUSTOMS, GZ, GZ21, FACTORY = "m-customs", "m-gz", "m-gz21", "m-factory"


def task(tid, reqs=(), objectives=(), **extra):
    base = {"id": tid, "name": tid, "trader": "t1", "minPlayerLevel": 1, "taskRequirements": [
        {"task": r, "status": s} for r, s in reqs], "objectives": list(objectives), "failOn": []}
    base.update(extra)
    return base


def obj(kind, maps=(), **extra):
    return {"id": f"o-{kind}", "type": kind, "description": f"{kind} text", "maps": list(maps), **extra}


def catalog(tasks):
    maps = {m: {"id": m, "normalizedName": n, "name": n.title()} for m, n in
            ((CUSTOMS, "customs"), (GZ, "ground-zero"), (GZ21, "ground-zero-21"), (FACTORY, "factory"))}
    items = {"i1": {"name": "Marker"}, "i2": {"name": "Key"}, "i3": {"name": "File"}}
    return quests.Catalog({"tasks": {t["id"]: t for t in tasks}, "maps": maps, "items": items, "traders": {}})


def run(cat, log=None, overrides=None, **kwargs):
    log = {q: {"status": s} for q, s in (log or {}).items()}
    states = quests.infer(cat, quests.known_states(log, overrides or {}))
    return states, quests.classify(cat, states, **kwargs)


class Inference(unittest.TestCase):
    def test_active_quest_implies_predecessors_done_recursively(self):
        cat = catalog([task("a"), task("b", [("a", ["complete"])]), task("c", [("b", ["complete"])])])
        states, info = run(cat, {"c": "started"})
        self.assertEqual(states["b"], ("done", "inferred"))
        self.assertEqual(states["a"], ("done", "inferred"))
        self.assertEqual(info["c"]["category"], "active")
        self.assertEqual(info["a"]["category"], "done")

    def test_active_requirement_means_at_least_started(self):
        cat = catalog([task("a"), task("b", [("a", ["active"])]), task("z")])
        states, info = run(cat, {"b": "started"})
        self.assertEqual(states["a"], ("started_min", "inferred"))
        self.assertEqual(info["a"]["category"], "active")

    def test_complete_or_failed_requirement_is_closed_not_available(self):
        cat = catalog([task("a"), task("b", [("a", ["complete", "failed"])])])
        states, info = run(cat, {"b": "started"})
        self.assertEqual(states["a"], ("closed", "inferred"))
        self.assertEqual(info["a"]["category"], "done")

    def test_failed_only_requirement(self):
        cat = catalog([task("a"), task("b", [("a", ["failed"])])])
        states, _ = run(cat, {"b": "started"})
        self.assertEqual(states["a"], ("failed", "inferred"))

    def test_log_event_is_never_replaced_by_inference(self):
        cat = catalog([task("a"), task("b", [("a", ["complete"])])])
        states, _ = run(cat, {"a": "started", "b": "started"})
        self.assertEqual(states["a"], ("active", "log"))

    def test_override_beats_log(self):
        cat = catalog([task("a")])
        states, info = run(cat, {"a": "started"}, {"a": {"state": "done", "via": None}})
        self.assertEqual(states["a"], ("done", "override"))
        self.assertEqual(info["a"]["category"], "done")

    def test_newer_log_event_replaces_override_older_does_not(self):
        cat = catalog([task("a")])
        override = {"a": {"state": "ready", "via": None, "ts": 1000}}
        log_older = {"a": {"status": "done", "dt": 900}}
        log_newer = {"a": {"status": "done", "dt": 1100}}
        self.assertEqual(quests.known_states(log_older, override)["a"], ("ready", "override"))
        self.assertEqual(quests.known_states(log_newer, override)["a"], ("done", "log"))
        self.assertEqual(quests.known_states(log_newer, {"a": {"state": "ready", "via": None}})["a"], ("ready", "override"))

    def test_stronger_inference_wins(self):
        cat = catalog([task("a"), task("b", [("a", ["active"])]), task("c", [("a", ["complete"])])])
        states, _ = run(cat, {"b": "started", "c": "started"})
        self.assertEqual(states["a"][0], "done")


class Availability(unittest.TestCase):
    def test_available_locked_level_faction_blocked(self):
        cat = catalog([
            task("root"), task("child", [("root", ["complete"])]),
            task("high", minPlayerLevel=20), task("usec", factionName="USEC"),
            task("excl", failOn=[{"task": "root", "status": ["complete"]}]),
        ])
        _, info = run(cat, {}, level=5, faction="BEAR")
        self.assertEqual(info["root"]["category"], "available")
        self.assertEqual(info["child"]["category"], "locked")
        self.assertEqual(info["high"]["category"], "level")
        self.assertEqual(info["usec"]["category"], "other_faction")
        _, done = run(cat, {"root": "done"}, level=5, faction="BEAR")
        self.assertEqual(done["child"]["category"], "available")
        self.assertEqual(done["excl"]["category"], "blocked")

    def test_ready_counts_as_active_but_is_flagged(self):
        cat = catalog([task("a"), task("b", [("a", ["active"])])])
        states, info = run(cat, {}, {"a": {"state": "ready", "via": None}})
        self.assertEqual((info["a"]["category"], info["a"]["ready"]), ("active", True))
        self.assertEqual(info["b"]["category"], "available")  # an "active" requirement is met by "ready"

    def test_ready_still_implies_predecessors_done(self):
        cat = catalog([task("a"), task("b", [("a", ["complete"])])])
        states, _ = run(cat, {}, {"b": {"state": "ready", "via": None}})
        self.assertEqual(states["a"], ("done", "inferred"))

    def test_unknown_level_does_not_filter(self):
        cat = catalog([task("high", minPlayerLevel=40)])
        _, info = run(cat, {})
        self.assertEqual(info["high"]["category"], "available")

    def test_trader_requirements_make_a_quest_gated_with_a_hint(self):
        # The log cannot show loyalty levels, so such a quest must not be offered as "available".
        cat = catalog([task("t", traderRequirements=[{"trader": "t1", "value": 3}])])
        _, info = run(cat, {})
        self.assertEqual((info["t"]["category"], info["t"]["gate"]), ("gated", "trader loyalty level"))
        self.assertTrue(info["t"]["trader_hint"])

    def test_story_or_trader_progress_makes_a_quest_gated(self):
        cat = catalog([task("s", otherRequirements=["globalVariable"])])
        _, info = run(cat, {})
        self.assertEqual((info["s"]["category"], info["s"]["gate"]), ("gated", "story or trader progress"))

    def test_gated_quest_that_the_log_shows_as_accepted_is_active(self):
        cat = catalog([task("s", otherRequirements=["globalVariable"], traderRequirements=[{"trader": "t1", "value": 3}])])
        _, info = run(cat, {"s": "started"})
        self.assertEqual(info["s"]["category"], "active")

    def test_level_wins_over_gating(self):
        cat = catalog([task("s", minPlayerLevel=50, otherRequirements=["dialogue"])])
        _, info = run(cat, {}, level=10)
        self.assertEqual(info["s"]["category"], "level")


class MapAssignment(unittest.TestCase):
    def test_variants_share_one_group(self):
        cat = catalog([task("a", map=GZ21), task("b", map=CUSTOMS)])
        self.assertEqual([t["id"] for t in cat.tasks_on("ground-zero")], ["a"])
        self.assertEqual([k for k, _ in cat.map_choices()], ["customs", "ground-zero"])

    def test_quest_location_decides_not_the_objectives(self):
        # Like in the game's quest list: a quest sits under its location, whatever maps its objectives name.
        cat = catalog([task("a", map=CUSTOMS, objectives=[obj("visit", [FACTORY])]),
                       task("b", map=None, objectives=[obj("visit", [CUSTOMS])])])
        self.assertEqual([t["id"] for t in cat.tasks_on("customs")], ["a"])
        self.assertEqual(cat.tasks_on("factory"), [])
        self.assertEqual([t["id"] for t in cat.tasks_anywhere()], ["b"])

    def test_unknown_location_counts_as_any_location(self):
        cat = catalog([task("c", map="m-not-in-the-data")])
        self.assertEqual([t["id"] for t in cat.tasks_anywhere()], ["c"])

    def test_predecessors_are_recursive(self):
        cat = catalog([task("a"), task("b", [("a", ["complete"])]), task("c", [("b", ["complete"])])])
        self.assertEqual(cat.predecessors("c"), {"a", "b"})


class Overrides(unittest.TestCase):
    def test_bulk_mark_and_undo(self):
        cat = catalog([task("a"), task("b", [("a", ["complete"])]), task("c", [("b", ["complete"])])])
        data = {"overrides": {}}
        profile.set_override(data, "a", "active")
        self.assertEqual(profile.mark_predecessors_done(data, cat, "c"), ["b"])  # a already has an override of its own
        self.assertEqual(data["overrides"]["b"]["via"], "c")
        profile.clear_bulk(data, "c")
        self.assertEqual(set(data["overrides"]), {"a"})

    def test_anywhere_flag_roundtrip_and_default(self):
        data = {"overrides": {}}
        profile.set_anywhere(data, "q1", True)
        self.assertEqual(data["anywhere"], {"q1": True})
        profile.set_anywhere(data, "q1", False)
        self.assertEqual(data["anywhere"], {})
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "profile.json")
            with open(path, "w", encoding="utf-8") as handle:
                json.dump({"overrides": {}}, handle)  # old profile files have no "anywhere" key
            self.assertEqual(profile.load(path)["anywhere"], {})

    def test_invalid_state_rejected(self):
        with self.assertRaises(ValueError):
            profile.set_override({"overrides": {}}, "a", "kaputt")


class Needs(unittest.TestCase):
    def setUp(self):
        self.cat = catalog([
            task("q1", objectives=[obj("plantItem", [CUSTOMS], items=["i1"], count=2), obj("findItem", [CUSTOMS], items=["i3", "i2"], count=3, foundInRaid=True)],
                 neededKeys=[{"map": CUSTOMS, "keys": ["i2"]}]),
            task("q2", objectives=[obj("plantItem", [CUSTOMS], items=["i1"], count=1), obj("findItem", [CUSTOMS], items=["i3", "i2"], count=1, foundInRaid=True),
                                   obj("visit", [FACTORY])]),
        ])

    def test_sections(self):
        n = needs.needs_for_task(self.cat, self.cat.tasks["q1"], "customs")
        self.assertEqual([x["alts"] for x in n["keys"]], [["i2"]])
        self.assertEqual(n["bring"][0]["count"], 2)
        self.assertTrue(n["find"][0]["fir"])

    def test_other_map_objectives_are_ignored(self):
        n = needs.needs_for_task(self.cat, self.cat.tasks["q2"], "factory")
        self.assertEqual((n["bring"], n["find"]), ([], []))

    def test_packing_list_merges_alternative_sets(self):
        plan = {q: needs.needs_for_task(self.cat, self.cat.tasks[q], "customs") for q in ("q1", "q2")}
        rows = {(r["section"], tuple(r["alts"])): r for r in needs.packing_list(self.cat, plan)}
        self.assertEqual(rows[("find", ("i2", "i3"))]["count"], 4)  # sum: every quest needs its own items
        self.assertEqual(rows[("bring", ("i1",))]["count"], 3)      # sum: planted items are used up, 2 for q1 and 1 for q2
        self.assertEqual(rows[("bring", ("i1",))]["quests"], ["q1", "q2"])
        self.assertEqual(rows[("keys", ("i2",))]["count"], 1)       # a key is not used up

    def test_several_objectives_of_one_quest_add_up(self):
        # "The Walls Have Eyes": three objectives, each plants one WI-FI Camera -> three cameras go on the packing list
        cat = catalog([task("walls", objectives=[obj("plantItem", [CUSTOMS], items=["i1"], count=1) for _ in range(3)])])
        n = needs.needs_for_task(cat, cat.tasks["walls"], "customs")
        self.assertEqual([x["count"] for x in n["bring"]], [1, 1, 1])  # the quest card lists each objective
        rows = needs.packing_list(cat, {"walls": n})
        self.assertEqual([(r["section"], r["count"]) for r in rows], [("bring", 3)])

    def test_markers_and_keys_are_not_used_up(self):
        cat = catalog([
            task("m1", objectives=[obj("mark", [CUSTOMS], markerItem="i1"), obj("mark", [CUSTOMS], markerItem="i1")]),
            task("m2", objectives=[obj("mark", [CUSTOMS], markerItem="i1")]),
            task("k1", objectives=[obj("visit", [CUSTOMS], requiredKeys=[["i2"]]), obj("visit", [CUSTOMS], requiredKeys=[["i2"]])]),
        ])
        plan = {q: needs.needs_for_task(cat, cat.tasks[q], "customs") for q in ("m1", "m2", "k1")}
        rows = {r["section"]: r for r in needs.packing_list(cat, plan)}
        self.assertEqual(rows["bring"]["count"], 1)  # one marker for all three objectives in two quests
        self.assertEqual(rows["keys"]["count"], 1)   # one key for both objectives

    def test_things_to_use_up_add_up_across_quests(self):
        cat = catalog([task("a1", objectives=[obj("useItem", [CUSTOMS], useAny=["i1"], count=2)]),
                       task("a2", objectives=[obj("useItem", [CUSTOMS], useAny=["i1"], count=3)])])
        plan = {q: needs.needs_for_task(cat, cat.tasks[q], "customs") for q in ("a1", "a2")}
        self.assertEqual([r["count"] for r in needs.packing_list(cat, plan)], [5])

    def test_find_and_give_with_same_items_count_once(self):
        cat = catalog([task("q", objectives=[
            obj("findItem", [CUSTOMS], items=["i3"], count=2),
            obj("giveItem", [CUSTOMS], items=["i3"], count=2, foundInRaid=True)])])
        n = needs.needs_for_task(cat, cat.tasks["q"], "customs")
        self.assertEqual([(x["count"], x["fir"]) for x in n["find"]], [(2, True)])  # FiR taken over from the hand-in objective
        self.assertEqual(n["handin"], [])

    def test_give_without_find_partner_goes_to_find_or_handin(self):
        cat = catalog([task("q", objectives=[
            obj("giveItem", items=["i3"], count=1, foundInRaid=True), obj("giveItem", items=["i1"], count=3)])])
        n = needs.needs_for_task(cat, cat.tasks["q"], "customs")
        self.assertEqual([x["alts"] for x in n["find"]], [["i3"]])
        self.assertEqual([(x["alts"], x["count"]) for x in n["handin"]], [(["i1"], 3)])
        self.assertEqual(n["bring"], [])  # a hand-in at the trader is nothing for the raid inventory

    def test_use_item_flares_are_brought(self):
        cat = catalog([task("q", objectives=[obj("useItem", [CUSTOMS], useAny=["i1", "i3"], count=1)])])
        n = needs.needs_for_task(cat, cat.tasks["q"], "customs")
        self.assertEqual([(x["alts"], x["count"]) for x in n["bring"]], [(["i1", "i3"], 1)])

    def test_shoot_with_only_gear_requirement_is_a_note(self):
        cat = catalog([task("q", objectives=[obj("shoot", [CUSTOMS], wearing=[[{"id": "i1", "name": "x"}]]),
                                             obj("shoot", [CUSTOMS], count=3)])])
        n = needs.needs_for_task(cat, cat.tasks["q"], "customs")
        self.assertEqual(len(n["notes"]), 1)

    def test_find_without_fir_is_not_a_raid_task(self):
        cat = catalog([task("q", objectives=[obj("findItem", [CUSTOMS], items=["i1"], count=2),
                                             obj("findQuestItem", [CUSTOMS], questItem="i3")])])
        n = needs.needs_for_task(cat, cat.tasks["q"], "customs")
        self.assertEqual([x["alts"] for x in n["handin"]], [["i1"]])  # kaufbar
        self.assertEqual([x["alts"] for x in n["find"]], [["i3"]])    # quest items only exist in a raid
        self.assertEqual([r["section"] for r in needs.packing_list(cat, {"q": n})], ["find"])

    def test_packing_list_order_is_keys_bring_find(self):
        cat = catalog([task("q", objectives=[obj("findItem", [CUSTOMS], items=["i3"], foundInRaid=True),
                                             obj("plantItem", [CUSTOMS], items=["i1"])],
                            neededKeys=[{"map": CUSTOMS, "keys": ["i2"]}])])
        rows = needs.packing_list(cat, {"q": needs.needs_for_task(cat, cat.tasks["q"], "customs")})
        self.assertEqual([r["section"] for r in rows], ["keys", "bring", "find"])

    def test_handin_is_not_on_packing_list(self):
        cat = catalog([task("q", objectives=[obj("giveItem", items=["i1"], count=3)])])
        plan = {"q": needs.needs_for_task(cat, cat.tasks["q"], "customs")}
        self.assertEqual(needs.packing_list(cat, plan), [])

    def test_map_access_keys(self):
        cat = catalog([task("q", objectives=[obj("visit", [CUSTOMS])])])
        cat.maps[CUSTOMS]["accessKeys"] = ["i2"]
        access = needs.map_access(cat, "customs")
        self.assertEqual(access["keys"][0]["alts"], ["i2"])
        rows = needs.packing_list(cat, {"_map": access})
        self.assertEqual((rows[0]["section"], rows[0]["alts"]), ("keys", ["i2"]))

    def test_describe_alternatives(self):
        self.assertEqual(needs.describe(self.cat, ["i1"]), "Marker")
        self.assertIn("one of 4", needs.describe(self.cat, ["i1", "i2", "i3", "x"], limit=3))

    def test_anywhere_flag_counts_objectives_from_other_maps(self):
        other = "m-other"
        self.cat.maps[other] = {"id": other, "normalizedName": "woods", "name": "Woods"}
        self.cat.group_of[other] = "woods"
        task_ = task("multi", objectives=[obj("plantItem", [CUSTOMS], items=["i1"]),
                                          obj("findItem", [other], items=["i3"], foundInRaid=True)])
        self.cat.tasks["multi"] = task_
        plain = needs.needs_for_task(self.cat, task_, "customs")
        flagged = needs.needs_for_task(self.cat, task_, "customs", anywhere=True)
        self.assertEqual(plain["find"], [])  # the Woods objective is ignored on Customs
        self.assertEqual([n["alts"] for n in flagged["find"]], [["i3"]])  # but counts once flagged as any location


class BuildCache(unittest.TestCase):
    def raw(self):
        big = [f"x{i}" for i in range(100)]
        return {
            "tasks": {"tasks": {"t1": {"id": "t1", "name": "t1 name", "trader": "tr", "minPlayerLevel": 1, "taskRequirements": [],
                                       "failConditions": [{"type": "taskStatus", "task": "t0", "status": ["complete"]}, {"type": "shoot"}],
                                       "objectives": [
                                           {"id": "o1", "description": "o1", "type": "visit", "optional": False, "maps": ["m1"],
                                            "zones": [{"map": "m1", "position": {"x": 1, "y": 2, "z": 3}, "outline": [1, 2, 3]}]},
                                           {"id": "o2", "description": "o2", "type": "sellItem", "items": big, "count": 5, "optional": False},
                                           {"id": "o3", "description": "o3", "type": "findQuestItem", "questItem": "q9", "optional": False,
                                            "possibleLocations": [{"map": "m1", "positions": [{"x": 1, "y": 1, "z": 1}]}]}]}},
                      "questItems": {"q9": {"id": "q9", "name": "q9 Name", "shortName": "q9 Short"}}},
            "tasks_de": {"t1 name": "Translated task", "o1": "Visit the place", "q9 Name": "Translated quest item"},
            "tasks_en": {"t1 name": "Task", "o2": "Sell stuff", "o1": "Visit"},
            "maps": {"maps": {"m1": {"id": "m1", "name": "m1 Name", "normalizedName": "customs", "extracts": [
                {"id": "e1", "name": "Gate", "faction": "pmc", "position": {"x": 0, "y": 0, "z": 0}, "switches": []}],
                "spawns": [{"position": {"x": 1, "y": 1, "z": 1}, "sides": ["pmc"], "categories": ["player"]},
                           {"position": {"x": 2, "y": 2, "z": 2}, "sides": ["scav"], "categories": ["bot"]}], "switches": []}}},
            "maps_de": {"m1 Name": "Translated map"}, "maps_en": {},
            "items": {"items": {"x1": {"id": "x1", "name": "x1 Name", "shortName": "x1 Short"}}},
            "items_de": {}, "items_en": {"x1 Name": "Item"},
            "traders": {"tr": {"id": "tr", "name": "tr Nickname"}}, "traders_de": {"tr Nickname": "Translated trader"}, "traders_en": {},
        }

    def test_build(self):
        cache = tarkovdata.build_cache(self.raw(), "pve", "de")
        task = cache["tasks"]["t1"]
        self.assertEqual(task["name"], "Translated task")
        self.assertEqual(task["failOn"], [{"task": "t0", "status": ["complete"]}])
        o1, o2, o3 = task["objectives"]
        self.assertEqual(o1["description"], "Visit the place")
        self.assertEqual(o1["zones"], [{"map": "m1", "position": {"x": 1, "y": 2, "z": 3}}])  # Umriss entfernt
        self.assertEqual(o2["description"], "Sell stuff")  # falls back to English
        self.assertIsNone(o2["items"])
        self.assertTrue(o2["itemsAny"])
        self.assertEqual(o3["spots"][0]["positions"][0]["x"], 1)
        self.assertEqual(cache["maps"]["m1"]["name"], "Translated map")
        self.assertEqual(len(cache["maps"]["m1"]["spawns"]), 1)
        self.assertEqual(cache["traders"]["tr"]["name"], "Translated trader")
        self.assertEqual(cache["items"]["q9"], {"name": "Translated quest item", "short": "", "quest": True})
        self.assertNotIn("x1", cache["items"])  # not referenced -> not in the cache

    def test_fetch_all_loads_translations_for_english_and_other_languages(self):
        asked = []
        original = tarkovdata.fetch
        tarkovdata.fetch = lambda path: (asked.append(path) or {}, None)
        try:
            tarkovdata.fetch_all("pve", "en", progress=lambda _: None)
            english, asked[:] = list(asked), []
            tarkovdata.fetch_all("pve", "de", progress=lambda _: None)
        finally:
            tarkovdata.fetch = original
        self.assertIn("/pve/tasks_en", english)  # regression: English was skipped when it was the chosen language
        self.assertEqual(len([p for p in english if p == "/pve/tasks_en"]), 1)
        self.assertEqual({"/pve/tasks", "/pve/tasks_de", "/pve/tasks_en"}, {p for p in asked if p.startswith("/pve/tasks")})

    def test_map_levels_and_translated_switch_names(self):
        raw = self.raw()
        entry = raw["maps"]["maps"]["m1"]
        entry.update(minPlayerLevel=0, maxPlayerLevel=20,
                     switches=[{"id": "s1", "name": "switch_x", "position": {"x": 1, "y": 1, "z": 1}, "switchType": "Open", "door": "ignoriert"}])
        raw["maps_de"]["switch_x"] = "Translated switch"
        cache = tarkovdata.build_cache(raw, "pve", "de")
        self.assertEqual((cache["maps"]["m1"]["minLevel"], cache["maps"]["m1"]["maxLevel"]), (0, 20))
        self.assertEqual(cache["maps"]["m1"]["switches"], [{"id": "s1", "name": "Translated switch",
                                                            "position": {"x": 1, "y": 1, "z": 1}, "switchType": "Open"}])

    def test_access_keys_and_transfer_items_are_kept(self):
        raw = self.raw()
        raw["maps"]["maps"]["m1"]["accessKeys"] = ["x1"]
        raw["items"]["items"]["x2"] = {"id": "x2", "name": "x2 Name", "shortName": "x2 Short"}
        raw["maps"]["maps"]["m1"]["extracts"][0]["transferItem"] = {"item": "x2", "count": 1}
        cache = tarkovdata.build_cache(raw, "pve", "de")
        self.assertEqual(cache["maps"]["m1"]["accessKeys"], ["x1"])
        self.assertIn("x1", cache["items"])
        self.assertIn("x2", cache["items"])

if __name__ == "__main__":
    unittest.main()
