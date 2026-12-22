"""Self update from the GitHub releases of the project.

check()  asks GitHub for the newest release and compares it with the VERSION file of this install.
install() downloads the release zip, replaces the program files and keeps everything personal (user/, the downloaded
         game data in data/, a python/ folder). Files are only touched after the whole zip was checked, and a failed
         copy is rolled back.

The zip is only fetched from the project's own release page and is checked for unsafe paths. Nothing is executed
from it during the update. start.bat is replaced after the planner has stopped: a batch file that is replaced while it
runs can execute garbage, so a small helper does that and starts the planner again.

BREAKS ON CHANGES OF THE RELEASE FORMAT FIRST: asset name *.zip, one top folder, see tools/make-zip.ps1 and release.yml.
"""
import io
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile

from . import net

# Must be this fork: the original project has no co-op, and a higher version number there would "update" the co-op away.
# While the repository is private GitHub answers 404 for this anonymous request and the check just reports an error.
REPO = "Colinad12/tarkov-raid-planner-coop"
API_LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
DOWNLOAD_PREFIX = f"https://github.com/{REPO}/releases/download/"
MAX_ZIP = 60 * 1024 * 1024
REPLACED_DIRS = ("app", "web", "tools")  # files of these folders that are not in the new release are removed
KEEP = ("user", "python", ".git", ".update")  # never touched (the first part of the path decides)
KEEP_IF_PRESENT = "data/cache.json"  # shipped for the first start, later the user's own download
VERSION_PATTERN =re.compile(r"^v?(\d+)\.(\d+)\.(\d+)")


class UpdateError(Exception):
    """A readable message for the user."""


def parse_version(text):
    match = VERSION_PATTERN.match((text or "").strip())
    return tuple(int(part) for part in match.groups()) if match else None


def current_version(root):
    """(label, parsed): from the VERSION file of the zip. Run from the repository ("dev") there is nothing to update."""
    try:
        with open(os.path.join(root, "VERSION"), encoding="utf-8") as handle:
            text = handle.read().strip()
    except OSError:
        return "dev", None
    if not text or "$Format" in text:
        return "dev", None
    return text, parse_version(text)


def check(root, timeout=8):
    """{"current", "latest", "available", "notes", "url", "size"}. Raises UpdateError with a readable message."""
    label, current = current_version(root)
    info = {"current": label, "latest": None, "available": False, "notes": "", "url": None, "size": 0, "dev": current is None}
    if current is None:
        return info
    try:
        body, _ = net.get(API_LATEST, {"Accept": "application/vnd.github+json"}, timeout=timeout, retries=1)
        release = json.loads(body.decode("utf-8"))
    except net.DownloadError as error:
        raise UpdateError(str(error))
    except ValueError:
        raise UpdateError("GitHub did not answer with the expected data.")
    latest = parse_version(release.get("tag_name", ""))
    if latest is None:
        raise UpdateError("The newest release has no version number.")
    info["latest"] = release["tag_name"]
    info["notes"] = (release.get("body") or "")[:2000]
    for asset in release.get("assets", []):
        if asset.get("name", "").endswith(".zip") and asset.get("browser_download_url", "").startswith(DOWNLOAD_PREFIX):
            info["url"], info["size"] = asset["browser_download_url"], int(asset.get("size") or 0)
            break
    info["available"] = latest > current and info["url"] is not None
    return info


def _read_release(url):
    if not url or not url.startswith(DOWNLOAD_PREFIX):
        raise UpdateError("The download address is not from the project's release page.")
    try:
        data, _ = net.get(url, timeout=120)
    except net.DownloadError as error:
        raise UpdateError(str(error))
    if len(data) > MAX_ZIP:
        raise UpdateError("The release file is unexpectedly large, nothing was installed.")
    return data


def _files_of(data):
    """{relative path: bytes} of the release zip, after the safety checks."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise UpdateError("The downloaded file is not a valid zip, nothing was installed.")
    names = [info.filename for info in archive.infolist() if not info.is_dir()]
    tops = {name.split("/")[0] for name in names}
    if len(tops) != 1:
        raise UpdateError("The release zip has an unexpected layout, nothing was installed.")
    top = tops.pop()
    files = {}
    for name in names:
        rel = name[len(top) + 1:]
        parts = rel.split("/")
        if not rel or rel.startswith("/") or "\\" in rel or ":" in rel or ".." in parts:
            raise UpdateError("The release zip contains an unsafe path, nothing was installed.")
        if parts[0] in KEEP:
            continue
        files[rel] = archive.read(name)
    for needed in ("server.py", "app/service.py", "web/index.html", "start.bat"):
        if needed not in files:
            raise UpdateError(f"The release zip is incomplete ({needed} is missing), nothing was installed.")
    return files


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temp = path + ".new"
    with open(temp, "wb") as handle:
        handle.write(data)
    os.replace(temp, path)


def install(root, url, log=print):
    """Replaces the program files. Returns the path of a staged start.bat (or None if it did not change)."""
    log("Downloading the update ...")
    files = _files_of(_read_release(url))
    if os.path.isfile(os.path.join(root, KEEP_IF_PRESENT)):  # the user's own download of the game data stays
        files.pop(KEEP_IF_PRESENT, None)
    stage = os.path.join(root, ".update")
    backup = os.path.join(stage, "backup")
    shutil.rmtree(stage, ignore_errors=True)
    os.makedirs(backup)

    stale = []
    for folder in REPLACED_DIRS:
        for base, _, names in os.walk(os.path.join(root, folder)):
            for name in names:
                rel = os.path.relpath(os.path.join(base, name), root).replace(os.sep, "/")
                if rel not in files and not name.endswith((".pyc", ".new")) and "__pycache__" not in rel:
                    stale.append(rel)
    touched = [rel for rel in list(files) + stale if rel != "start.bat" and os.path.isfile(os.path.join(root, rel))]
    log(f"Installing {len(files)} files ...")
    try:
        for rel in touched:  # backup of everything that gets replaced or removed
            target = os.path.join(backup, rel)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copy2(os.path.join(root, rel), target)
        for rel, data in files.items():
            if rel != "start.bat":
                _write(os.path.join(root, rel), data)
        for rel in stale:
            os.remove(os.path.join(root, rel))
    except OSError as error:
        for rel in touched:  # roll back
            try:
                shutil.copy2(os.path.join(backup, rel), os.path.join(root, rel))
            except OSError:
                pass
        shutil.rmtree(stage, ignore_errors=True)
        raise UpdateError(f"The update could not be installed ({error}). The old version was restored.")

    staged = None
    try:
        with open(os.path.join(root, "start.bat"), "rb") as handle:
            same = handle.read() == files["start.bat"]
    except OSError:
        same = False
    if not same:
        staged = os.path.join(stage, "start.bat")
        _write(staged, files["start.bat"])
    shutil.rmtree(backup, ignore_errors=True)
    return staged


def relaunch(root, staged_start_bat):
    """After this process has ended: put the new start.bat in place and start the planner again (Windows)."""
    if os.name != "nt":
        return False
    parts = ["ping -n 4 127.0.0.1 >nul"]
    if staged_start_bat:
        parts.append(f'copy /y "{staged_start_bat}" "{os.path.join(root, "start.bat")}" >nul')
    parts.append(f'rmdir /s /q "{os.path.join(root, ".update")}"')
    parts.append(f'start "" /d "{root}" "{os.path.join(root, "start.bat")}"')
    # One string on purpose: a list would be quoted with backslashes, which cmd does not understand. /s strips the outer quotes.
    subprocess.Popen('cmd.exe /d /s /c "' + " & ".join(parts) + '"', close_fds=True,
                     creationflags=0x00000008 | 0x00000200)  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    return True


def update_and_restart(root, url, log=print):
    """install() and relaunch(). Returns True when the planner has to exit now so that it can be started again."""
    staged = install(root, url, log)
    if not relaunch(root, staged):
        log("The update is installed. Start the planner again.")
    return True
