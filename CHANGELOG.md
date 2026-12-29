# Changelog

All notable changes to this project are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), versions follow [Semantic Versioning](https://semver.org/).

## [1.7.0] - 2026-12-29

### Added
- **Prestige reset:** Settings has a new button **I prestiged: forget old quest progress**. After a prestige the game resets
  the quests, but the old log files still say "done" for all of them, so the planner (and the room's badges) showed every quest
  as done. The button makes the planner ignore every log event and manual mark up to that moment; quests accepted or finished
  afterwards count again. Hideout levels and "any location" marks are kept. A room gets the new status at once.

## [1.6.0] - 2026-12-29

### Added
- **End route** button in route mode: when the raid is over it clears the whole plan (selected quests, spawn, extract, order,
  ticked stops and packing list; in a room for everybody) and reads the log again, so quests finished in the raid show up as
  done and nothing stays selected. **Esc** and **← Planning** still only go back and keep the plan.

## [1.5.0] - 2026-12-29

### Added
- **What to do:** the ⋯ menu of every quest in the quest list has a new button that shows what the quest asks for: all its
  objectives (optional ones marked) with the maps they are on. Loaded only on click (`GET /api/quest/<id>/info`).

## [1.4.0] - 2026-12-23

### Added
- **The Lab has a map picture** (first floor) instead of the coordinate grid. The drawing `Labs.svg` of the SVG map project
  (CC BY-NC-SA 4.0 like the other maps) is placed on the game coordinates with a measured position, see `docs/api.md`.
  Objectives on the other floors appear at their position on this plan. Click **Update data** once if the picture is missing.
- A map that tarkov.dev later lists with an SVG of its own uses that one instead of ours.

### Notes
- Labyrinth and Icebreaker still show the grid: there is no free drawing for them. The Tarkov wiki pictures were not used,
  they have no license information and no calibration.
## [1.3.1] - 2026-12-23

### Fixed
- **Packing list counted too little.** Items you plant or use up were counted with the maximum of all objectives, so three
  objectives "plant a WI-FI Camera" (The Walls Have Eyes) gave "1×". They now add up (3×), also across quests. Only things
  that are not used up (keys, markers such as the MS2000) stay at one. The quest cards were already right.
## [1.3.0] - 2026-12-23

### Changed
- **Hideout shows only the next level.** The planner assumes everything goes to max, one level after the other. Every station
  lists the items of its next level; "Level N built ✓" confirms it and moves on. The "up to level" choice is gone.
- Stations are grouped: ready to build, waiting for another station, at max level.
- "Collect the items for this level" marks the stations you are gathering for; the right side sums exactly those.

### Added
- Route mode: the found-in-raid items of the hideout upgrades you collect for are in a fold ("Hideout: find in raid"), closed by
  default so it takes no space.
## [1.2.0] - 2026-12-23

### Added
- **Hideout upgrades** (left side, *Hideout > Upgrades*). Enter the current level of each station (+/−, kept in `user/`), choose
  how far you want to build, and get the summed items of those upgrades: found in raid, buy/barter, build times and the
  requirements (stations to build first, trader levels and skills as hints). The found-in-raid items also appear in the raid plan.
- The game data now includes the hideout stations. Existing installations show a banner: one click on **Update data** loads it.
  The shipped `data/cache.json` already has it.
- `profile.json` holds the hideout levels (old files are upgraded automatically).

## [1.1.1] - 2026-12-23

### Fixed
- The planner no longer remembers the spawn and extract of the last time. They only count for the current run of the planner
  (like the ticked stops) and start empty after a restart. Inside a co-op room the room's plan decides anyway.

## [1.1.0] - 2026-12-23

### Added
- **One map for the whole room:** choosing a map moves everybody to it (with the room's plan). Players in route mode follow
  after leaving it. Players who click different maps at the same moment all end on the same one.
- **Ready queue on the start button:** "Start route ▶ 1/3 ready", "Ready ✓ 2/3", and when the last player is ready the route
  window opens for all. The names of who is ready are in the button's tooltip and in the Co-op panel. Changing the map or the plan
  cancels all ready marks; a player who leaves can complete the group. Alone in a room the button works as before.
- Joining a room takes over the room's map; the first player of a room publishes theirs.

### Changed
- A late answer for an older map no longer overwrites the newer one in the planner (`loadMap` ignores outdated answers).
- No server change: the co-op server of v1.0.0 works as is, no redeploy needed.

## [1.0.0] - 2026-12-22

### Added
- **Co-op button** in the planner: create or join a room by link. Everyone sees live the selected quests, spawn, extract and
  stop order per map, the ticked stops (also in route mode) and badges with the quest status of the others. Your own quest
  status comes from your log and is sent as started/done/failed only. "Clear ticks of this map" for the next raid.
- The planner rejoins its room after a restart and reconnects by itself when the connection drops.
- Landing page of the server behind a room link (explains how to join).
- Docker image, `docker-compose.yml` (Caddy with automatic HTTPS), `docker-compose.lan.yml` for a test in the home network and
  `docs/deploy.md`.
- `tests/e2e_coop.py`: drives two real planners and Chrome through a whole co-op session (run by hand).

### Changed
- The Content-Security-Policy of the local server allows the one co-op server saved in the settings, nothing else.
- Update checks use this repository instead of the original project (a newer version there would have replaced the co-op).
- Room keys may be up to 100 characters (stop ids are 49 characters long).
- The zip for friends leaves out the server files (`coop/`, `deploy/`, Docker files).

### Fixed
- A stray "null" appeared in the extract info and in the quest detail without a wiki link (`append(null)` in `app.js`).

## [0.2.0] - 2026-12-22

### Added
- Co-op server (`python -m coop`, aiohttp): rooms behind a secret link, WebSocket hub with live per-player quest status
  and shared state (last write wins, no room host), at most 5 players per room, rooms expire after 24 hours of
  inactivity, room creation is rate limited. Protocol in `docs/protocol.md`.
- `requirements.txt` (aiohttp, only for the server) and a CI step that installs it.

## [0.1.0] - 2026-12-22

### Added
- Project started as a fork of [tarkov-raid-planner](https://github.com/Colinad12/tarkov-raid-planner) v1.6.0
  (quest graph, map, route optimiser, wiki images). See `docs/design.md` for the co-op plan.
