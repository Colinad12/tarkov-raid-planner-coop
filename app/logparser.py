"""Reads quest events from the push-notifications logs of Escape from Tarkov.

BREAKS ON PATCHES FIRST: header format, message.type values and templateId suffixes
are described in docs/log-format.md and were verified against EFT 1.3.5.1.49322.

Only quest id, event type, time and trader id are stored, never account ids
or any other content of the messages.
"""
import json
import os
import re

CACHE_VERSION = 1

# Header line of every log entry, e.g. "2025-03-13 20:12:03.123|1.3.5.1.49322|Info|push-notifications|..."
_HEADER = re.compile(rb"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d+\|[^\r\n]*", re.MULTILINE)
_NOTIFICATION = re.compile(rb"\|Got notification \| (\w+)\s*$")

# (message.type, templateId-Suffix) -> Status
_EVENT_KINDS = {
    (10, "description"): "started",
    (12, "successMessageText"): "done",
    (11, "failMessageText"): "failed",  # never seen in the log so far
}

# The hour sometimes has no leading zero: "log_2025.03.13_0-12-09_1.3.5.1.49322"
_SESSION_DIR = re.compile(r"^log_(\d{4}\.\d\d\.\d\d)_(\d{1,2})-(\d\d)-(\d\d)_")


def find_push_logs(log_dir):
    """Returns (session, path) for all push-notifications_*.log files, sorted by session.

    The session id is the folder name with a two-digit hour so that it sorts correctly as text.
    """
    found = []
    for entry in os.listdir(log_dir):
        match = _SESSION_DIR.match(entry)
        session_path = os.path.join(log_dir, entry)
        if not match or not os.path.isdir(session_path):
            continue
        day, hour, minute, second = match.groups()
        session = f"{day}_{int(hour):02d}-{minute}-{second}"
        for name in sorted(os.listdir(session_path)):
            if "push-notifications_" in name and name.endswith(".log"):
                found.append((session, os.path.join(session_path, name)))
    return sorted(found)


def detect_mode(session_dir):
    """'pve' or 'pvp', by majority of the gateway hosts in the backend log of the session."""
    pve = pvp = 0
    for name in os.listdir(session_dir):
        if "backend_" in name and name.endswith(".log"):
            with open(os.path.join(session_dir, name), "rb") as handle:
                data = handle.read()
            pve += data.count(b"gw-pve.")
            pvp += data.count(b"gw-pvp.")
    if pve == pvp == 0:
        return None
    return "pve" if pve >= pvp else "pvp"


def parse_events(data, base_offset=0):
    """Parst Logbytes ab einem Eintragsanfang.

    Returns (events, parsed_until, skipped). parsed_until is the absolute byte offset
    behind the last completely read entry. An incomplete last
    notification block stays in front of it and is read again at the next sync.
    """
    starts = [m.start() for m in _HEADER.finditer(data)]
    events, skipped = [], 0
    parsed_until = base_offset
    for i, start in enumerate(starts):
        is_last = i == len(starts) - 1
        end = starts[i + 1] if not is_last else len(data)
        block = data[start:end]
        header_end = block.find(b"\n")
        header = block[: header_end if header_end >= 0 else len(block)].rstrip(b"\r")
        notification = _NOTIFICATION.search(header)
        if notification is None:
            if is_last and header_end < 0:
                break  # header line not completely written yet
            parsed_until = base_offset + end
            continue
        body = block[header_end + 1:] if header_end >= 0 else b""
        try:
            payload = json.loads(body.decode("utf-8", "replace"))
        except ValueError:
            if is_last:
                break  # half-written block at the end of the file
            skipped += 1
            parsed_until = base_offset + end
            continue
        parsed_until = base_offset + end
        if notification.group(1) != b"ChatMessageReceived":
            continue
        event = _quest_event(payload, base_offset + start)
        if event:
            events.append(event)
    return events, parsed_until, skipped


def _quest_event(payload, offset):
    message = payload.get("message") if isinstance(payload, dict) else None
    if not isinstance(message, dict):
        return None
    template = str(message.get("templateId", "")).split(" ", 1)
    kind = _EVENT_KINDS.get((message.get("type"), template[1] if len(template) == 2 else ""))
    if kind is None or not isinstance(message.get("dt"), int):
        return None
    return {"q": template[0], "s": kind, "dt": message["dt"],
            "trader": payload.get("dialogId", ""), "off": offset}


def load_cache(path):
    try:
        with open(path, encoding="utf-8") as handle:
            cache = json.load(handle)
        if cache.get("version") == CACHE_VERSION:
            return cache
    except (OSError, ValueError):
        pass
    return {"version": CACHE_VERSION, "files": {}}


def save_cache(path, cache):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(cache, handle)
    os.replace(tmp, path)


def sync(log_dir, cache_path):
    """Incremental sync. Reads only new or grown files, starting at the stored offset.

    Returns (cache, stats). The cache holds per file the offset, size, mtime, mode
    and the parsed quest events.
    """
    cache = load_cache(cache_path)
    files = cache["files"]
    stats = {"files": 0, "read": 0, "skipped_blocks": 0, "new_events": 0}
    present = set()
    for session, path in find_push_logs(log_dir):
        present.add(path)
        stats["files"] += 1
        info = os.stat(path)
        entry = files.get(path)
        if entry and entry["size"] == info.st_size and entry["mtime"] == info.st_mtime:
            continue
        if entry is None or info.st_size < entry["offset"]:
            entry = {"session": session, "offset": 0, "events": []}  # new or replaced
        with open(path, "rb") as handle:
            handle.seek(entry["offset"])
            data = handle.read()
        events, parsed_until, skipped = parse_events(data, entry["offset"])
        entry.update(offset=parsed_until, size=info.st_size, mtime=info.st_mtime,
                     mode=detect_mode(os.path.dirname(path)))
        entry["events"].extend(events)
        files[path] = entry
        stats["read"] += 1
        stats["skipped_blocks"] += skipped
        stats["new_events"] += len(events)
    for path in set(files) - present:
        del files[path]  # session folder was deleted
    save_cache(cache_path, cache)
    return cache, stats


def derive_status(cache, mode="pve", since=0):
    """Last event per quest. Sorted by (dt, session, offset). Only sessions in the chosen mode.
    Events before "since" (Unix seconds) are ignored: a prestige resets the quests, but the old log files stay."""
    latest = {}
    for entry in cache["files"].values():
        if entry.get("mode") not in (mode, None):
            continue
        for event in entry["events"]:
            if event["dt"] < since:
                continue
            key = (event["dt"], entry["session"], event["off"])
            if event["q"] not in latest or key > latest[event["q"]][0]:
                latest[event["q"]] = (key, event)
    return {quest: {"status": ev["s"], "dt": ev["dt"], "trader": ev["trader"]}
            for quest, (_, ev) in latest.items()}


def log_stand(cache):
    """Time (mtime) of the most recently changed log file that was read, for the status display."""
    times = [e["mtime"] for e in cache["files"].values()]
    return max(times) if times else None
