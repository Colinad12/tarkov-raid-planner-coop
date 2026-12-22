# Log format: quest events in `push-notifications_*.log`

> **Breaks on patches first.** Everything here is based on logs of EFT 1.3.5.1.49322
> (several sessions). After a game patch, check again against real files.

## Where to find it

```
<log folder>\log_<YYYY.MM.DD>_<HH-MM-SS>_<version>\<YYYY.MM.DD_HH-MM-SS_version> push-notifications_000.log
```

- One sub folder per game session. Every file only contains the events of its own session.
- The hour in the folder name can lack a leading zero (`log_2025.03.13_0-12-09_...`).
- Search with the pattern `*push-notifications_*.log`, not only `_000` (rotation is possible).
- The current session grows while the game runs. Parsers must cope with a half-written block at the end of the file.

## Structure of the file

An event consists of a header line and a multi-line JSON block:

```
2025-03-13 20:12:03.123|1.3.5.1.49322|Info|push-notifications|Got notification | ChatMessageReceived
{
  "type": "new_message",
  "eventId": "<EVENT_ID>",
  "dialogId": "5a7c2eca46aef81a7ca2145d",
  "message": {
    "_id": "<MSG_ID>",
    "uid": "5a7c2eca46aef81a7ca2145d",
    "type": 10,
    "dt": 1741699483,
    "text": "quest started",
    "templateId": "5ac346a886f7744e1b083d67 description",
    ...
  }
}
```

Other header lines without quest meaning (ignore): `GroupMatch*`, `UserConfirmed`,
`UserRoomStarted`, `RagfairOfferSold`, `ExpansionsAccountBonusesAdded`,
`LobbyNotificationsChannel: ...`.

## Quest events

Quest events are `ChatMessageReceived` with `message.type` in {10, 11, 12}.

| `message.type` | `templateId` suffix   | Meaning          | Seen in the log |
|---------------:|-----------------------|------------------|-----------------|
| 10             | `description`         | quest accepted   | 83x             |
| 12             | `successMessageText`  | quest handed in  | 7x              |
| 11             | `failMessageText`     | quest failed     | 0x (assumed from the game's message scheme, unchecked) |
| 2, 4           | `0`                   | not quest related | ignore         |

Fields:

- **Quest id** = first token of `message.templateId` (`"<questId> <suffix>"`).
- **Trader** = `dialogId` (same as `message.uid`). Only a cross-check against the API, not used for assignment.
- **Time** = `message.dt` (Unix seconds). The time in the header line differs by about 1 s.
- **Ignore `text`.** Type 12 messages also say `"quest started"`.
- `items.data[]` holds rewards. Irrelevant for the planner and contains internal ids.

Trader ids (dialogId): Prapor `54cb50c76803fa8b248b4571`, Therapist `54cb57776803fa99248b456e`,
Skier `58330581ace78e27b8b10cee`, Peacekeeper `5935c25fb3acc3127c3d8cd9`,
Mechanic `5a7c2eca46aef81a7ca2145d`, Ragman `5ac3b934156ae10c4430e83c`, Jaeger `5c0647fdd443bc2504c2d371`.

## What is NOT in the log (checked)

All log types (`backend`, `application`, `output`, `errors`, `network-messages`) were searched for
`"qid"`, `AvailableForStart`, `AvailableForFinish`, `MarkedAsFailed` and `"status": <number>`: **0 hits**.

- `backend_*.log` only lists URLs and times (`/client/quest/getMainQuestsList`), never the response.
- `output_*.log` / `errors_*.log` contain quest stack traces (`Quest with id ... wasn't found! Side = Pmc`),
  no status values.

Consequences:

1. **The state "objectives done" cannot be derived from the logs.** There is no event for it.
   It can only be set by hand (override in `profile.json`).
2. **"Available" never appears in the log.** It is computed from prerequisites, level and the extra requirements below.
3. Progress of single objectives (e.g. 3/5 kills) is not in the log.
4. The log only reaches back as far as the oldest session folder that still exists (about four days here). Quests
   accepted or finished before that are invisible.

## Game mode

All sessions use `gw-pve.escapefromtarkov.com` (244-1232 requests per session). Each session has only 2 `gw-pvp`
requests (`/client/game/mode`, mode query). PvE and PvP have separate quest progress.
The parser determines the mode per session from its `backend_*.log` (majority of the `gw-pve`/`gw-pvp` hosts)
and filters by the mode chosen in `config.json`.

## Parser rules

1. **Blocks, not a regex over the whole file.** Split at header lines
   `^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d+\|.*\|Got notification \| (\w+)$` and parse the body with `json.loads`.
   If parsing the **last** block fails it counts as incomplete: put the offset in front of that block and read it
   again at the next sync. Errors in a middle block are skipped and counted, never fatal.
2. **Classify only by `message.type` + suffix** (table above). Ignore unknown combinations.
3. **Sorting:** `message.dt`, then session folder (timestamp in the name), then byte offset.
4. **Last event wins:** per quest the event with the largest sort key counts.
   10 -> `active`, 12 -> `done`, 11 -> `failed`. Duplicate events (same quest id + type + `dt`) are harmless.
5. **Incremental:** per file store path, mtime, size and the **byte offset of the last completely read block**.
   Same size as stored: skip. Bigger: continue at the offset. Smaller (rotated/replaced): read completely again and
   rebuild the events of that file.
6. **Backward inference (most important rule for gaps).** Every quest with a known state implies that its
   `taskRequirements` were met, recursively. Depending on the status list of the requirement (`app/quests.py: infer`):
   - exactly `["complete"]` -> prerequisite **done (derived)**
   - contains `"active"` (`["active"]`, `["active","complete"]`) -> prerequisite **at least accepted**, never "available"
   - `["complete","failed"]` -> prerequisite **closed** (done or failed), not available
   - `["failed"]` -> prerequisite **failed**

   Derived states are weaker than real events and weaker than overrides. With contradicting inference the more
   informative state wins (done > failed > closed > at least accepted).
   **Limit:** inference only finds quests that have an accepted follow-up quest in the log. Old quests at the end of
   a chain without a follow-up in the log stay invisible.
7. **Order of the sources:** manual override (`profile.json`) > real log event > backward inference > computed.
   **Exception:** every override carries the time `ts` of its mark. A log event with `dt > ts` is newer and replaces
   the override (typical: "objectives done" by click in a raid, then the hand-in at the trader). The sync never
   changes `profile.json`. Overrides without `ts` always count.
8. **Unknown quest ids** (not in the API cache) are not shown in the quest lists but are mentioned in a note.
   Brand-new quests can be missing in the data for a while.

## Which quests are "available" (rules of the planner)

A quest without any log event is only listed as **available, not accepted** if all of this holds: the other faction
is not required, all prerequisites are met (log, derived or marked), no mutually exclusive quest is done, the PMC level
fits, **and it has no extra requirements**. Quests with `otherRequirements` (story or trader progress such as
`globalVariable` or `dialogue`) or `traderRequirements` (loyalty level) go to "probably not available yet", because the
log cannot show those. In a first test most quests that were listed as available had such requirements.

## Which map a quest belongs to

Like in the game's quest list, a quest belongs to its **location** (`task.map` in the data). Quests without a location
are "any location" and are shown in their own section on every map. Objectives are not used for this: a quest can have
objectives on several maps and still sits under one location in the game. The user can additionally mark any quest as "any location".

## Personal files

Everything personal lives in `user/` (created on the first start, not part of the zip you hand on):
`config.json`, `profile.json` (overrides and any-location marks), `log_cache.json` (parsed events, without account data).

## Anonymised examples

Account id (`aid`, `from`), `_id` of members, `eventId`, `requestId` and item/stash `_id`s are replaced by `<...>`
before fixtures are saved. Quest ids, trader ids and `_tpl` are public game data and stay as they are.

Quest accepted:

```
2025-03-13 20:10:41.870|1.3.5.1.49322|Info|push-notifications|Got notification | ChatMessageReceived
{ "type": "new_message", "eventId": "<EVENT_ID>", "dialogId": "5a7c2eca46aef81a7ca2145d",
  "message": { "_id": "<MSG_ID>", "uid": "5a7c2eca46aef81a7ca2145d", "type": 10, "dt": 1741786641,
    "text": "quest started", "templateId": "5ac346a886f7744e1b083d67 description" } }
```

Quest handed in:

```
2025-03-12 20:58:05.494|1.3.5.1.49322|Info|push-notifications|Got notification | ChatMessageReceived
{ "type": "new_message", "eventId": "<EVENT_ID>", "dialogId": "5a7c2eca46aef81a7ca2145d",
  "message": { "_id": "<MSG_ID>", "uid": "5a7c2eca46aef81a7ca2145d", "type": 12, "dt": 1741699483,
    "text": "quest started", "templateId": "5ac346a886f7744e1b083d67 successMessageText",
    "items": { "stash": "<STASH_ID>", "data": [ { "_id": "<ITEM_ID>", "_tpl": "5449016a4bdc2d6f028b456f",
      "upd": { "StackObjectsCount": 174075 }, "parentId": "<STASH_ID>", "slotId": "main" } ] } } }
```

(The `dt` in the first example is a constructed value, in the second it comes from the real log. Both examples are
shortened.)
