# Changelog

All notable changes to this project are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), versions follow [Semantic Versioning](https://semver.org/).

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
