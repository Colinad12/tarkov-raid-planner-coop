# Co-op design

Goal: several players plan raids together in a shared room and see live what the others tick off
(quests, stops, route). The planner logic (quest graph, map, route, wiki images) is inherited from
tarkov-raid-planner v1.6.0.

## Decisions

| Topic | Decision |
|---|---|
| Quest status | The **local planner** reads the game logs on the player's PC and pushes only the quest status to the room. No log upload. Manual ticking stays possible. |
| Access | Secret room link (long random code). No logins. Rooms expire after inactivity (default 24 h). |
| Stack | Python server with WebSocket (aiohttp, chosen at M1; see `protocol.md`). The standard-library-only rule of the local planner does not apply to the server. |
| Deployment | Docker image plus `docker-compose.yml`, reverse proxy (Caddy or nginx) in front for HTTPS on the user's domain. |
| Shared decisions | No room host. All members are equal and may change the shared route and selection (last write wins). |
| Room size | At most 5 players per room. |
| Server access | Image, compose file and guide are built here; deploying is done by the user (credentials never shared in chat). |

## Architecture sketch

- `server/`: room registry, WebSocket hub, serves the web UI. State per room is held in memory
  (members, per-player quest status, shared selections, route); optional persistence is out of scope for v0.
- Local planner (existing code) gets a "co-op" switch: connects to a room URL, sends its quest status
  whenever the log parser sees a change.
- Web UI: existing UI plus a member list and live updates of the shared state.

## Milestones

1. **M0** Fork baseline, tests green (done).
2. **M1** Room + WebSocket hub, shared tick state, rooms expire, tests (done, v0.2.0).
3. **M2** UI: join by link, member list, live ticks and route.
4. **M3** Local planner pushes quest status from logs.
5. **M4** Dockerfile, compose, Caddy example, deployment guide.

## Open questions

- Rate limits and room creation limits on a public server.
