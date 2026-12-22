import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from coop import rooms  # noqa: E402


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class RoomTests(unittest.TestCase):
    def setUp(self):
        self.room = rooms.Room("c" * 22, 0)

    def test_join_assigns_ids_and_unique_names(self):
        a = self.room.join("Alex", 0)
        b = self.room.join("Alex", 0)
        self.assertNotEqual(a.id, b.id)
        self.assertEqual((a.name, b.name), ("Alex", "Alex 2"))

    def test_name_is_cleaned_and_defaulted(self):
        self.assertEqual(self.room.join("  a   b  ", 0).name, "a b")
        self.assertEqual(self.room.join("", 0).name, "Player")
        self.assertEqual(self.room.join("x" * 100, 0).name, "x" * rooms.MAX_NAME)

    def test_at_most_five_players(self):
        for i in range(5):
            self.room.join(f"p{i}", 0)
        with self.assertRaises(rooms.RoomError) as ctx:
            self.room.join("sixth", 0)
        self.assertEqual(ctx.exception.code, "room_full")

    def test_slot_frees_up_after_leaving(self):
        members = [self.room.join(f"p{i}", 0) for i in range(5)]
        self.room.leave(members[2].id, 0)
        self.assertEqual(self.room.join("new", 0).name, "new")

    def test_ids_are_never_reused(self):
        a = self.room.join("a", 0)
        self.room.leave(a.id, 0)
        self.assertNotEqual(self.room.join("b", 0).id, a.id)

    def test_quests_are_per_member(self):
        a, b = self.room.join("a", 0), self.room.join("b", 0)
        event = self.room.handle(a.id, {"type": "quests", "states": {"q1": "done"}}, 5)
        self.assertEqual(event, {"type": "quests", "member": a.id, "states": {"q1": "done"}})
        self.room.handle(b.id, {"type": "quests", "states": {"q2": "started"}}, 5)
        snap = self.room.snapshot(b.id)
        self.assertEqual(snap["quests"], {str(a.id): {"q1": "done"}, str(b.id): {"q2": "started"}})

    def test_quests_replace_the_previous_status(self):
        a = self.room.join("a", 0)
        self.room.handle(a.id, {"type": "quests", "states": {"q1": "done"}}, 0)
        self.room.handle(a.id, {"type": "quests", "states": {"q2": "started"}}, 0)
        self.assertEqual(a.quests, {"q2": "started"})

    def test_bad_quest_data_is_refused(self):
        a = self.room.join("a", 0)
        for states in (None, [], {"q": "weird"}, {"": "done"}, {"q" * 300: "done"}, {1: "done"}):
            with self.assertRaises(rooms.RoomError, msg=repr(states)):
                self.room.handle(a.id, {"type": "quests", "states": states}, 0)
        with self.assertRaises(rooms.RoomError):
            self.room.handle(a.id, {"type": "quests", "states": {f"q{i}": "done" for i in range(rooms.MAX_QUESTS + 1)}}, 0)
        self.assertEqual(a.quests, {})

    def test_shared_state_last_write_wins(self):
        a, b = self.room.join("a", 0), self.room.join("b", 0)
        self.room.handle(a.id, {"type": "set", "key": "route", "value": [1, 2]}, 0)
        event = self.room.handle(b.id, {"type": "set", "key": "route", "value": [2, 1]}, 0)
        self.assertEqual(event["by"], b.id)
        self.assertEqual(self.room.shared, {"route": [2, 1]})

    def test_null_removes_a_shared_key(self):
        a = self.room.join("a", 0)
        self.room.handle(a.id, {"type": "set", "key": "k", "value": 1}, 0)
        event = self.room.handle(a.id, {"type": "set", "key": "k", "value": None}, 0)
        self.assertEqual(event["value"], None)
        self.assertEqual(self.room.shared, {})

    def test_shared_limits(self):
        a = self.room.join("a", 0)
        bad = [{"type": "set", "key": "", "value": 1}, {"type": "set", "key": "k" * (rooms.MAX_KEY + 1), "value": 1},
               {"type": "set", "key": 5, "value": 1},
               {"type": "set", "key": "big", "value": "x" * rooms.MAX_VALUE_BYTES}]
        for msg in bad:
            with self.assertRaises(rooms.RoomError, msg=repr(msg)):
                self.room.handle(a.id, msg, 0)
        for i in range(rooms.MAX_SHARED_KEYS):
            self.room.handle(a.id, {"type": "set", "key": f"k{i}", "value": i}, 0)
        with self.assertRaises(rooms.RoomError) as ctx:
            self.room.handle(a.id, {"type": "set", "key": "one-too-many", "value": 1}, 0)
        self.assertEqual(ctx.exception.code, "too_many_keys")
        # overwriting an existing key is still fine when the room is full of keys
        self.room.handle(a.id, {"type": "set", "key": "k0", "value": "new"}, 0)

    def test_unknown_message_and_unknown_member(self):
        a = self.room.join("a", 0)
        for msg in ({"type": "nope"}, [], "text", None):
            with self.assertRaises(rooms.RoomError):
                self.room.handle(a.id, msg, 0)
        with self.assertRaises(rooms.RoomError):
            self.room.handle(999, {"type": "quests", "states": {}}, 0)

    def test_activity_is_recorded_only_for_real_messages(self):
        a = self.room.join("a", 100)
        self.assertEqual(self.room.last_activity, 100)
        self.room.handle(a.id, {"type": "set", "key": "k", "value": 1}, 200)
        self.assertEqual(self.room.last_activity, 200)
        with self.assertRaises(rooms.RoomError):
            self.room.handle(a.id, {"type": "bad"}, 300)
        self.assertEqual(self.room.last_activity, 200)


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.registry = rooms.Registry(ttl=100, max_rooms=2, clock=self.clock)

    def test_codes_are_long_random_and_valid(self):
        a, b = self.registry.create(), self.registry.create()
        self.assertNotEqual(a.code, b.code)
        self.assertTrue(rooms.valid_code(a.code))
        self.assertGreaterEqual(len(a.code), 22)

    def test_unknown_or_malformed_codes(self):
        for code in ("nope", "", None, "x" * 22, "../etc/passwd" + "a" * 20, "a b" * 10):
            self.assertIsNone(self.registry.get(code))

    def test_idle_rooms_expire(self):
        room = self.registry.create()
        self.clock.now += 101
        self.assertIsNone(self.registry.get(room.code))
        self.assertNotIn(room.code, self.registry.rooms)

    def test_activity_keeps_a_room_alive(self):
        room = self.registry.create()
        member = room.join("a", self.clock())
        self.clock.now += 80
        room.handle(member.id, {"type": "set", "key": "k", "value": 1}, self.clock())
        self.clock.now += 80
        self.assertIs(self.registry.get(room.code), room)

    def test_expire_returns_the_dead_rooms(self):
        old = self.registry.create()
        self.clock.now += 60
        fresh = self.registry.create()
        self.clock.now += 60
        self.assertEqual(self.registry.expire(), [old])
        self.assertEqual(list(self.registry.rooms), [fresh.code])

    def test_room_limit_and_recovery_after_expiry(self):
        self.registry.create()
        self.registry.create()
        with self.assertRaises(rooms.RoomError) as ctx:
            self.registry.create()
        self.assertEqual(ctx.exception.code, "too_many_rooms")
        self.clock.now += 101
        self.registry.create()


if __name__ == "__main__":
    unittest.main()
