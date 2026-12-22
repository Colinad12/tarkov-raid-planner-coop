"""Game coordinates -> position in the map image (fractions 0..1).

BREAKS ON PATCHES FIRST: the mapping is taken from the tarkov.dev source code (MIT)
(src/pages/map/index.jsx: getCRS, applyRotation, pos). There:
  position (x, y, z) -> lat = z, lng = x -> rotation by coordinateRotation -> Leaflet transformation
  (x' = t0*lng + t1, y' = -t2*lat + t3). The image lies between the two corners of svgBounds (else bounds).
Bounds entries are [x, z] pairs. The map metadata is in data/maps/maps.json (see mapassets.py).
"""
import math


def _rotate(lng, lat, degrees):
    if not degrees:
        return lng, lat
    angle = math.radians(degrees)
    cos, sin = math.cos(angle), math.sin(angle)
    return lng * cos - lat * sin, lng * sin + lat * cos


class MapGeo:
    def __init__(self, meta):
        transform = meta.get("transform") or [1, 0, 1, 0]
        self._sx, self._mx, self._sy, self._my = transform[0], transform[1], -transform[2], transform[3]
        self._rotation = meta.get("coordinateRotation") or 0
        bounds = meta.get("svgBounds") or meta["bounds"]
        lngs = sorted((bounds[0][0], bounds[1][0]))
        lats = sorted((bounds[0][1], bounds[1][1]))
        north_west = self._pixel(lngs[0], lats[1])
        south_east = self._pixel(lngs[1], lats[0])
        self._x0, self._x1 = sorted((north_west[0], south_east[0]))
        self._y0, self._y1 = sorted((north_west[1], south_east[1]))

    def _pixel(self, lng, lat):
        lng, lat = _rotate(lng, lat, self._rotation)
        return self._sx * lng + self._mx, self._sy * lat + self._my

    @property
    def aspect(self):
        """Width divided by height of the map area."""
        return (self._x1 - self._x0) / (self._y1 - self._y0)

    def project(self, x, z):
        """Returns (u, v): fraction from the left and from the top of the map image."""
        px, py = self._pixel(x, z)
        return (px - self._x0) / (self._x1 - self._x0), (py - self._y0) / (self._y1 - self._y0)
