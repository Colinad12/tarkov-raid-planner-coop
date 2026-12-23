# Co-op protocol

Server: `python -m coop [--host 127.0.0.1] [--port 8780] [--trust-proxy]` (needs `pip install -r requirements.txt`).
`--trust-proxy` reads the client address from the last `X-Forwarded-For` entry; use it only behind your own reverse proxy.

## HTTP

| Request | Answer |
|---|---|
| `POST /api/rooms` | `{"code": "<22 chars>", "path": "/r/<code>"}`. 429 `rate_limited` after 10 rooms per address and hour, 503 `too_many_rooms` when the server holds 500 rooms. |
| `GET /healthz` | `{"ok": true, "rooms": n}` |
| `GET /ws/<code>` | WebSocket upgrade |

The code is 128 random bits and the only secret: whoever has the link can join. A room is deleted after 24 hours without a
client message (heartbeats do not count) and its connections are closed.

## WebSocket (JSON text messages, at most 64 KiB)

The first client message must be `{"type": "hello", "name": "..."}` within 10 seconds.

Client to server:

| Message | Meaning |
|---|---|
| `{"type": "quests", "states": {"<quest id>": "started" \| "done" \| "failed"}}` | Replaces the sender's own quest status (at most 1000 entries). |
| `{"type": "set", "key": "...", "value": <json>}` | Writes shared state, last write wins. `null` deletes the key. Key up to 100 characters, value up to 16 KiB, 200 keys per room. |

Server to client (every event goes to the whole room, the sender included, so all clients apply the same events):

| Message | Meaning |
|---|---|
| `{"type": "welcome", "you": id, "members": [{id, name}], "quests": {"<member id>": {...}}, "shared": {...}}` | Full state after joining. |
| `{"type": "joined", "member": {id, name}}` / `{"type": "left", "member": id}` | Member list changes. |
| `{"type": "quests", "member": id, "states": {...}}` | A member's new quest status. |
| `{"type": "set", "key": ..., "value": ..., "by": id}` | A shared value changed. |
| `{"type": "error", "code": "..."}` | The last message was refused (`bad_json`, `bad_message`, `bad_quests`, `bad_key`, `value_too_large`, `too_many_keys`). The socket stays open. |

## Shared keys used by the planner (conventions, the server treats them all alike)

| Key | Value | Meaning |
|---|---|---|
| `map` | map key, e.g. `"customs"` | The room's current map. Every client switches to it when it changes (not while in route mode, then after leaving it). Only a click on the map list writes it. |
| `plan:<map>` | `{sel, spawn, extract, order}` | Selected quests, spawn, extract and stop order of that map. Removed when nothing is selected. |
| `tick:<map>:<stop id>` | `true` | Ticked stop. |
| `ready:<member id>` | `{map, plan}` | "I am ready": the map and the JSON text of `plan:<map>` the player saw. A mark only counts while both are unchanged, so any change of map or plan cancels all marks. Removed by its owner, and by the other clients when the owner leaves. |

Ready queue: when every current member has a valid `ready` mark, each client opens the route window by itself, removes its own mark
and waits for a possibly still loading map and plan first. A player who leaves can complete the group. The server needs no knowledge of
any of this, so older servers work with newer planners.

Close codes: `4404` room not found, `4409` room full (at most 5 players), `4410` room expired, `4400` hello missing or invalid.
Names are made unique inside a room (`Alex`, `Alex 2`).
