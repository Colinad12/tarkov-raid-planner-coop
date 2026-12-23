import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import exporter, geo, mapassets, route  # noqa: E402


def meta(rotation=0, bounds=((0, 0), (100, 100)), svg_bounds=None, transform=(1, 0, 1, 0)):
    return {"bounds": [list(b) for b in bounds], "svgBounds": svg_bounds, "transform": list(transform),
            "coordinateRotation": rotation}


class Geo(unittest.TestCase):
    def test_no_rotation_north_is_up(self):
        mapgeo = geo.MapGeo(meta())
        self.assertEqual(mapgeo.project(25, 75), (0.25, 0.25))  # hohes z = oben
        self.assertEqual(mapgeo.project(0, 0), (0.0, 1.0))
        self.assertAlmostEqual(mapgeo.aspect, 1.0)

    def test_rotation_180_flips_both_axes(self):
        u, v = geo.MapGeo(meta(rotation=180)).project(25, 75)
        self.assertAlmostEqual(u, 0.75)
        self.assertAlmostEqual(v, 0.75)

    def test_rotation_90_swaps_axes_and_aspect(self):
        mapgeo = geo.MapGeo(meta(rotation=90, bounds=((0, 0), (200, 100))))
        self.assertAlmostEqual(mapgeo.aspect, 0.5)  # width and height swap
        for x, z in ((0, 0), (200, 100), (50, 20)):
            u, v = mapgeo.project(x, z)
            self.assertTrue(-1e-9 <= u <= 1 + 1e-9 and -1e-9 <= v <= 1 + 1e-9, (x, z, u, v))

    def test_svg_bounds_define_the_image_box(self):
        mapgeo = geo.MapGeo(meta(bounds=((0, 0), (100, 100)), svg_bounds=[[0, 0], [50, 50]]))
        self.assertEqual(mapgeo.project(25, 25), (0.5, 0.5))
        self.assertGreater(mapgeo.project(75, 25)[0], 1)  # outside the image

    def test_transform_scale_cancels_out(self):
        a = geo.MapGeo(meta(transform=(1, 0, 1, 0))).project(30, 60)
        b = geo.MapGeo(meta(transform=(0.38, 12, 0.38, -7))).project(30, 60)
        self.assertAlmostEqual(a[0], b[0])
        self.assertAlmostEqual(a[1], b[1])


class Route(unittest.TestCase):
    def stop(self, sid, *points):
        return {"id": sid, "points": list(points)}

    def test_nearest_neighbour_from_start(self):
        stops = [self.stop("far", (100, 0)), self.stop("near", (10, 0)), self.stop("mid", (50, 0))]
        self.assertEqual([s["id"] for s, _ in route.order_stops(stops, start=(0, 0), end=(200, 0))], ["near", "mid", "far"])

    def test_without_start_begins_farthest_from_extract(self):
        stops = [self.stop("a", (10, 0)), self.stop("b", (100, 0)), self.stop("c", (190, 0))]
        self.assertEqual([s["id"] for s, _ in route.order_stops(stops, end=(200, 0))], ["a", "b", "c"])

    def test_alternatives_visit_the_nearest_point(self):
        stops = [self.stop("choice", (500, 0), (20, 0)), self.stop("fix", (60, 0))]
        ordered = route.order_stops(stops, start=(0, 0))
        self.assertEqual([(s["id"], p) for s, p in ordered], [("choice", (20, 0)), ("fix", (60, 0))])

    def test_nearest_neighbour_trap_is_avoided(self):
        # Spawn in the middle, extract on the far right. Greedy goes to the near left stop first, walks back across
        # the whole map and leaves the stop next to the extract for last. Going right first and ending there is shorter.
        stops = [self.stop("left", (-30, 0)), self.stop("right", (40, 0)), self.stop("far right", (180, 0))]
        start, end = (0, 0), (200, 0)
        ordered = route.order_stops(stops, start, end)
        self.assertEqual([s["id"] for s, _ in ordered], ["left", "right", "far right"])
        self.assertAlmostEqual(route.total_length(ordered, start, end), 30 + 70 + 140 + 20)

    def test_crossing_route_is_untangled(self):
        # Four stops on a square, listed in an order that makes the greedy route cross itself.
        stops = [self.stop("a", (0, 0)), self.stop("b", (100, 100)), self.stop("c", (100, 0)), self.stop("d", (0, 100))]
        ordered = route.order_stops(stops, start=(-10, -10))
        self.assertAlmostEqual(route.total_length(ordered, start=(-10, -10)), 14.142135 + 300, places=3)

    def test_result_is_never_worse_than_all_orders_for_small_cases(self):
        import itertools
        import random
        rng = random.Random(3)
        for _ in range(60):
            stops = [self.stop(i, *[(rng.uniform(0, 400), rng.uniform(0, 400)) for _ in range(rng.randint(1, 2))]) for i in range(rng.randint(3, 5))]
            start, end = (rng.uniform(0, 400), rng.uniform(0, 400)), (rng.uniform(0, 400), rng.uniform(0, 400))
            best = min(route.total_length([(stops[i], c) for i, c in zip(order, choice)], start, end)
                       for order in itertools.permutations(range(len(stops)))
                       for choice in itertools.product(*[stops[i]["points"] for i in order]))
            got = route.total_length(route.order_stops(stops, start, end), start, end)
            self.assertLessEqual(got, best * 1.05 + 1e-6)  # heuristic: at most 5% above the best possible

    def test_every_stop_is_visited_once_and_the_result_is_stable(self):
        import random
        rng = random.Random(5)
        stops = [self.stop(i, *[(rng.uniform(0, 1000), rng.uniform(0, 1000)) for _ in range(rng.randint(1, 3))]) for i in range(50)]
        first = route.order_stops(stops, start=(0, 0), end=(1000, 1000))
        self.assertEqual(sorted(s["id"] for s, _ in first), list(range(50)))
        self.assertTrue(all(p in s["points"] for s, p in first))  # a visited point is one of the stop's own places
        self.assertEqual([(s["id"], p) for s, p in first], [(s["id"], p) for s, p in route.order_stops(stops, start=(0, 0), end=(1000, 1000))])

    def test_works_without_start_and_without_extract(self):
        stops = [self.stop("a", (0, 0)), self.stop("b", (500, 0)), self.stop("c", (10, 0))]
        ordered = route.order_stops(stops)
        self.assertAlmostEqual(route.total_length(ordered), 500)  # a-c-b or b-c-a, no needless walk back
        self.assertEqual(len(route.order_stops([self.stop("only", (5, 5))], end=(9, 9))), 1)

    def test_empty_and_pointless_stops(self):
        self.assertEqual(route.order_stops([]), [])
        self.assertEqual(route.order_stops([self.stop("x")]), [])

    def test_total_length(self):
        ordered = [({"id": "a"}, (3, 4)), ({"id": "b"}, (3, 14))]
        self.assertAlmostEqual(route.total_length(ordered, start=(0, 0), end=(3, 20)), 5 + 10 + 6)

    def test_spawn_areas_named_by_position_in_image(self):
        spawns = [{"position": {"x": 10, "z": 90}}, {"position": {"x": 12, "z": 88}}, {"position": {"x": 50, "z": 50}}]
        areas = route.spawn_areas(spawns, geo.MapGeo(meta()).project)
        self.assertEqual({a["label"]: a["count"] for a in areas}, {"Top left": 2, "Center": 1})
        self.assertAlmostEqual(next(a for a in areas if a["label"] == "Top left")["x"], 11)


SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100">'
       '<g id="Ground_Level"><rect width="1" height="1"/></g><g id="Second_Floor"><rect/></g>'
       '<g id="Basement" data-keep-with-group="Ground_Level"><rect/></g><g><rect/></g></svg>')


class MapAssets(unittest.TestCase):
    def test_only_base_layer_stays_visible(self):
        text, view_box = mapassets.process_svg(SVG, "Ground_Level")
        self.assertEqual(view_box, [0, 0, 200, 100])
        self.assertIn(".hidden-layer{display:none}", text)
        self.assertEqual(text.count("hidden-layer\""), 1)  # only Second_Floor
        self.assertIn('id="Second_Floor" class="hidden-layer"', text.replace("class=\"hidden-layer\" id=\"Second_Floor\"",
                                                                          'id="Second_Floor" class="hidden-layer"'))

    def test_missing_view_box(self):
        _, view_box = mapassets.process_svg('<svg xmlns="http://www.w3.org/2000/svg"><g id="x"/></svg>', "x")
        self.assertIsNone(view_box)

    def _update_with(self, entries):
        """Runs mapassets.update against fake downloads; returns the written metadata and the files that were fetched."""
        import json
        import tempfile
        from unittest import mock
        fetched = []

        def fake_get(url):
            fetched.append(url)
            if url == mapassets.MAPS_JSON_URL:
                return json.dumps(entries).encode()
            return SVG.encode()

        with tempfile.TemporaryDirectory() as folder, mock.patch.object(mapassets, "_get", fake_get):
            result = mapassets.update(folder, progress=lambda _: None)
            names = sorted(os.listdir(folder))
        return result, fetched, names

    def test_the_lab_gets_the_svg_that_tarkov_dev_does_not_list(self):
        lab = {"normalizedName": "the-lab", "maps": [
            {"key": "the-lab", "projection": "interactive", "transform": [0.575, 281.2, 0.575, 193.7],
             "coordinateRotation": 270, "bounds": [[-80, -477], [-287, -193]]}]}
        result, fetched, names = self._update_with([lab])
        info = result["the-lab"]
        self.assertEqual(info["svg"], "the-lab.svg")
        self.assertEqual(info["svgBounds"], mapassets.SUPPLEMENTAL_SVGS["the-lab"]["svgBounds"])
        self.assertEqual((info["transform"], info["coordinateRotation"]), ([0.575, 281.2, 0.575, 193.7], 270))  # from tarkov.dev
        self.assertIn(mapassets.SUPPLEMENTAL_SVGS["the-lab"]["svgPath"], fetched)
        self.assertIn("the-lab.svg", names)

    def test_the_supplemental_svg_is_pinned_and_belongs_to_the_svg_project(self):
        for name, extra in mapassets.SUPPLEMENTAL_SVGS.items():
            self.assertRegex(extra["svgPath"], r"^https://raw\.githubusercontent\.com/the-hideout/tarkov-dev-svg-maps/[0-9a-f]{40}/[\w.-]+\.svg$", name)

    def test_the_image_in_the_game_coordinates_has_the_aspect_of_the_drawing(self):
        # Labs.svg is 720 x 586. A wrong svgBounds would stretch the map and move every marker.
        lab = mapassets.SUPPLEMENTAL_SVGS["the-lab"]
        mapgeo = geo.MapGeo({"transform": [0.575, 281.2, 0.575, 193.7], "coordinateRotation": 270,
                             "bounds": [[-80, -477], [-287, -193]], "svgBounds": lab["svgBounds"]})
        self.assertAlmostEqual(mapgeo.aspect, 720 / 586, places=2)

    def test_a_map_that_tarkov_dev_has_an_svg_for_keeps_its_own(self):
        lab = {"normalizedName": "the-lab", "maps": [
            {"key": "the-lab", "projection": "interactive", "bounds": [[0, 0], [1, 1]], "transform": [1, 0, 1, 0],
             "svgPath": "https://assets.tarkov.dev/maps/svg/TheirLabs.svg", "svgLayer": "Ground_Level", "svgBounds": [[5, 5], [6, 6]]}]}
        result, fetched, _ = self._update_with([lab])
        self.assertEqual(result["the-lab"]["svgBounds"], [[5, 5], [6, 6]])
        self.assertIn("https://assets.tarkov.dev/maps/svg/TheirLabs.svg", fetched)
        self.assertNotIn(mapassets.SUPPLEMENTAL_SVGS["the-lab"]["svgPath"], fetched)

    def test_the_shipped_maps_include_the_lab(self):
        folder = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "maps")
        shipped = mapassets.load(folder)
        self.assertEqual(shipped["the-lab"]["svgBounds"], mapassets.SUPPLEMENTAL_SVGS["the-lab"]["svgBounds"])
        self.assertTrue(os.path.isfile(os.path.join(folder, shipped["the-lab"]["svg"])))
        self.assertIsNone(shipped["the-labyrinth"]["svg"])  # no free drawing exists yet: coordinate grid

    def test_maps_without_any_svg_stay_without(self):
        labyrinth = {"normalizedName": "the-labyrinth", "maps": [
            {"key": "the-labyrinth", "projection": "interactive", "bounds": [[0, 0], [1, 1]], "transform": [1, 0, 1, 0]}]}
        result, _, names = self._update_with([labyrinth])
        self.assertIsNone(result["the-labyrinth"]["svg"])
        self.assertNotIn("the-labyrinth.svg", names)

    def test_load_without_files_is_empty(self):
        self.assertEqual(mapassets.load(os.path.join(os.path.dirname(__file__), "does-not-exist")), {})


def point(u=0.5, v=0.5):
    return {"x": 0, "z": 0, "u": u, "v": v, "outside": False}


class Exporter(unittest.TestCase):
    def data(self, **override):
        stop = {"id": "q:o", "n": 1, "color": 0, "quest": "q", "quest_name": "Quest <b>fett</b>",
                "text": '<script>alert(1)</script>', "type": "visit", "optional": True, "points": [point(), point(0.2, 0.2)],
                "visit": {"u": 0.5, "v": 0.5}}
        data = {"title": "Customs", "generated": "22.12.2026 16:00", "image_bytes": b"<svg xmlns='http://www.w3.org/2000/svg'/>",
                "aspect": 1.9, "route": {"stops": [stop], "length_m": 123, "unplaced": [
                    {"id": "q:x", "quest": "q", "quest_name": "Second <i>quest</i>", "text": "Kill 5 scavs", "type": "shoot",
                     "optional": False, "color": 1}]},
                "plan": {"access": [], "quests": [{"id": "q", "name": "Quest <b>fett</b>", "needs": {
                    "keys": [], "bring": [{"label": "Marker", "count": 2, "fir": False, "text": None, "optional": False, "alts": []}],
                    "find": [], "handin": [], "notes": []}, "objectives": []}],
                    "packing": [{"section": "bring", "count": 2, "fir": False, "label": "Marker", "alts": [], "quests": ["Quest"], "key": "k"}]},
                "spawn": {"label": "Left", "u": 0.1, "v": 0.5},
                "extract": {"label": "Gate", "u": 0.9, "v": 0.5, "conditions": ["Switch needed: x"], "required_by": ["Quest"],
                            "switch_points": [{"name": "x", "u": 0.8, "v": 0.4, "outside": False}]}}
        data.update(override)
        return data

    def test_is_self_contained_and_escaped(self):
        page = exporter.render(self.data())
        self.assertNotIn("<script", page)  # neither an own nor a foreign script
        self.assertNotIn("<b>fett</b>", page)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", page)
        self.assertIn("data:image/svg+xml;base64,", page)
        for forbidden in ("http://", "https://", "src='/", 'src="/', "<link"):
            self.assertNotIn(forbidden, page.replace("http://www.w3.org", ""), forbidden)

    def test_contains_route_extract_and_packing(self):
        page = exporter.render(self.data())
        for text in ("Raid plan · Customs", "Switch needed: x", "Packing list", "Marker", "123 m", "Required by: Quest", "Spawn: Left"):
            self.assertIn(text, page)
        self.assertEqual(page.count("class='pin '"), 1)  # one main pin, the second point is an alternative
        self.assertIn("polyline", page)

    def test_goals_without_position_are_shown_escaped(self):
        page = exporter.render(self.data())
        self.assertIn("No fixed location (no marker)", page)
        self.assertIn("Kill 5 scavs", page)
        self.assertIn("Second &lt;i&gt;quest&lt;/i&gt;", page)
        self.assertNotIn("No fixed location", exporter.render(self.data(route={"stops": [], "length_m": 0, "unplaced": []})))

    def test_map_without_image_uses_grid_and_no_extract_is_fine(self):
        page = exporter.render(self.data(image_bytes=None, extract=None, spawn=None))
        self.assertIn("class=grid", page)
        self.assertNotIn("data:image", page)
        self.assertNotIn("<h2>Extract</h2>", page)


if __name__ == "__main__":
    unittest.main()
