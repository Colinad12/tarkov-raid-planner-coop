"""config.json in the user folder and the search for the Tarkov log folder.

Everything personal (config.json, profile.json, log_cache.json) lives in user/ and is created on the first
start. user/ does not belong into the zip you hand on.

The log folder is recognised by its content, not by a guessed path: it is the folder that holds sub folders named
log_YYYY.MM.DD_... . That works for the launcher install, the Steam install and any custom location. BREAKS ON
PATCHES FIRST: that naming scheme (see docs/log-format.md).
"""
import json
import os
import re
import string

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
USER_DIR = os.path.join(ROOT, "user")
DATA_DIR = os.path.join(ROOT, "data")
CONFIG_PATH = os.path.join(USER_DIR, "config.json")
DEFAULTS = {"log_dir": None, "mode": "pve", "lang": "en", "pmc_level": None, "faction": None, "auto_update": True,
            "coop_url": None, "coop_name": None}  # co-op server origin and the player name shown in rooms

_COOP_ORIGIN = re.compile(r"^(https?)://([A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?)(:\d{1,5})?$")


def coop_origin(text):
    """Normalises a co-op server address to scheme://host[:port], or None if it is not a plain http(s) origin.
    Anything after the host (a room path, a query) is cut off. The result goes into a response header, so it is strict."""
    text = (text or "").strip()
    match = re.match(r"^(https?://[^/?#\s]+)", text, re.IGNORECASE)
    if not match or text[match.end():][:1] not in ("", "/", "?", "#"):  # a space inside the host is an error, not a cut
        return None
    found = _COOP_ORIGIN.match(match.group(1))
    if not found or (found.group(3) and not 0 < int(found.group(3)[1:]) < 65536):
        return None
    return f"{found.group(1).lower()}://{found.group(2).lower()}{found.group(3) or ''}"

LOG_SESSION = re.compile(r"^log_\d{4}\.\d\d\.\d\d_")
MAX_DEPTH = 4  # how deep below a candidate folder the search looks

# Folders below every fixed drive where the launcher or a custom install usually lives.
_DRIVE_FOLDERS = [
    r"Battlestate Games",
    r"Games\Battlestate Games",
    r"Program Files (x86)\Battlestate Games",
    r"Program Files\Battlestate Games",
]
# Steam library folders that are checked even when the registry does not list them.
_STEAM_DEFAULTS = [r"Program Files (x86)\Steam", r"Program Files\Steam", r"Steam", r"SteamLibrary", r"Games\Steam", r"Games\SteamLibrary"]
_GAME_FOLDER = "Escape from Tarkov"


def user_path(name):
    return os.path.join(USER_DIR, name)


def load(path=CONFIG_PATH):
    """Reads the settings. The PMC level is never read from disk: it changes while you play, so the planner
    asks for it at every start (it only lives in memory during one run)."""
    config = dict(DEFAULTS)
    try:
        with open(path, encoding="utf-8") as handle:
            config.update(json.load(handle))
    except (OSError, ValueError):
        pass
    config["pmc_level"] = None  # also ignores a level left in an old config.json
    return config


def save(config, path=CONFIG_PATH):
    """Writes the settings, without the PMC level (see load)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump({key: value for key, value in config.items() if key != "pmc_level"}, handle, indent=2)


# --- Searching for the log folder --------------------------------------------------------------------------------

def _fixed_drives():
    """Fixed disks only. A disconnected network drive would make the search hang for a long time."""
    try:
        import ctypes
        kernel = ctypes.windll.kernel32
        return [f"{letter}:\\" for letter in string.ascii_uppercase if kernel.GetDriveTypeW(f"{letter}:\\") == 3]
    except (ImportError, AttributeError, OSError):
        return [f"{letter}:\\" for letter in string.ascii_uppercase if os.path.isdir(f"{letter}:\\")]


def _registry_strings(hive_name, key_path, wanted):
    """Reads some string values of one registry key. Returns {} where there is no registry or no such key."""
    try:
        import winreg
    except ImportError:
        return {}
    try:
        with winreg.OpenKey(getattr(winreg, hive_name), key_path) as key:
            result = {}
            for name in wanted:
                try:
                    result[name] = str(winreg.QueryValueEx(key, name)[0])
                except OSError:
                    pass
            return result
    except OSError:
        return {}


def _uninstall_locations():
    """Install folders of everything called "...Tarkov..." in the Windows list of installed programs."""
    try:
        import winreg
    except ImportError:
        return []
    found = []
    bases = [("HKEY_LOCAL_MACHINE", r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
             ("HKEY_LOCAL_MACHINE", r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
             ("HKEY_CURRENT_USER", r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall")]
    for hive, base in bases:
        try:
            with winreg.OpenKey(getattr(winreg, hive), base) as parent:
                index = 0
                while True:
                    try:
                        sub = winreg.EnumKey(parent, index)
                    except OSError:
                        break
                    index += 1
                    values = _registry_strings(hive, base + "\\" + sub, ("DisplayName", "InstallLocation"))
                    if "tarkov" in values.get("DisplayName", "").lower() and values.get("InstallLocation"):
                        found.append(values["InstallLocation"])
        except OSError:
            continue
    return found


def steam_libraries(steam_dir):
    """The Steam folder itself plus every library listed in steamapps/libraryfolders.vdf."""
    libraries = [steam_dir]
    try:
        with open(os.path.join(steam_dir, "steamapps", "libraryfolders.vdf"), encoding="utf-8", errors="replace") as handle:
            text = handle.read()
    except OSError:
        return libraries
    for match in re.finditer(r'"path"\s+"([^"]+)"', text):
        libraries.append(match.group(1).replace("\\\\", "\\"))
    return libraries


def _steam_dirs(drives):
    dirs = []
    for hive, key, value in (("HKEY_CURRENT_USER", r"SOFTWARE\Valve\Steam", "SteamPath"),
                             ("HKEY_LOCAL_MACHINE", r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
                             ("HKEY_LOCAL_MACHINE", r"SOFTWARE\Valve\Steam", "InstallPath")):
        path = _registry_strings(hive, key, (value,)).get(value)
        if path:
            dirs.append(os.path.normpath(path))
    dirs += [os.path.join(drive, folder) for drive in drives for folder in _STEAM_DEFAULTS]
    return dirs


def _log_folders_under(root, max_depth=MAX_DEPTH):
    """Folders at or below root that directly contain log_YYYY.MM.DD_... sub folders."""
    found, stack = [], [(root, 0)]
    while stack:
        folder, depth = stack.pop()
        try:
            dirs = [entry for entry in os.scandir(folder) if entry.is_dir(follow_symlinks=False)]
        except OSError:
            continue
        if any(LOG_SESSION.match(entry.name) for entry in dirs):
            found.append(folder)
            continue
        if depth < max_depth:
            stack.extend((entry.path, depth + 1) for entry in dirs)
    return found


def describe_log_dir(folder):
    """{"path", "sessions", "newest"}: how many sessions the folder holds and when the newest one was written."""
    sessions, newest = 0, 0.0
    try:
        for entry in os.scandir(folder):
            if entry.is_dir(follow_symlinks=False) and LOG_SESSION.match(entry.name):
                sessions += 1
                newest = max(newest, entry.stat().st_mtime)
    except OSError:
        pass
    return {"path": folder, "sessions": sessions, "newest": newest}


def resolve_log_dir(path):
    """The folder that really holds the sessions: the given one, or the one just below it (e.g. the game folder)."""
    if not path or not os.path.isdir(path):
        return None
    found = _log_folders_under(path, 3)
    if not found:
        return None
    return path if os.path.normcase(os.path.normpath(found[0])) == os.path.normcase(os.path.normpath(path)) \
        else max(found, key=lambda folder: describe_log_dir(folder)["newest"])


def find_log_dirs(extra_roots=(), use_system=True):
    """All log folders found, newest first. Looks where the launcher, Steam and Windows say the game is installed,
    then in the usual folders of every fixed drive and in the user's AppData. extra_roots are searched as well."""
    roots = [os.path.normpath(root) for root in extra_roots]
    if use_system:
        drives = _fixed_drives()
        roots += [os.path.normpath(loc) for loc in _uninstall_locations()]
        for steam in _steam_dirs(drives):
            for library in steam_libraries(steam):
                roots.append(os.path.join(library, "steamapps", "common", _GAME_FOLDER))
        roots += [os.path.join(drive, folder) for drive in drives for folder in _DRIVE_FOLDERS]
        for variable, sub in (("LOCALAPPDATA", "Battlestate Games"), ("APPDATA", "Battlestate Games")):
            if os.environ.get(variable):
                roots.append(os.path.join(os.environ[variable], sub))
        if os.environ.get("USERPROFILE"):
            roots.append(os.path.join(os.environ["USERPROFILE"], "AppData", "LocalLow", "Battlestate Games"))
            roots.append(os.path.join(os.environ["USERPROFILE"], "Documents", _GAME_FOLDER))
    searched, known, result = set(), set(), []
    for root in roots:
        key = os.path.normcase(root)
        if key in searched or not os.path.isdir(root):
            continue
        searched.add(key)
        for folder in _log_folders_under(root):
            folder_key = os.path.normcase(os.path.normpath(folder))
            if folder_key not in known:
                known.add(folder_key)
                result.append(describe_log_dir(folder))
    return sorted(result, key=lambda item: item["newest"], reverse=True)


def find_log_dir(**kwargs):
    """The most recently used log folder, or None."""
    found = find_log_dirs(**kwargs)
    return found[0]["path"] if found else None
