"""End-to-end check of the co-op UI: two real planners, one co-op server, two real Chrome pages (DevTools protocol).

Not part of the unit test run (it needs Chrome and the game data in data/). Run it by hand after changing web/coop.js
or web/app.js, with the Python that has aiohttp installed:
    .venv\\Scripts\\python.exe tests\\e2e_coop.py      (set CHROME to the path of chrome.exe if it is not in the default place)
Leaves a screenshot of the co-op panel in the temp folder.
"""
import asyncio, json, os, shutil, subprocess, sys, tempfile, time, urllib.request

import aiohttp

PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
CHROME = os.environ.get("CHROME", r"C:\Program Files\Google\Chrome\Application\chrome.exe")
SCRATCH = tempfile.gettempdir()

procs = []
running = {}  # planner port -> (folder, process)
checks = []


def check(name, ok, detail=""):
    checks.append((name, bool(ok)))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""), flush=True)


def planner_copy(name, port):
    root = os.path.join(tempfile.mkdtemp(prefix="planner-" + name + "-"))
    for part in ("app", "web", "data"):
        shutil.copytree(os.path.join(PROJECT, part), os.path.join(root, part), ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(os.path.join(PROJECT, "server.py"), root)
    os.makedirs(os.path.join(root, "user"))
    with open(os.path.join(root, "user", "config.json"), "w") as f:
        json.dump({"faction": "USEC", "mode": "pve", "auto_update": False}, f)
    start_planner(root, port)
    return root


def start_planner(root, port):
    proc = subprocess.Popen([PY, "server.py", "--port", str(port), "--no-browser", "--no-update"], cwd=root,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    procs.append(proc)
    running[port] = (root, proc)


def restart_planner(port):
    """Stops the planner process and starts it again: a new run, so a new session id."""
    root, proc = running[port]
    proc.terminate()
    proc.wait(10)
    start_planner(root, port)
    for _ in range(40):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/api/maps")
            return
        except Exception:
            time.sleep(0.25)


class Page:
    def __init__(self, session, ws):
        self.ws, self.n = ws, 0

    async def cmd(self, method, **params):
        self.n += 1
        await self.ws.send_json({"id": self.n, "method": method, "params": params})
        while True:
            msg = await self.ws.receive_json()
            if msg.get("id") == self.n:
                if "error" in msg:
                    raise RuntimeError(msg["error"])
                return msg["result"]

    async def ev(self, js):
        r = await self.cmd("Runtime.evaluate", expression=js, awaitPromise=True, returnByValue=True)
        if "exceptionDetails" in r:
            raise RuntimeError(json.dumps(r["exceptionDetails"].get("exception", r["exceptionDetails"]))[:600])
        return r["result"].get("value")

    async def wait(self, js, timeout=15):
        end = time.time() + timeout
        last = None
        while time.time() < end:
            try:
                last = await self.ev(js)
                if last:
                    return last
            except RuntimeError as e:
                last = str(e)
            await asyncio.sleep(0.25)
        return False


async def open_page(session, url):
    req = urllib.request.Request("http://127.0.0.1:9222/json/new?" + url, method="PUT")
    target = json.load(urllib.request.urlopen(req))
    ws = await session.ws_connect(target["webSocketDebuggerUrl"], max_msg_size=0)
    page = Page(session, ws)
    await page.cmd("Runtime.enable")
    await page.cmd("Page.enable")
    return page


async def ui_start(page, action, name, server, room):
    await page.ev("document.getElementById('btn-coop').click()")
    await page.wait("document.querySelectorAll('#coop-body input').length === 3")
    await page.ev(f"""(() => {{ const [n, s, r] = document.querySelectorAll('#coop-body input');
        n.value = {json.dumps(name)}; s.value = {json.dumps(server)}; r.value = {json.dumps(room)};
        const btns = [...document.querySelectorAll('#coop-body .actions button')];
        btns.find((b) => b.textContent === {json.dumps('Create room' if action == 'create' else 'Join')}).click(); }})()""")


async def main():
    coop = subprocess.Popen([PY, "-m", "coop", "--port", "8781"], cwd=PROJECT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    procs.append(coop)
    planner_copy("a", 8791)
    planner_copy("b", 8792)
    planner_copy("c", 8793)
    profile = tempfile.mkdtemp(prefix="chrome-")
    procs.append(subprocess.Popen([CHROME, "--headless=new", "--remote-debugging-port=9222", f"--user-data-dir={profile}",
                                   "--window-size=1500,950", "--no-first-run", "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
    for _ in range(60):
        try:
            urllib.request.urlopen("http://127.0.0.1:9222/json/version"); urllib.request.urlopen("http://127.0.0.1:8791/api/maps"); urllib.request.urlopen("http://127.0.0.1:8792/api/maps"); urllib.request.urlopen("http://127.0.0.1:8793/api/maps"); urllib.request.urlopen("http://127.0.0.1:8781/healthz")
            break
        except Exception:
            time.sleep(0.5)
    async with aiohttp.ClientSession() as session:
        A = await open_page(session, "http://127.0.0.1:8791/")
        B = await open_page(session, "http://127.0.0.1:8792/")
        for page, name in ((A, "A"), (B, "B")):
            await page.wait("typeof app !== 'undefined' && app.state")
            await page.ev("api('/api/setup', {pmc_level: 30, faction: 'USEC', mode: 'pve', log_dir: ''}).then(() => 1)")
            await page.cmd("Page.reload")
            ok = await page.wait("typeof coop !== 'undefined' && app.state && app.state.configured && app.maps.length > 0", 20)
            check(f"{name}: planner starts and is configured", ok)
        for page in (A, B):
            await page.ev("loadMap('customs').then(() => 1)")
        check("A: customs has quests to pick", await A.ev("app.view.available.length + app.view.active.length >= 3"))

        # --- create + join through the real UI (includes the reload that saves the server in the CSP)
        await ui_start(A, "create", "Alex", "http://127.0.0.1:8781", "")
        check("A: room created and online", await A.wait("coop.status === 'online'", 20), await A.ev("coop.message + '|' + coop.status"))
        link = await A.ev("coop.roomLink()")
        check("room link has the expected shape", link and link.startswith("http://127.0.0.1:8781/r/"), link)
        await B.ev("loadMap('customs').then(() => 1)")
        await ui_start(B, "join", "Bo", "", link)
        check("B: joined through the room link", await B.wait("coop.status === 'online'", 20), await B.ev("coop.message + '|' + coop.status"))
        await B.wait("app.view && app.view.map.key === 'customs'")
        check("A sees 2 members", await A.wait("coop.members.size === 2"))
        check("B sees 2 members", await B.wait("coop.members.size === 2"))
        check("button shows the count", await A.ev("document.getElementById('btn-coop').textContent") == "Co-op · 2")

        # --- shared selection and route
        ids = await A.ev("[...app.view.active, ...app.view.available].slice(0, 3).map((q) => q.id)")
        await A.ev(f"(() => {{ {json.dumps(ids)}.forEach((id) => app.selected.add(id)); selectionChanged(); }})()")
        expected = json.dumps(json.dumps(sorted(ids), separators=(",", ":")))  # a JS string literal
        check("B receives the selection", await B.wait(f"JSON.stringify([...app.selected].sort()) === {expected}"),
              await B.ev("JSON.stringify([...app.selected])"))
        check("B computed a route from it", await B.wait("app.route && app.route.stops.length > 0"), await B.ev("String(app.route && app.route.stops.length)"))
        check("A has the same number of stops", await A.wait("app.route && app.route.stops.length > 0") and
              await A.ev("app.route.stops.length") == await B.ev("app.route.stops.length"))

        # --- extract choice is shared
        ex = await A.ev("app.route.extracts[0] && app.route.extracts[0].id")
        await A.ev(f"(() => {{ app.extract = {json.dumps(ex)}; routeSettingsChanged(); }})()")
        check("B receives the extract", await B.wait(f"app.extract === {json.dumps(ex)}"))

        # --- ticks both ways
        stop_a = await A.ev("app.route.stops[0].id")
        await A.ev(f"document.querySelector('#route li[data-id=\"{stop_a}\"] input[type=checkbox]').click()")
        check("B sees A's tick in the data", await B.wait(f"coop.ticks('customs').has({json.dumps(stop_a)})"))
        check("B sees A's tick on screen", await B.wait(f"document.querySelector('#route li[data-id=\"{stop_a}\"]').classList.contains('done') && document.querySelector('#route li[data-id=\"{stop_a}\"] input').checked"))
        n_stops = await B.ev("app.route.stops.length")
        if n_stops > 1:
            stop_b = await B.ev("app.route.stops[1].id")
            await B.ev(f"document.querySelector('#route li[data-id=\"{stop_b}\"] input[type=checkbox]').click()")
            check("A sees B's tick on screen", await A.wait(f"document.querySelector('#route li[data-id=\"{stop_b}\"]').classList.contains('done')"))

        # --- route mode progress follows remote ticks
        await A.ev("startRoute().then(() => 1)")
        check("A in route mode", await A.wait("app.mode === 'route' && !document.getElementById('routemode').hidden"))
        before = await A.ev("document.querySelector('#routemode .progress .muted').textContent")
        if n_stops > 2:
            stop_c = await B.ev("app.route.stops[2].id")
            await B.ev(f"document.querySelector('#route li[data-id=\"{stop_c}\"] input[type=checkbox]').click()")
            check("route-mode progress updates from a remote tick", await A.wait(f"document.querySelector('#routemode .progress .muted').textContent !== {json.dumps(before)}"), before)
        await A.ev("stopRoute()")

        # --- own quest status flows to the other player and shows as a badge
        q = ids[0]
        await A.ev(f"api('/api/override', {{quest: {json.dumps(q)}, state: 'done'}}).then(() => coop.pushQuests()).then(() => 1)")
        check("B has A's quest status", await B.wait(f"[...coop.members.values()].some((m) => m.name === 'Alex' && m.quests[{json.dumps(q)}] === 'done')"))
        check("B shows a teammate badge", await B.wait("document.body.innerText.includes('Alex: done')"))
        check("A's quests did not leak the other way", await A.ev("[...coop.members.values()].find((m) => m.name === 'Bo').id !== coop.me"))

        info = await A.ev("(document.querySelector('.extract-info') || {innerText: ''}).innerText")
        check("extract info shows no stray 'null'", "null" not in info, info)

        # --- screenshot of B in the room panel
        await B.ev("coop.openPanel()")
        shot = await B.cmd("Page.captureScreenshot", format="png")
        import base64
        open(os.path.join(SCRATCH, "panel-b.png"), "wb").write(base64.b64decode(shot["data"]))
        panel = await B.ev("document.getElementById('coop-body').innerText")
        check("panel lists both players and the link", "Alex" in panel and "Bo" in panel and "(you)" in panel and "/r/" in (await B.ev("document.querySelector('#coop-body input').value")) and "null" not in panel, panel)
        await B.ev("document.getElementById('coop').close()")

        # --- clear ticks
        await A.ev("coop.clearTicks('customs')")
        check("ticks are cleared for B too", await B.wait("coop.ticks('customs').size === 0 && !document.querySelector('#route li.done')"))

        # --- a third player: one map for the whole room, ready queue on the start button
        C = await open_page(session, "http://127.0.0.1:8793/")
        await C.wait("typeof app !== 'undefined' && app.state")
        await C.ev("api('/api/setup', {pmc_level: 30, faction: 'USEC', mode: 'pve', log_dir: ''}).then(() => 1)")
        await C.cmd("Page.reload")
        check("C: planner starts and is configured", await C.wait("typeof coop !== 'undefined' && app.state && app.state.configured && app.maps.length > 0", 20))
        await ui_start(C, "join", "Cy", "", link)
        on_customs = "app.mapKey === 'customs' && app.view && app.view.map.key === 'customs' && app.selected.size === " + str(len(ids))
        check("C: joined and followed the room's map and plan", await C.wait("coop.status === 'online' && " + on_customs, 25),
              await C.ev("coop.status + ' ' + app.mapKey + ' ' + app.selected.size"))
        check("everybody sees 3 members", await A.wait("coop.members.size === 3") and await B.wait("coop.members.size === 3"))
        pages = (("A", A), ("B", B), ("C", C))

        def click_map(key):
            return "document.querySelector('#maps button[data-key=\"" + key + "\"]').click()"
        keys = [k for k in await A.ev("app.maps.map((m) => m.key)") if k != "customs"]
        await A.ev(click_map(keys[0]))
        for name, page in pages:
            check(name + " follows the map to " + keys[0], await page.wait("app.mapKey === '" + keys[0] + "' && app.view && app.view.map.key === '" + keys[0] + "'"))
        state_js = "app.mapKey + '|' + (app.view && app.view.map.key) + '|' + coop.shared.map"
        await asyncio.gather(A.ev(click_map(keys[1])), B.ev(click_map(keys[2])))  # two players click at the same moment
        await asyncio.sleep(3)
        first = [await page.ev(state_js) for _, page in pages]
        check("simultaneous map clicks end on one map for everybody", len(set(first)) == 1 and first[0].split("|")[0] == first[0].split("|")[2], str(first))
        await asyncio.sleep(2)
        second = [await page.ev(state_js) for _, page in pages]
        check("the map does not flip back and forth", second == first, str(second))
        await C.ev(click_map("customs"))
        for name, page in pages:
            check(name + " is back on customs with the shared plan", await page.wait(on_customs, 20), await page.ev("app.mapKey + ' ' + app.selected.size"))

        start_click = "document.getElementById('btn-start').click()"
        ready_js = "(() => { if (!coop.isReady(coop.me)) document.getElementById('btn-start').click(); })()"
        unready_js = "(() => { if (coop.isReady(coop.me)) document.getElementById('btn-start').click(); })()"
        count_js = "[...coop.members.keys()].filter((id) => coop.isReady(id)).length"
        in_route = "app.mode === 'route' && !document.getElementById('routemode').hidden"
        label = "document.getElementById('btn-start').textContent"
        await A.ev(start_click)
        check("A's click shows 1/3 on all three buttons", await A.wait(label + ".includes('Ready') && " + label + ".includes('1/3')")
              and await B.wait(label + ".includes('1/3')") and await C.wait(label + ".includes('1/3')"), await B.ev(label))
        check("nobody is in route mode yet", not any([await page.ev("app.mode === 'route'") for _, page in pages]))
        await B.ev(start_click)
        check("2/3 after the second player", await C.wait(label + ".includes('2/3')") and await A.wait(label + ".includes('2/3')"), await C.ev(label))
        check("still no route window with 2/3", not any([await page.ev("app.mode === 'route'") for _, page in pages]))
        await C.ev(start_click)
        for name, page in pages:
            check(name + ": route window opens when the third is ready", await page.wait(in_route, 15), await page.ev(label))
        await A.ev("document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape'}))")
        await asyncio.sleep(2)
        check("Esc closes the route window and it stays closed", await A.ev("app.mode === 'plan'"))
        for page in (B, C):
            await page.ev("stopRoute()")
        await asyncio.sleep(1)
        check("ready marks are used up after the start", all([await page.ev(count_js) == 0 for _, page in pages]))

        await A.ev(ready_js)
        await B.ev(ready_js)
        check("2/3 ready before the plan changes", await C.wait(count_js + " === 2"))
        await C.ev("(() => { app.selected.delete(" + json.dumps(ids[-1]) + "); selectionChanged(); })()")
        check("a plan change cancels everybody's ready", await A.wait(count_js + " === 0") and await B.wait(count_js + " === 0"), await A.ev(count_js))
        await C.ev("(() => { app.selected.add(" + json.dumps(ids[-1]) + "); selectionChanged(); })()")
        check("the plan is whole again for all", await A.wait("app.selected.size === " + str(len(ids))))
        for page in (A, B, C):
            await page.ev(unready_js)
        await A.ev(ready_js)
        await B.ev(ready_js)
        check("A and B are ready, C is not (2/3)", await C.wait(count_js + " === 2"), await C.ev(count_js))
        await C.ev("coop.forget()")  # the one who is missing leaves: the rest is complete
        for name, page in (("A", A), ("B", B)):
            check(name + ": route window opens when the missing player leaves", await page.wait(in_route, 15), await page.ev(count_js))
        for page in (A, B):
            await page.ev("stopRoute()")
        check("A sees 2 members again", await A.wait("coop.members.size === 2"))

        # --- reload B: it rejoins by itself and takes over the plan
        await B.cmd("Page.reload")
        check("B rejoins after a reload", await B.wait("coop.status === 'online'", 20))
        check("B gets the room's plan back", await B.wait(f"app.selected.size === {len(ids)}", 20), await B.ev("app.selected.size"))

        # --- leave
        await B.ev("coop.forget()")
        check("A sees B leave", await A.wait("coop.members.size === 1"))
        check("B is a plain planner again", await B.ev("coop.status === 'off' && !coop.active()"))
        await B.ev("loadMap('customs').then(() => 1)")
        check("B keeps its local selection logic after leaving", await B.ev("app.view.map.key === 'customs'"))

        # --- hideout upgrades (personal, not part of the room): only the next level of each station
        await B.ev("document.getElementById('btn-hideout').click()")
        check("hideout page opens with all stations", await B.wait("document.body.classList.contains('on-hideout') && document.querySelectorAll('#hideout-page .station').length >= 20"))
        by_name = "[...document.querySelectorAll('#hideout-page .station')].find((c) => c.querySelector('.name').textContent === "
        generator = by_name + "'Generator')"
        check("a station shows only its next level, nothing about higher ones",
              await B.ev(generator + ".innerText.includes('Next: level 1')") and not await B.ev(generator + ".innerText.includes('level 3')"),
              await B.ev(generator + ".innerText"))
        check("there is no 'plan up to level' choice any more", await B.ev("document.querySelector('#hideout-page select') === null"))
        await B.ev(generator + ".querySelectorAll('button')[1].click()")  # "Level 1 built"
        check("'Level 1 built' raises the level and moves on to level 2",
              await B.wait(generator + ".querySelector('.hlevel').textContent === '1/3' && " + generator + ".innerText.includes('Next: level 2')"),
              await B.ev(generator + ".innerText"))
        pick = await B.ev("api('/api/hideout').then((v) => v.stations.find((s) => s.next && s.next.items.some((i) => i.fir)).name)")
        station = by_name + json.dumps(pick) + ")"
        await B.ev(station + ".querySelector('input[type=checkbox]').click()")  # "Collect the items for this level"
        check("collecting a station sums its next level on the right",
              await B.wait("document.getElementById('hideout-page').innerText.includes(" + json.dumps(pick + ": level") + ")"),
              await B.ev("document.getElementById('hideout-page').innerText.slice(0, 400)"))
        check("found-in-raid items are listed", await B.ev("document.querySelector('#hideout-page .card ul.need-list .fir') !== null"))
        import base64
        shot = await B.cmd("Page.captureScreenshot", format="png")
        open(os.path.join(SCRATCH, "hideout-b.png"), "wb").write(base64.b64decode(shot["data"]))
        check("no stray 'null' on the hideout page", "null" not in await B.ev("document.getElementById('hideout-page').innerText"))
        await B.ev("document.querySelector('#maps button[data-key=\"customs\"]').click()")
        check("choosing a map leaves the hideout page", await B.wait("!document.body.classList.contains('on-hideout') && app.page === 'map'"))
        await B.wait("app.route && app.route.spawn_areas", 20)
        check("the raid plan lists the hideout items to find", await B.wait("document.getElementById('result').innerText.includes('Hideout upgrades: find in raid')", 20))

        # --- route mode: the hideout items are in a fold that is closed by default
        await B.ev("startRoute().then(() => 1)")
        check("route mode is open", await B.wait("app.mode === 'route' && !document.getElementById('routemode').hidden"))
        fold = "[...document.querySelectorAll('#routemode details')].find((d) => d.querySelector('summary').textContent.includes('Hideout: find in raid'))"
        check("route mode has a hideout fold, closed by default", await B.ev("!!(" + fold + ") && " + fold + ".open === false"))
        await B.ev(fold + ".querySelector('summary').click()")
        check("the fold opens on a click and shows the items", await B.wait(fold + ".open === true && " + fold + ".querySelectorAll('li').length > 0"))
        await B.ev("stopRoute()")
        await B.ev("document.getElementById('btn-hideout').click()")
        await B.ev(station + ".querySelector('input[type=checkbox]').click()")  # untick again, the restart check below needs a clean slate
        await B.ev("document.querySelector('#maps button[data-key=\"customs\"]').click()")
        await B.wait("app.page === 'map' && app.route && app.route.spawn_areas", 20)
        # --- spawn and extract only last for one run of the planner
        spawn_key = await B.ev("app.route.spawn_areas[0].key")
        extract_id = await B.ev("app.route.extracts[0].id")
        await B.ev("(() => { app.spawn = " + json.dumps(spawn_key) + "; app.extract = " + json.dumps(extract_id) + "; routeSettingsChanged(); })()")
        await B.cmd("Page.reload")
        same_run = "app.view && app.view.map.key === 'customs' && app.spawn === " + json.dumps(spawn_key) + " && app.extract === " + json.dumps(extract_id)
        check("spawn and extract stay while the same run of the planner continues", await B.wait(same_run, 20),
              await B.ev("app.spawn + ' ' + app.extract"))
        restart_planner(8792)
        await B.cmd("Page.reload")
        check("spawn and extract are forgotten after a restart of the planner",
              await B.wait("app.view && app.view.map.key === 'customs' && app.spawn === null && app.extract === null", 20),
              await B.ev("app.spawn + ' ' + app.extract"))

        check("hideout level is kept after a restart, the plan is not",
              await B.wait("app.state && app.hideoutTracked.length === 0")
              and await B.ev("api('/api/hideout').then((v) => v.stations.find((s) => s.name === 'Generator').level)") == 1)

        # --- expired / unknown room
        await B.ev("coop.connect('" + "z" * 22 + "')")
        check("unknown room gives a readable message", await B.wait("coop.status === 'off' && coop.message.includes('does not exist')"), await B.ev("coop.message"))

        errors = []
        for page in (A, B):
            errors.append(await page.ev("document.body.innerText.includes('Start failed')"))
        check("no start failure on screen", not any(errors))

        # --- "End route" forgets the plan (here in the room, only A is left)
        await A.ev("endRoute()")
        check("End route clears selection and the shared plan", await A.wait("app.selected.size === 0 && !coop.hasPlan(app.mapKey)"),
              await A.ev("app.selected.size"))

        # --- prestige: the old quest history is forgotten
        check("the prestige button is in the settings", await A.ev("!!document.getElementById('btn-prestige')"))
        await A.ev("api('/api/quests/reset', {}).then(() => 1)")
        check("after the reset the planner shares no quest status", await A.ev("api('/api/coop/quests').then((s) => Object.keys(s).length === 0)"))

    failed = [n for n, ok in checks if not ok]
    print(f"\n{len(checks) - len(failed)}/{len(checks)} checks passed")
    return 1 if failed else 0


try:
    code = asyncio.run(main())
finally:
    for p in procs:
        p.terminate()
sys.exit(code)
