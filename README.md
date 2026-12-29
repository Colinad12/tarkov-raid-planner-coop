> **Co-op fork.** This project is a fork of [tarkov-raid-planner](https://github.com/Colinad12/tarkov-raid-planner) v1.6.0 that adds shared rooms for planning raids together, see [Co-op](#co-op-planning-together) and [docs/design.md](docs/design.md).

# Tarkov Raid Planner

A small local tool for Escape from Tarkov. It reads **your own quest log files**, shows which quests you have for the
map you are about to raid, lists the items you need to bring, shows the objectives on the map and suggests a route
with extract conditions.

It runs entirely on your PC. No account, no installer, no admin rights.

> Unofficial fan tool, not affiliated with Battlestate Games. For personal, **non-commercial** use (see Credits).

## Download

Get the newest `tarkov-raid-planner-vX.Y.Z.zip` from the **Releases** page of this repository (right side of the repository page).
Every version is listed there with what changed. See also `CHANGELOG.md`.

## Start

1. Unzip the folder anywhere (any path works, also with spaces).
2. Double-click **`start.bat`**. Your browser opens the planner at `http://127.0.0.1:8765/`.
   If the browser does not open, type that address in yourself.
3. Close the black window (or press Ctrl+C in it) to stop the planner.

**No Python?** `start.bat` checks at every start where Python 3.9 or newer is: the portable copy in
`%LOCALAPPDATA%\TarkovRaidPlanner\python`, a `python` folder next to the planner, the `py` launcher, `python` on the PATH
and the usual install folders. If it finds none it asks whether it may download a portable Python (about 11 MB) from
python.org. Nothing gets installed and no admin rights are needed. The portable copy lives outside the planner folder, so
it is downloaded only once and every later version of the planner uses it.

## Updates

At every start the planner asks GitHub whether a newer release exists. If so it downloads it, replaces its program files
(your settings in `user/`, your game data and a `python` folder are kept) and starts again by itself. You can switch this
off in **Settings**; then a banner offers the update instead. The planner only downloads from this project's release page.
A copy that was started from the repository (version shows `dev`) never updates. A version older than 1.4.0 cannot update
itself, install the newest zip once by hand.

## First start

A setup window asks for:

- **Tarkov log folder.** The planner finds it by itself: it asks Windows and Steam where the game is installed (including
  other Steam libraries and other drives) and recognises the log folder by its content (sub folders named `log_YYYY.MM.DD_...`).
  Works for the launcher and for the Steam version. Everything it finds is listed in the setup window, click one to use it.
  If nothing is found, paste the game folder or its `Logs` folder. In Steam: right-click Escape from Tarkov >
  Manage > Browse local files.
- **PMC level.** Asked at every start, because it changes while you play. It is not saved.
- **Faction** (USEC or BEAR) and **game mode** (PvE or PvP).

You can change all of it later under **Settings**.

The game data (quests, maps, items) is already included. Click **Update data** to fetch the newest data from tarkov.dev
after a game patch. That needs internet once, afterwards the planner works offline again.

## How to use it

1. Pick a **map** on the left. Every time you do, the planner re-reads your log (fast, only new files).
2. The middle column lists the quests of that map, like the game's quest list:
   - **Active** - accepted according to your log (or marked by you).
   - **Available, not accepted** - prerequisites done and level fits, but the log has no "accepted" event.
     These are either new quests or quests you finished before the oldest log file. Click **Done** on finished ones.
   - **Search bar** - finds any quest by name or trader, including finished ones and those of other maps.
   - **Story line tab** (probably not available yet) - need trader loyalty or story progress that the log cannot show.
   - **Any location** - quests the game does not tie to one map.
3. Tick the quests you want to take into this raid. **Select all active / Deselect all active** help.
4. On the right you see the map with numbered stops, the items you need per quest and a packing list.
   Choose a **spawn area** and an **extract**; the stops are ordered into a short route from spawn to extract (several start routes, improved by 2-opt and Or-opt;
   straight line distances, the planner does not know the paths on the map). You can still drag stops into your own order.
   Drag stops to change the order.
5. Click **Start route** for the large map with the stops and checkboxes at the side. **Esc** goes back to planning and keeps the plan;
   **End route** (after the raid) clears the plan and reads the log again.
6. **Export** saves a standalone HTML file (map, route, items) you can open on a second monitor. A copy goes to `export/`.

Quest actions are in the `...` menu of each quest: What to do (the objectives of the quest), Done, Active, Objectives done, Reset, Mark as any location,
show prerequisites (and mark them all as done), wiki link.

## Hideout upgrades

Click **Upgrades** under *Hideout* on the left. The planner assumes you want **everything on max** and shows, for every
station, only the **next level**: its items (with "FiR" for found-in-raid), build time and which other station has to be built
first. Stations you can build right now come first, then the ones waiting for another station, then those at max.

The game does not write your hideout into any log, so you confirm it yourself: when a level is built, click **Level N built ✓**
(**−** takes it back). The station then shows level N+1. The levels are kept in `user/`.

Tick **Collect the items for this level** on the stations you are working on. Their needs are summed up on the right
(*Find in raid*, *Buy, barter or any origin*, requirements; trader levels and skills are only shown, not checked). The found-in-raid
items also appear in the raid plan, and in route mode in a fold **Hideout: find in raid** that is closed until you open it.
Your "collect" ticks are forgotten when the planner restarts, the levels are kept. The hideout is personal and never shared in
co-op. The data comes from `json.tarkov.dev`; after an update of the planner one click on **Update data** loads it.
## Co-op (planning together)

The **Co-op** button in the top bar connects your planner to a shared room on a co-op server (see
[docs/deploy.md](docs/deploy.md) to run one). Up to 5 players per room, no accounts, no room host.

1. One player clicks **Co-op**, enters a name and the server address (e.g. `https://coop.example.com`) and clicks **Create room**.
2. They send the room link to the others. Everyone else clicks **Co-op**, pastes the link and clicks **Join**.
3. From then on everybody sees live: the **selected quests, spawn, extract and stop order** per map, the **ticked stops**
   (also in route mode), and small badges with the **quest status of the others** ("Bo: active"). The last change wins.
   Your packing list stays your own. **Clear ticks of this map** unticks all stops for everyone, e.g. before the next raid.
4. **One map for everybody:** when somebody chooses a map, all others jump to it (if you are in route mode, you follow after you leave it).
5. **Start together:** in a room the **Start route** button becomes a queue: "Start route ▶ 1/3 ready", then "Ready ✓ 2/3".
   When the last player is ready, the route window opens for all at once. Click again to take your ready back. Changing the
   map, the selection, spawn, extract or order cancels everybody's ready, so nobody starts with an outdated plan.
   If a player who is not ready leaves, the rest can start.

Only your player name, the status of your quests (started / done / failed) and the shared plan leave your PC, never log files.
Rooms are deleted after 24 hours without activity. After a restart of the planner it rejoins your room by itself.

## What it cannot do (and why)

- **Objective progress** (e.g. 3 of 5 kills) is not written to any log file, so the planner cannot know it. Use
  **Objectives done** by hand if you like. A later hand-in in the log replaces your mark automatically.
- **The log only goes back as far as the log folders you still have.** Quests you accepted or finished before that are
  invisible, so mark them once (Done / Active).
- **Route mode** (Start route): big map, the stops to tick off, and the quests of the plan. Click a quest to see its
  objectives and the guide images of the Tarkov wiki (map, stash spots, ...), click an image to enlarge it. The images are
  loaded from the public wiki (escapefromtarkov.fandom.com) when you open a quest; nothing from your logs is sent.
- **BTR quests:** the BTR drives around, so objectives of BTR driver quests (and objectives that mention the BTR) are not
  route stops. They are listed under "No fixed location (not in the route)" with a **B**, and a dashed **B** marker on the
  map shows roughly where they are, without a route line to it.
- **Story line:** the quests of the story characters (Taran, Voevoda, Mr. Kerman, Survivor, Radio station) are not part
  of the public quest data, so they cannot be shown. The *Story line* tab lists the trader quests that depend on story progress.
- **Flare and money conditions of extracts** are mostly not in the data. The planner shows what the data has
  (payments, switches, faction) and says so when it knows nothing.
- It never reads the game's memory and never talks to the game. It only reads text log files.

## Privacy

- Your log files **stay on your PC**. They are never uploaded. Account ids and other log contents are not stored; only
  quest ids, event types and times are.
- The only network traffic: when you click **Update data** the planner downloads public files from `json.tarkov.dev`,
  `raw.githubusercontent.com` and `assets.tarkov.dev`. It sends no personal data.
- Only if you use **Co-op**, the planner also talks to the one co-op server you entered (see above for what it sends).
  The page is not allowed to contact any other server.
- The planner listens on `127.0.0.1` only, so nobody else on your network can reach it.
- Everything personal is in the folder **`user/`** (settings, your marks, parsed events). **Delete `user/` before you pass
  this folder on to someone else.** It is created again on the next start.

## Troubleshooting

- **The window closes at once:** open a Command Prompt in the folder and type `start.bat`. The error stays visible.
- **"Port in use":** the planner moves to the next free port and prints the address it uses.
- **Blank page:** press Ctrl+F5. If it stays blank, make sure you opened the address from the black window.
- **No log folder found:** paste the game folder (or its `Logs` folder) in Settings. Check that it contains `log_...`
  folders with `push-notifications_000.log` files. Start the game once if there are none yet.
- **"502 Bad Gateway" or "Update failed":** the planner retries a download three times and then names the server that
  failed. If it says the server answered 502, that server (tarkov.dev, GitHub or assets.tarkov.dev) has a short outage:
  try again in a few minutes, your existing data is kept. If your *browser* shows a 502 page instead of the planner, a VPN,
  proxy or antivirus is intercepting the connection to `127.0.0.1`: switch it off or add `127.0.0.1` and `localhost`
  to its exceptions. If the black window printed a line starting with `Error while handling`, send that line along.
- **Map picture missing:** click **Update data** once (needs internet). Labyrinth and Icebreaker have no free
  picture and show a coordinate grid instead. The Lab shows its first floor: objectives on the other floors appear at their
  position on this plan.
- **Quests look wrong after a patch:** click **Update data**. Brand-new quests can be missing from the data for a few days.

## Files

| Path | What |
|---|---|
| `start.bat` | starts the planner |
| `web/`, `app/`, `server.py` | the program (plain HTML/JS and Python standard library, no extra packages) |
| `data/` | game data and map pictures (`data/maps/ATTRIBUTION.txt` has the credits) |
| `user/` | your personal files, created on first start |
| `export/` | exported HTML plans |
| `VERSION` | which version this copy is (shown next to the title) |
| `cli.py` | optional command line for diagnostics |

## Development

- Run the tests: `python -m unittest discover -s tests` (standard library only, Python 3.9 or newer).
- Every push runs the tests on Windows with Python 3.9 to 3.13 (GitHub Actions).
- Release: add an entry for the new version to `CHANGELOG.md`, commit, then `git tag -a vX.Y.Z -m "..."` and push the tag.
  GitHub runs the tests, builds the zip from that tag and publishes it as a release.
- Build the same zip locally: `powershell -File tools\make-zip.ps1` (written to `..\releases`, only the newest one is kept).

## Credits and licenses

- Game data: [tarkov.dev](https://tarkov.dev) (JSON API at `json.tarkov.dev`), a community project by
  [the-hideout](https://github.com/the-hideout). The coordinate conversion follows their map code (MIT license).
- **The planner's own code and docs** are under the MIT license (see `LICENSE`).
- **Map pictures:** [Escape from Tarkov SVG Maps](https://github.com/the-hideout/tarkov-dev-svg-maps) by Shebuka and the
  tarkov.dev community, licensed **CC BY-NC-SA 4.0** (attribution, non-commercial, share alike). The pictures were modified:
  floors other than the ground level are hidden. The MIT license does not cover them: a copy of this project that includes
  `data/maps/` may only be used and shared non-commercially, and it must keep `data/maps/ATTRIBUTION.txt`.
- The optional portable Python comes from python.org (Python Software Foundation license).
- Escape from Tarkov is a trademark of Battlestate Games.
