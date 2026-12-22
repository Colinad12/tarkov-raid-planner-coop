import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import logparser  # noqa: E402

MECHANIC = "5a7c2eca46aef81a7ca2145d"


def chat(ts, mtype, quest, suffix, dt, text="quest started", dialog=MECHANIC):
    """Nachbildung eines echten ChatMessageReceived-Eintrags, IDs anonymisiert."""
    body = {"type": "new_message", "eventId": "<EVENT_ID>", "dialogId": dialog,
            "message": {"_id": "<MSG_ID>", "uid": dialog, "type": mtype, "dt": dt,
                        "text": text, "templateId": f"{quest} {suffix}"}}
    return (f"{ts}|1.3.5.1.49322|Info|push-notifications|Got notification | ChatMessageReceived\n"
            + json.dumps(body, indent=2) + "\n")


NOISE = ("2025-03-12 20:18:52.979|1.3.5.1.49322|Info|push-notifications|"
         "LobbyNotificationsChannel: establishing lobby websocket\n"
         "2025-03-14 20:13:36.961|1.3.5.1.49322|Info|push-notifications|Got notification | GroupMatchInviteSend\n"
         '{\n  "type": "groupMatchInviteSend",\n  "from": "<AID>"\n}\n')


class ParseEvents(unittest.TestCase):
    def parse(self, text):
        return logparser.parse_events(text.encode("utf-8"))

    def test_started_and_done(self):
        text = (chat("2025-03-13 20:10:41.870", 10, "aaa", "description", 100)
                + chat("2025-03-13 20:11:00.000", 12, "bbb", "successMessageText", 200))
        events, _, skipped = self.parse(text)
        self.assertEqual([(e["q"], e["s"]) for e in events], [("aaa", "started"), ("bbb", "done")])
        self.assertEqual(skipped, 0)

    def test_text_field_is_ignored(self):
        # On hand-ins the real log also says "quest started".
        events, _, _ = self.parse(chat("2025-03-12 20:58:05.494", 12, "ccc", "successMessageText", 5))
        self.assertEqual(events[0]["s"], "done")

    def test_fail_message(self):
        events, _, _ = self.parse(chat("2025-03-12 20:58:05.494", 11, "ddd", "failMessageText", 5))
        self.assertEqual(events[0]["s"], "failed")

    def test_ignores_other_message_types_and_notifications(self):
        text = (NOISE + chat("2025-03-12 20:58:05.494", 4, "eee", "0", 5)
                + chat("2025-03-12 20:58:06.494", 2, "eee", "0", 6))
        events, _, skipped = self.parse(text)
        self.assertEqual(events, [])
        self.assertEqual(skipped, 0)

    def test_incomplete_last_block_is_retried(self):
        full = chat("2025-03-13 20:10:41.870", 10, "aaa", "description", 100)
        second = chat("2025-03-13 20:10:42.870", 10, "bbb", "description", 101)
        data = (full + second[: len(second) // 2]).encode()
        events, until, _ = logparser.parse_events(data)
        self.assertEqual([e["q"] for e in events], ["aaa"])
        self.assertEqual(until, len(full.encode()))
        # At the next sync the block is complete.
        rest = (full + second).encode()[until:]
        events, until2, _ = logparser.parse_events(rest, until)
        self.assertEqual([e["q"] for e in events], ["bbb"])
        self.assertEqual(until2, len((full + second).encode()))

    def test_broken_middle_block_is_skipped_not_fatal(self):
        broken = ("2025-03-13 20:10:00.000|1.3.5.1.49322|Info|push-notifications|"
                  "Got notification | ChatMessageReceived\n{ kaputt\n")
        text = broken + chat("2025-03-13 20:10:41.870", 10, "aaa", "description", 100)
        events, _, skipped = self.parse(text)
        self.assertEqual(len(events), 1)
        self.assertEqual(skipped, 1)


class SyncAndStatus(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.logs = os.path.join(self.tmp.name, "Logs")
        self.cache = os.path.join(self.tmp.name, "cache.json")

    def session(self, name, push_text, pve=10, pvp=2):
        folder = os.path.join(self.logs, f"log_{name}_1.3.5.1.49322")
        os.makedirs(folder, exist_ok=True)
        push = os.path.join(folder, f"{name} push-notifications_000.log")
        with open(push, "w", encoding="utf-8") as handle:
            handle.write(push_text)
        with open(os.path.join(folder, f"{name} backend_000.log"), "w", encoding="utf-8") as handle:
            handle.write("https://gw-pve.escapefromtarkov.com/x\n" * pve
                         + "https://gw-pvp.escapefromtarkov.com/x\n" * pvp)
        return push

    def test_last_event_wins_across_sessions(self):
        self.session("2025.03.12_18-20-10", chat("2025-03-12 20:58:05.000", 10, "q1", "description", 100))
        self.session("2025.03.13_16-47-52", chat("2025-03-13 20:58:05.000", 12, "q1", "successMessageText", 300))
        cache, _ = logparser.sync(self.logs, self.cache)
        self.assertEqual(logparser.derive_status(cache)["q1"]["status"], "done")

    def test_pvp_sessions_are_ignored_in_pve_mode(self):
        self.session("2025.03.12_18-20-10", chat("2025-03-12 20:58:05.000", 10, "q1", "description", 100))
        self.session("2025.03.13_16-47-52", chat("2025-03-13 20:58:05.000", 12, "q1", "successMessageText", 300),
                     pve=1, pvp=9)
        cache, _ = logparser.sync(self.logs, self.cache)
        self.assertEqual(logparser.derive_status(cache, "pve")["q1"]["status"], "started")
        self.assertEqual(logparser.derive_status(cache, "pvp")["q1"]["status"], "done")

    def test_incremental_reads_only_new_data(self):
        push = self.session("2025.03.13_16-47-52", chat("2025-03-13 20:00:00.000", 10, "q1", "description", 100))
        _, first = logparser.sync(self.logs, self.cache)
        self.assertEqual((first["read"], first["new_events"]), (1, 1))
        _, unchanged = logparser.sync(self.logs, self.cache)
        self.assertEqual(unchanged["read"], 0)
        with open(push, "a", encoding="utf-8") as handle:
            handle.write(chat("2025-03-13 20:05:00.000", 10, "q2", "description", 200))
        cache, grown = logparser.sync(self.logs, self.cache)
        self.assertEqual((grown["read"], grown["new_events"]), (1, 1))
        self.assertEqual(set(logparser.derive_status(cache)), {"q1", "q2"})

    def test_replaced_smaller_file_is_reread(self):
        push = self.session("2025.03.13_16-47-52", chat("2025-03-13 20:00:00.000", 10, "q1", "description", 100)
                            + chat("2025-03-13 20:01:00.000", 10, "q2", "description", 101))
        logparser.sync(self.logs, self.cache)
        with open(push, "w", encoding="utf-8") as handle:
            handle.write(chat("2025-03-13 20:00:00.000", 10, "q3", "description", 150))
        cache, _ = logparser.sync(self.logs, self.cache)
        self.assertEqual(set(logparser.derive_status(cache)), {"q3"})

    def test_session_folder_without_leading_zero_in_hour(self):
        # Real folder name: log_2025.03.13_0-12-09_1.3.5.1.49322
        self.session("2025.03.13_0-12-09", chat("2025-03-13 20:01:13.000", 12, "q1", "successMessageText", 100))
        self.session("2025.03.13_16-47-52", chat("2025-03-13 20:00:00.000", 10, "q2", "description", 200))
        cache, stats = logparser.sync(self.logs, self.cache)
        self.assertEqual(stats["files"], 2)
        self.assertEqual(set(logparser.derive_status(cache)), {"q1", "q2"})
        sessions = [session for session, _ in logparser.find_push_logs(self.logs)]
        self.assertEqual(sessions, ["2025.03.13_00-12-09", "2025.03.13_16-47-52"])

    def test_cache_contains_no_account_data(self):
        self.session("2025.03.13_16-47-52", NOISE + chat("2025-03-13 20:00:00.000", 10, "q1", "description", 100))
        logparser.sync(self.logs, self.cache)
        with open(self.cache, encoding="utf-8") as handle:
            text = handle.read()
        self.assertNotIn("<AID>", text)
        self.assertNotIn("eventId", text)


if __name__ == "__main__":
    unittest.main()
