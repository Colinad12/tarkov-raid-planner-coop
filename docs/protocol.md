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

Close codes: `4404` room not found, `4409` room full (at most 5 players), `4410` room expired, `4400` hello missing or invalid.
Names are made unique inside a room (`Alex`, `Alex 2`).
