# Changelog

All notable changes to this project are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), versions follow [Semantic Versioning](https://semver.org/).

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
