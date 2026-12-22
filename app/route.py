"""Stop order: the shortest route from the spawn over all stops to the extract that a fast heuristic finds.

Several start routes are built (nearest neighbour from the start, nearest neighbour backwards from the extract, cheapest
insertion), then each is improved until nothing gets shorter: reversing a part of the route (2-opt), moving one to three
stops somewhere else (Or-opt) and choosing the best of several possible places of a stop (alternatives). The best result
wins. Distances are straight lines in game coordinates (x/z, the height is ignored).
"""
import math
import random

EPSILON = 1e-9
MAX_ROUNDS = 200


def distance(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _edge(a, b):
    """Length between two route points. A missing end (no spawn chosen, no extract chosen) costs nothing."""
    return 0.0 if a is None or b is None else distance(a, b)


class _Tour:
    """A route: a list of (stop index, point index) between an optional start and an optional end."""

    def __init__(self, stops, start, end, items):
        self.stops, self.start, self.end, self.items = stops, start, end, items

    def point(self, item):
        return self.stops[item[0]]["points"][item[1]]

    def before(self, items, i):
        return self.start if i == 0 else self.point(items[i - 1])

    def after(self, items, i):
        return self.end if i == len(items) - 1 else self.point(items[i + 1])

    def length(self):
        pts = [self.point(item) for item in self.items]
        path = ([self.start] if self.start else []) + pts + ([self.end] if self.end else [])
        return sum(distance(a, b) for a, b in zip(path, path[1:]))

    def choose_points(self):
        """Every stop with alternatives takes the place that is cheapest between its neighbours."""
        changed = False
        for i, (si, pi) in enumerate(self.items):
            points = self.stops[si]["points"]
            if len(points) < 2:
                continue
            a, b = self.before(self.items, i), self.after(self.items, i)
            best = min(range(len(points)), key=lambda k: _edge(a, points[k]) + _edge(points[k], b))
            if _edge(a, points[best]) + _edge(points[best], b) < _edge(a, points[pi]) + _edge(points[pi], b) - EPSILON:
                self.items[i] = (si, best)
                changed = True
        return changed

    def two_opt(self):
        items, n = self.items, len(self.items)
        for i in range(n - 1):
            for j in range(i + 1, n):
                a, b = self.before(items, i), self.after(items, j)
                old = _edge(a, self.point(items[i])) + _edge(self.point(items[j]), b)
                new = _edge(a, self.point(items[j])) + _edge(self.point(items[i]), b)
                if new < old - EPSILON:
                    items[i:j + 1] = reversed(items[i:j + 1])
                    return True
        return False

    def or_opt(self):
        items, n = self.items, len(self.items)
        for length in (1, 2, 3):
            for i in range(n - length + 1):
                segment = items[i:i + length]
                first, last = self.point(segment[0]), self.point(segment[-1])
                a, b = self.before(items, i), self.after(items, i + length - 1)
                gain = _edge(a, first) + _edge(last, b) - _edge(a, b)
                rest = items[:i] + items[i + length:]
                best_cost, best_at, best_reversed = gain - EPSILON, None, False
                for k in range(len(rest) + 1):
                    p = self.start if k == 0 else self.point(rest[k - 1])
                    q = self.end if k == len(rest) else self.point(rest[k])
                    base = _edge(p, q)
                    for flipped, (u, v) in ((False, (first, last)), (True, (last, first))):
                        cost = _edge(p, u) + _edge(v, q) - base
                        if cost < best_cost:
                            best_cost, best_at, best_reversed = cost, k, flipped
                if best_at is not None:
                    moved = segment[::-1] if best_reversed else segment
                    self.items[:] = rest[:best_at] + moved + rest[best_at:]
                    return True
        return False

    def improve(self):
        for _ in range(MAX_ROUNDS):
            if not (self.choose_points() | self.two_opt() | self.or_opt()):
                break
        return self


def _nearest_neighbour(stops, start, end, first=None):
    """Greedy route from the start (or from stop `first`). Without a start and a first stop it begins far from the end."""
    remaining = list(range(len(stops)))
    items = []
    current = start
    if first is not None:
        items.append((first, 0))
        remaining.remove(first)
        current = stops[first]["points"][0]
    while remaining:
        si, pi = min(((si, pi) for si in remaining for pi in range(len(stops[si]["points"]))),
                     key=lambda c: _edge(current, stops[c[0]]["points"][c[1]]) if current else
                     -_edge(end, stops[c[0]]["points"][c[1]]))
        items.append((si, pi))
        remaining.remove(si)
        current = stops[si]["points"][pi]
    return items


def _backwards_from_end(stops, end):
    """Greedy route built from the extract backwards: the stops near the extract come last."""
    remaining = list(range(len(stops)))
    items = []
    current = end
    while remaining:
        si, pi = min(((si, pi) for si in remaining for pi in range(len(stops[si]["points"]))),
                     key=lambda c: _edge(current, stops[c[0]]["points"][c[1]]))
        items.insert(0, (si, pi))
        remaining.remove(si)
        current = stops[si]["points"][pi]
    return items


def _cheapest_insertion(stops, start, end):
    """Adds the stop that makes the route longest by the least, at its best place, one after another."""
    tour = _Tour(stops, start, end, [])
    remaining = list(range(len(stops)))
    while remaining:
        best = None
        for si in remaining:
            for pi in range(len(stops[si]["points"])):
                point = stops[si]["points"][pi]
                for k in range(len(tour.items) + 1):
                    a = start if k == 0 else tour.point(tour.items[k - 1])
                    b = end if k == len(tour.items) else tour.point(tour.items[k])
                    cost = _edge(a, point) + _edge(point, b) - _edge(a, b)
                    if best is None or cost < best[0]:
                        best = (cost, si, pi, k)
        _, si, pi, k = best
        tour.items.insert(k, (si, pi))
        remaining.remove(si)
    return tour.items


def _fixed_place_starts(stops, start, end, tries=12):
    """Start routes for stops with alternative places: pick one place per stop (always the same pseudo random picks,
    so the result is reproducible), build routes for that and translate them back. This gets out of local optima that
    "choose the best place" alone cannot leave."""
    rng = random.Random(1)
    result = []
    for _ in range(tries):
        picks = [rng.randrange(len(s["points"])) for s in stops]
        fixed = [{"points": [s["points"][k]]} for s, k in zip(stops, picks)]
        for items in (_nearest_neighbour(fixed, start, end), _cheapest_insertion(fixed, start, end)):
            result.append([(si, picks[si]) for si, _ in items])
    return result


def order_stops(stops, start=None, end=None):
    """Orders the stops into a short route.

    stops: list of {"id", "points": [(x, z), ...]}. A stop with several points is a choice (alternatives): the place
           that fits the route best is visited. Returns: [(stop, visited_point), ...]
    start: (x, z) of the spawn, end: (x, z) of the extract. Both are optional: without a start the route begins wherever
           it is shortest, without an extract it just ends at the last stop.
    """
    stops = [s for s in stops if s["points"]]
    if not stops:
        return []
    starts = [_nearest_neighbour(stops, start, end)]
    if start is None:  # no fixed beginning: try every stop as the first one
        starts += [_nearest_neighbour(stops, start, end, first=i) for i in range(len(stops))]
    if end is not None:
        starts.append(_backwards_from_end(stops, end))
    if len(stops) <= 40:
        starts.append(_cheapest_insertion(stops, start, end))
    if len(stops) <= 30 and any(len(s["points"]) > 1 for s in stops):
        starts += _fixed_place_starts(stops, start, end)
    candidates = sorted((_Tour(stops, start, end, items) for items in starts), key=lambda t: t.length())[:10 if len(stops) <= 30 else 4]
    best = min((t.improve() for t in candidates), key=lambda t: t.length())
    return [(stops[si], stops[si]["points"][pi]) for si, pi in best.items]


def total_length(ordered, start=None, end=None):
    """Total length of the route in game metres, for display."""
    path = ([start] if start else []) + [point for _, point in ordered] + ([end] if end else [])
    return sum(distance(a, b) for a, b in zip(path, path[1:]))


def spawn_areas(spawns, project):
    """Groups spawn points into areas: a 3x3 grid over the map image.

    spawns: [{"position": {"x", "z"}}]. project(x, z) -> (u, v). The zone names of the spawns are GUIDs and are useless
    as names, so the areas are named after their position in the image ("Top left", "Center", ...).
    """
    names = [["Top left", "Top", "Top right"], ["Left", "Center", "Right"], ["Bottom left", "Bottom", "Bottom right"]]
    cells = {}
    for spawn in spawns:
        x, z = spawn["position"]["x"], spawn["position"]["z"]
        u, v = project(x, z)
        col, row = min(2, max(0, int(u * 3))), min(2, max(0, int(v * 3)))
        cells.setdefault((row, col), []).append((x, z, u, v))
    areas = []
    for (row, col), points in sorted(cells.items()):
        areas.append({"key": f"{row}{col}", "label": names[row][col], "count": len(points),
                      "x": sum(p[0] for p in points) / len(points), "z": sum(p[1] for p in points) / len(points),
                      "u": sum(p[2] for p in points) / len(points), "v": sum(p[3] for p in points) / len(points)})
    return areas
