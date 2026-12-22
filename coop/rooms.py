"""Room logic of the co-op server: members, per-player quest status, shared state, expiry.

No networking in here: the hub (hub.py) feeds messages in and sends the returned events out.
"""
import json
import re
import secrets
import time

MAX_MEMBERS = 5
MAX_NAME = 24
MAX_SHARED_KEYS = 200
MAX_KEY = 100  # "tick:<map>:<quest id>:<objective id>" is about 80 characters
MAX_VALUE_BYTES = 16 * 1024
MAX_QUESTS = 1000
QUEST_STATES = ("started", "done", "failed")
ROOM_TTL = 24 * 3600
MAX_ROOMS = 500

_CODE_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")


class RoomError(Exception):
    """A request the server refuses. `code` is machine readable and sent to the client."""

    def __init__(self, code, message=""):
        super().__init__(message or code)
        self.code = code


def valid_code(code):
    return isinstance(code, str) and bool(_CODE_RE.match(code))


def clean_name(name):
    name = " ".join(str(name or "").split())[:MAX_NAME]
    return name or "Player"


def _size(value):
    return len(json.dumps(value, separators=(",", ":")).encode("utf-8"))


class Member:
    def __init__(self, member_id, name):
        self.id = member_id
        self.name = name
        self.quests = {}  # quest id -> "started" | "done" | "failed"

    def public(self):
        return {"id": self.id, "name": self.name}


class Room:
    def __init__(self, code, now):
        self.code = code
        self.members = {}  # member id -> Member
        self.shared = {}  # key -> value, last write wins
        self.last_activity = now
        self._next_id = 1

    def join(self, name, now):
        if len(self.members) >= MAX_MEMBERS:
            raise RoomError("room_full", f"at most {MAX_MEMBERS} players per room")
        name = clean_name(name)
        taken = {m.name for m in self.members.values()}
        base, n = name, 2
        while name in taken:  # names are unique inside a room
            suffix = f" {n}"
            name = base[:MAX_NAME - len(suffix)] + suffix
            n += 1
        member = Member(self._next_id, name)
        self._next_id += 1
        self.members[member.id] = member
        self.last_activity = now
        return member

    def leave(self, member_id, now):
        member = self.members.pop(member_id, None)
        if member is not None:
            self.last_activity = now
        return member

    def snapshot(self, member_id):
        """What a client receives right after joining."""
        return {
            "type": "welcome",
            "you": member_id,
            "members": [m.public() for m in self.members.values()],
            "quests": {str(m.id): m.quests for m in self.members.values()},
            "shared": self.shared,
        }

    def handle(self, member_id, msg, now):
        """Applies one client message. Returns the event to broadcast to the whole room (or None)."""
        member = self.members.get(member_id)
        if member is None:
            raise RoomError("not_in_room")
        kind = msg.get("type") if isinstance(msg, dict) else None
        if kind == "quests":
            event = self._set_quests(member, msg.get("states"))
        elif kind == "set":
            event = self._set_shared(member, msg.get("key"), msg.get("value"))
        else:
            raise RoomError("bad_message", "unknown message type")
        self.last_activity = now
        return event

    def _set_quests(self, member, states):
        if not isinstance(states, dict) or len(states) > MAX_QUESTS:
            raise RoomError("bad_quests")
        for quest_id, state in states.items():
            if not isinstance(quest_id, str) or not 0 < len(quest_id) <= MAX_KEY or state not in QUEST_STATES:
                raise RoomError("bad_quests")
        member.quests = dict(states)
        return {"type": "quests", "member": member.id, "states": member.quests}

    def _set_shared(self, member, key, value):
        if not isinstance(key, str) or not 0 < len(key) <= MAX_KEY:
            raise RoomError("bad_key")
        if value is None:  # null removes the key
            self.shared.pop(key, None)
            return {"type": "set", "key": key, "value": None, "by": member.id}
        if _size(value) > MAX_VALUE_BYTES:
            raise RoomError("value_too_large")
        if key not in self.shared and len(self.shared) >= MAX_SHARED_KEYS:
            raise RoomError("too_many_keys")
        self.shared[key] = value
        return {"type": "set", "key": key, "value": value, "by": member.id}


class Registry:
    def __init__(self, ttl=ROOM_TTL, max_rooms=MAX_ROOMS, clock=time.monotonic):
        self.ttl = ttl
        self.max_rooms = max_rooms
        self.clock = clock
        self.rooms = {}

    def create(self):
        self.expire()
        if len(self.rooms) >= self.max_rooms:
            raise RoomError("too_many_rooms", "the server is full, try again later")
        code = secrets.token_urlsafe(16)  # 128 bits: the link is the only secret
        self.rooms[code] = Room(code, self.clock())
        return self.rooms[code]

    def get(self, code):
        room = self.rooms.get(code) if valid_code(code) else None
        if room is not None and self.clock() - room.last_activity > self.ttl:
            del self.rooms[code]
            return None
        return room

    def expire(self):
        """Removes idle rooms and returns them, so the hub can close their connections."""
        now = self.clock()
        dead = [r for r in self.rooms.values() if now - r.last_activity > self.ttl]
        for room in dead:
            del self.rooms[room.code]
        return dead
