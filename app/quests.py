"""Quest graph: map assignment, backward inference and availability.

The derived state is a suggestion. Order of the sources: override > log event > inference > computed.
"""
from . import mapgroups

# States. "started_min" = at least accepted, "closed" = handed in or failed (unclear which).
KNOWN = {"active", "done", "failed"}
# With contradicting inference the more informative state wins.
_STRENGTH = {"done": 4, "failed": 3, "closed": 2, "started_min": 1}


class Catalog:
    def __init__(self, cache):
        self.tasks = cache["tasks"]
        self.maps = cache["maps"]
        self.items = cache["items"]
        self.traders = cache["traders"]
        self.hideout = cache.get("hideout") or {}  # missing in caches from before the hideout feature
        self.group_of = {mid: mapgroups.group_key(m["normalizedName"]) for mid, m in self.maps.items()}
        self.group_names = {}
        for mid, m in self.maps.items():
            key = self.group_of[mid]
            if key not in self.group_names or m["normalizedName"] == key:
                self.group_names[key] = m["name"]
        self._groups = {tid: self._task_groups(t) for tid, t in self.tasks.items()}

    def objective_groups(self, objective):
        ids = list(objective.get("maps", []))
        ids += [z["map"] for z in objective.get("zones", [])]
        ids += [s["map"] for s in objective.get("spots", [])]
        return {self.group_of[m] for m in ids if m in self.group_of}

    def _task_groups(self, task):
        """Map group of a quest. Like in EFT, a quest belongs to its location (task.map).

        A quest without a location is an "any location" quest and has no map group. The objectives are not used for
        this: a quest can have objectives on several maps and still sit under one location in the game's quest list.
        """
        group = self.group_of.get(task.get("map"))
        return {group} if group else set()

    def groups(self, task_id):
        return self._groups[task_id]

    def map_choices(self):
        """Groups for the map choice: (key, name), without hidden maps and without maps that have no quests."""
        return sorted((key, name) for key, name in self.group_names.items()
                      if key not in mapgroups.HIDDEN and self.tasks_on(key))

    def tasks_on(self, group):
        return [t for tid, t in self.tasks.items() if group in self._groups[tid]]

    def tasks_anywhere(self):
        return [t for tid, t in self.tasks.items() if not self._groups[tid]]

    def predecessors(self, task_id):
        """All prerequisites, recursively (without the quest itself)."""
        seen, stack = set(), [task_id]
        while stack:
            for req in self.tasks.get(stack.pop(), {}).get("taskRequirements", []):
                if req["task"] not in seen and req["task"] in self.tasks:
                    seen.add(req["task"])
                    stack.append(req["task"])
        return seen


def known_states(log_status, overrides):
    """Known states: log (started/done/failed) and manual overrides. -> {id: (state, source)}

    An override wins over all log events up to its time. A newer log event (e.g. the hand-in
    after "objectives done") replaces it without touching profile.json. Overrides without "ts" always count.
    """
    states = {}
    for quest, info in log_status.items():
        states[quest] = ({"started": "active"}.get(info["status"], info["status"]), "log")
    for quest, override in overrides.items():
        newer_log = quest in log_status and override.get("ts") is not None and log_status[quest]["dt"] > override["ts"]
        if not newer_log:
            states[quest] = (override["state"], "override")
    return states


def infer(catalog, states):
    """Backward inference over taskRequirements. Only changes quests without a known state.

    - ['complete']                 -> prerequisite done
    - contains 'active'            -> prerequisite at least accepted
    - ['failed']                   -> prerequisite failed
    - ['complete','failed']        -> prerequisite closed (done or failed)
    Every quest that has a state implies that its requirements were met. This holds recursively.
    """
    result = dict(states)
    stack = [tid for tid in states if tid in catalog.tasks]
    while stack:
        for req in catalog.tasks[stack.pop()].get("taskRequirements", []):
            pred, wanted = req["task"], set(req["status"])
            if pred not in catalog.tasks or (pred in result and result[pred][1] != "inferred"):
                continue
            if wanted == {"complete"}:
                new = "done"
            elif "active" in wanted:
                new = "started_min"
            elif wanted == {"failed"}:
                new = "failed"
            else:
                new = "closed"
            old = result.get(pred, (None,))[0]
            if old is None or _STRENGTH[new] > _STRENGTH[old]:
                result[pred] = (new, "inferred")
                stack.append(pred)
    return result


def _satisfies(state, wanted):
    return (("complete" in wanted and state in ("done", "closed"))
            or ("active" in wanted and state in ("active", "started_min", "ready"))
            or ("failed" in wanted and state in ("failed", "closed")))


def classify(catalog, states, level=None, faction=None):
    """Puts every quest into a category.

    active / done / failed          known or derived ("source" says where from), active possibly with "ready"
    available                       prerequisites met, level fits, faction fits, not blocked
    locked                          prerequisites missing
    level                           prerequisites met, but PMC level too low
    blocked                         a mutually exclusive quest is already done
    other_faction                   belongs to the other faction
    gated                           needs story/trader progress or a trader loyalty level the log cannot show ("gate"
                                    holds the reason)
    """
    out = {}
    for tid, task in catalog.tasks.items():
        state, source = states.get(tid, (None, None))
        if state in ("active", "started_min", "ready"):
            # "ready" = all objectives done, only the hand-in is left: counts as active but needs no raid any more.
            out[tid] = {"category": "active", "source": source, "ready": state == "ready"}
        elif state in ("done",):
            out[tid] = {"category": "done", "source": source}
        elif state in ("failed", "closed"):
            out[tid] = {"category": "failed" if state == "failed" else "done", "source": source}
        else:
            category = _availability(task, states, level, faction)
            gate = category.partition(":")[2] or None  # reason text of a "gated:<reason>" category
            out[tid] = {"category": category.partition(":")[0], "source": "computed", "gate": gate}
        out[tid]["trader_hint"] = bool(task.get("traderRequirements"))
    return out


def _availability(task, states, level, faction):
    task_faction = task.get("factionName")
    if faction and task_faction not in (None, "Any", faction):
        return "other_faction"
    for req in task.get("taskRequirements", []):
        if not _satisfies(states.get(req["task"], (None,))[0], set(req["status"])):
            return "locked"
    for fail in task.get("failOn", []):
        if _satisfies(states.get(fail["task"], (None,))[0], set(fail["status"])):
            return "blocked"
    if level is not None and task.get("minPlayerLevel", 0) > level:
        return "level"
    # Story/trader progress ("globalVariable", "dialogue") and trader loyalty levels cannot be seen in the log. A quest
    # that needs one of them is probably not available yet, so it must not show up as "available".
    if task.get("otherRequirements"):
        return "gated:story or trader progress"
    if task.get("traderRequirements"):
        return "gated:trader loyalty level"
    return "available"
