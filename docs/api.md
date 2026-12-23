# Game data: the tarkov.dev JSON API

> **Breaks on patches first.** State of the investigation: 22 Dec 2026, all statements come from real downloads.

## Important: GraphQL is retired

`https://api.tarkov.dev/graphql` was down from 21 Jul 2026 (HTTP 503) and answers **HTTP 410** today:

```json
{"errors":["GraphQL server retired. Use JSON API instead: https://tarkov.dev/api"]}
```

Confirmed by the official issue [the-hideout/tarkov-api #474](https://github.com/the-hideout/tarkov-api/issues/474),
where a maintainer points to the JSON API. Introspection is therefore no longer possible. The fields below come from the
files that were actually downloaded. The planner uses **`https://json.tarkov.dev`** instead of GraphQL.

The web page `tarkov.dev/api` is blocked for scripts by Cloudflare (HTTP 403) and is not fetched.
`json.tarkov.dev` is public and needs no key. The planner only sends GET requests and no personal data.

## Endpoints

List: `GET https://json.tarkov.dev/endpoints`. Game modes: `regular`, `pve`, `pvp-season`.

| File | Content |
|---|---|
| `/{mode}/tasks` | quests, quest items, achievements, prestige |
| `/{mode}/maps` | maps, extracts, spawns, switches, bosses, loot containers (8.8 MB) |
| `/{mode}/items` | items including flea market (17 MB) |
| `/{mode}/traders` | traders |
| `/{mode}/{file}_{language}` | translations, e.g. `/pve/tasks_de`, `/pve/items_en` |

- Languages: cs, de, en, es, es-mx, fr, hu, id, it, ja, ko, pl, pt, ro, ru, sk, th, tr, vn, zh.
- Responses are gzip compressed (`Accept-Encoding: gzip`) and wrapped in `{"data": ...}`.
- **Texts are translation keys.** `task.name` is e.g. `"<id> name"`, `objective.description` is the objective id.
  The text is in `tasks_en` as a flat map `key -> text`. The planner resolves while downloading: chosen language,
  then English, then the raw key. (If English is the chosen language the `_en` file is loaded once.)
- Quest items are translated in `tasks_<language>`, normal items in `items_<language>`.
- The data is **separate per mode**. For PvE: `/pve/...`. 502 quests (PvE) against 506 (regular).
- There are gaps: single new quests are missing for a while (see issue #474 and tarkov-data-manager #886). Example from
  the logs: `<quest id>` is in neither file and is mentioned as an unknown quest.

## Structure of `tasks`

`data.tasks` is a dict by quest id (equal to `task.id`). Keys per quest: `id, name, normalizedName, trader,
factionName, minPlayerLevel, kappaRequired, lightkeeperRequired, wikiLink, map, taskRequirements, traderRequirements,
otherRequirements, failConditions, neededKeys, objectives, startRewards, finishRewards, gameMode, restartable, ...`

- **`map` is the quest's location in the game's quest list** (the quest sits under that map). It is `null` for 245 of
  502 quests: these are "any location" quests. The planner assigns quests to maps by this field, not by the objectives
  (a quest can have objectives on several maps; on Customs the game shows 4 quests, an objective based list showed 10).
- `taskRequirements`: `[{"task": "<id>", "status": ["complete"]}]`. Observed status lists: `["complete"]` (198),
  `["active"]` (12), `["active","complete"]` (7), `["complete","failed"]` (3), `["failed"]` (2).
- `traderRequirements`: `[{"trader": "<id>", "requirementType": "level", "compareMethod": ">=", "value": 2}]`.
  A trader loyalty level. The planner cannot see it, so such a quest is listed as "probably not available yet".
- **`otherRequirements`**: `[{"type": "globalVariable", "variableId": "...", "compareMethod": ">=", "value": 3}]` or
  `{"type": "dialogue", "traders": [...]}`. Story or trader progress that the logs cannot show. many quests that looked available at first have one. The cache only keeps the
  kinds (`["globalVariable"]`).
- `failConditions`: types `taskStatus` (35), `shoot`, `extract` and others. `taskStatus` with `status: ["complete"]` means:
  the quest fails/is blocked as soon as the named other quest is done (mutually exclusive quests).
- `neededKeys`: `[{"map": "<mapId>", "keys": ["<itemId>", ...]}]`. `keys` are alternatives.
- `factionName`: `"Any"`, `"USEC"` or `"BEAR"` (456 / 23 / 23 quests).
- **There are no story line quests in this data.** The story characters (Taran, Voevoda, Mr. Kerman, Survivor, Radio
  station) exist as traders but have no quests, so the planner can only show trader quests.

### Objectives (`objectives[]`)

Types (count, PvE): giveItem 281, visit 204, shoot 191, findItem 144, plantItem 127, findQuestItem 108, giveQuestItem 95,
extract 77, mark 74, buildWeapon 30, plantQuestItem 15, traderLevel 10, taskStatus 9, useItem 9, sellItem 5, skill 5,
globalVariable 4, experience 2, traderStanding 1, dialogue 1.

Common fields: `id, description, type, optional, count, maps` (map ids, empty = anywhere). Type specific:
`items` (alternatives!), `foundInRaid`, `requiredKeys` (list of lists of alternatives), `markerItem`, `questItem`,
`useAny` (flares etc., alternatives), `usingWeapon`, `usingWeaponMods`, `wearing`, `notWearing`, `targetNames`, `distance`,
`exitName`, `exitStatus`, `item`, `containsAll`.

**Item lists are alternatives.** "First in Line" asks for `count: 3` out of about 50 possible items, one `sellItem`
objective names 3546 items. The cache does not store lists with more than 60 entries (`itemsAny: true`). The packing
list shows "3x one of N items".

### Which fields carry coordinates

Coordinates are game coordinates `{x, y, z}` (map = x/z, y is the height). **537 of 1392 objectives have a position.**

| Field | Objective types | Content |
|---|---|---|
| `objective.zones[]` | visit (194 of 204), plantItem (120/127), mark (71/74), shoot (20/191), useItem, plantQuestItem | `{id, map, position, size, outline[], top, bottom}` |
| `objective.possibleLocations[]` | findQuestItem (all 108) | `{map, positions[]}` several possible places per map |
| *none* | giveItem, findItem, extract, giveQuestItem, buildWeapon, shoot (mostly), skill, ... | description only, no marker |

Objectives without a position appear in the list, but without a map marker. The cache keeps only `map` + `position`
(outlines are dropped).

## Structure of `maps`

`data.maps` is a dict by map id (17 maps). Per map: `id, name, normalizedName, players, raidDuration, minPlayerLevel,
maxPlayerLevel, coordinateToCardinalRotation, extracts, spawns, switches, transits, bosses, lootContainers, accessKeys, ...`

- **Extracts** (162): `{id, name, faction, position, outline, switch, switches, transferItem}`.
  `faction`: `pmc` (74), `scav` (55), `shared` (18), `null` (15). 35 extracts have a `switch`
  (power switch or similar), 20 a `transferItem` (`{item, count}`, e.g. a payment).
  **There is no field for flare conditions.** Where `transferItem` and `switch` are missing the planner says
  "no special condition in the data" instead of inventing something. The only flare hint is derived from the name of
  one extract (`ex_customs_pmc_flare`) and is labelled as derived.
  **Data artifact:** on Customs the same power switch is linked to all 28 extracts. The planner shows a switch that is
  linked to every extract of a map only as a weak hint.
- Extract names are translation keys too (`ex_customs_pmc_crossroads` -> "Crossroads"), they are in `maps_<language>`.
  Quests refer to extracts by the internal name (`exitName`), the cache keeps it as `key`.
- **Spawns**: `{position, sides, categories, zoneName}`. The cache only keeps player spawns (`categories` contains `player`,
  `sides` contains `pmc` or `all`).
- **Switches** `switches[]`: `{id, name, position, switchType, activates[], door}`. Names are translation keys too.
- `minPlayerLevel` / `maxPlayerLevel` separate map variants by level (Ground Zero 0-20 and Ground Zero 21+, The Lab Dark 100).

### Map variants

Objectives often name several variants of the same map. The most common shared `maps` lists: factory + night-factory (37),
ground-zero + ground-zero-21 (26), the-lab + the-lab-dark (6). This gives the groups in `app/mapgroups.py`.
`ground-zero-tutorial` is hidden, maps without quests (e.g. Terminal) do not appear in the map choices.
Extracts and spawns of a group only use the variants that fit the configured PMC level.

## Map images and coordinate conversion

The JSON files contain **no** map images and no game-to-image conversion. The source for that is the repo
[the-hideout/tarkov-dev](https://github.com/the-hideout/tarkov-dev) (MIT license), file `src/data/maps.json`:
per map `svgPath` (e.g. `https://assets.tarkov.dev/maps/svg/StreetsOfTarkov.svg`), `bounds`, `svgBounds`, `transform`,
`coordinateRotation`, floor layers. `app/mapassets.py` downloads both into `data/maps/` when updating
(`maps.json` + one SVG per map + `ATTRIBUTION.txt`). After that the map works offline.

**Conversion** (from `src/pages/map/index.jsx` of tarkov.dev, implemented in `app/geo.py`, checked visually on nine maps
including Factory with its 90 degree rotation): position `(x, y, z)` -> `lat = z, lng = x` -> rotation by
`coordinateRotation` (`x' = x*cos - y*sin`, `y' = x*sin + y*cos`) -> `px = t0*lng + t1`, `py = -t2*lat + t3`. The image lies
between the corners of `svgBounds` (else `bounds`). `bounds` entries are `[x, z]` pairs. As a fraction in the image:
`u = (px - px_min) / width`, `v = (py - py_min) / height`. Only the ground layer is shown (`svgLayer`), all other
top-level groups are hidden.

**Maps without an image:** For The Labyrinth and Icebreaker `maps.json` has bounds and transform but no SVG (tarkov.dev shows
them as tile pictures of unclear license). There the planner shows a coordinate grid instead of the image, markers and route
still work.

**The Lab (added in v1.4.0):** tarkov.dev lists no SVG for it either (tiles again), but the SVG repo has `Labs.svg` with three
floors (`Technical_Level`, `First_Level`, `Second_Level`, viewBox 720 x 586). Its position in game coordinates is not published,
so `svgBounds` was measured: the first floor was laid over tarkov.dev's calibrated first-floor tiles (zoom 3,
`assets.tarkov.dev/maps/labs_v4/1st/{z}/{x}/{y}.png`) by a shift and scale search on the outlines (70 % overlap, a separate x/y
scale only gave 71.6 %), then checked with the real spawns and extracts on screenshots. Result
`svgBounds = [[-279.91, -438.17], [-94.43, -210.28]]` with the transform and rotation 270 of the tile map. It is stored in
`SUPPLEMENTAL_SVGS` in `app/mapassets.py`, with the file pinned to a commit of the SVG repo. A drawing that is edited later would
need a new measurement. Wiki pictures of the maps were not used: they carry no license information and no calibration.

**Spawn areas:** The `zoneName` values of the spawns are GUIDs. The planner therefore groups the player spawns in a 3x3
grid over the map image ("Top left", "Center", ...).

The SVG maps come from the separate repo `the-hideout/tarkov-dev-svg-maps` (author Shebuka among others) and are under
**CC BY-NC-SA 4.0** (according to its README; there is no LICENSE file). That allows sharing for
**non-commercial** purposes with attribution and the same license for adaptations. For a private tool that you send to
a friend this is fine as long as the zip contains a note with author and license (goes into the README, and
`data/maps/ATTRIBUTION.txt` is included) and nothing is sold. The files can be downloaded with `urllib`
(`assets.tarkov.dev/maps/svg/*.svg`, e.g. Streets 335 KB), so they can be shipped or downloaded when updating.

## Structure of `hideout`

`/{mode}/hideout` is a dict by station id (26 stations in PvE, names are translation keys like `hideout_area_14_name` in
`hideout_<language>`, which has about 120 keys). Per station: `id, name, normalizedName, areaType, imageLink, levels[]`.
Levels are numbered 1..N (level 0 = not built; the Stash has 4, the Defective Wall 6, most stations 3, some only 1).
Per level: `level, constructionTime` (seconds), `itemRequirements[]` (`item`, `count`, `attributes.foundInRaid`; 76 of 317
requirements are found-in-raid), `stationLevelRequirements[]` (`station`, `level`), `traderRequirements[]`
(`requirementType: "level"`, `value`, `trader`), `skillRequirements[]` (`skill` as a CamelCase name such as `HideoutManagement`,
`level`), plus `bonuses` and `description` that the planner does not use.
The `hideout` files are blocked with HTTP 403 for requests without a `User-Agent`; the planner's downloader sends one.

## What is in the cache

`data/cache.json` (about 1 MB instead of about 29 MB of raw data): `meta` (mode, language, download time, Last-Modified per
file), `maps` (trimmed), `tasks` (trimmed, with translated texts, `failOn`, `otherRequirements` kinds), `items` (only
those referenced by objectives/keys/extracts/hideout upgrades, about 1300), `traders`, `hideout` (stations with levels:
`items` `{item, count, fir}`, `stations`, `traders`, `skills`, `time`; missing in caches from before v1.2.0). The cache holds public game data only, nothing from
your logs.
