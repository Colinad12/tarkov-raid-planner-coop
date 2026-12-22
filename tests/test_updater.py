import io
import json
import os
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import net, updater  # noqa: E402

RELEASE_URL = updater.DOWNLOAD_PREFIX + "v9.9.9/planner-v9.9.9.zip"


def make_zip(files, top="planner"):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in files.items():
            archive.writestr(f"{top}/{name}", data)
    return buffer.getvalue()


BASE = {"server.py": "new server", "app/service.py": "new service", "web/index.html": "new page", "start.bat": "new bat",
        "VERSION": "v9.9.9 2030-01-01", "data/cache.json": "shipped cache"}


def release_json(tag="v9.9.9", url=RELEASE_URL):
    return json.dumps({"tag_name": tag, "body": "notes", "assets": [{"name": "planner.zip", "browser_download_url": url, "size": 5}]}).encode()


class Versions(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(updater.parse_version("v1.3.0 2026-12-22"), (1, 3, 0))
        self.assertEqual(updater.parse_version("v1.10.2-3-gabc1234"), (1, 10, 2))
        self.assertIsNone(updater.parse_version("dev"))
        self.assertGreater(updater.parse_version("v1.10.0"), updater.parse_version("v1.9.9"))  # numbers, not text


class Install(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        self.write("server.py", "old server")
        self.write("app/service.py", "old service")
        self.write("app/obsolete.py", "gone in the new version")
        self.write("web/index.html", "old page")
        self.write("start.bat", "old bat")
        self.write("user/config.json", "personal")
        self.write("python/python.exe", "portable python")
        self.write("data/cache.json", "my own download")
        self.write("VERSION", "v1.0.0 2026-01-01")

    def write(self, rel, text):
        path = os.path.join(self.root, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)

    def read(self, rel):
        with open(os.path.join(self.root, *rel.split("/")), encoding="utf-8") as handle:
            return handle.read()

    def install(self, files=BASE, top="planner"):
        with mock.patch.object(net, "get", return_value=(make_zip(files, top), {})):
            return updater.install(self.root, RELEASE_URL, lambda text: None)

    def test_files_are_replaced_and_personal_data_stays(self):
        staged = self.install()
        self.assertEqual((self.read("server.py"), self.read("app/service.py"), self.read("web/index.html")),
                         ("new server", "new service", "new page"))
        self.assertEqual(self.read("VERSION"), "v9.9.9 2030-01-01")
        self.assertEqual((self.read("user/config.json"), self.read("python/python.exe")), ("personal", "portable python"))
        self.assertEqual(self.read("data/cache.json"), "my own download")  # the shipped cache does not overwrite it
        self.assertFalse(os.path.exists(os.path.join(self.root, "app", "obsolete.py")))  # stale file removed
        self.assertEqual(self.read("start.bat"), "old bat")  # replaced later by the helper, not while it runs
        with open(staged, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "new bat")

    def test_unchanged_start_bat_is_not_staged(self):
        self.write("start.bat", "new bat")
        self.assertIsNone(self.install())

    def test_top_folder_name_does_not_matter(self):
        self.install(top="renamed-by-the-friend")
        self.assertEqual(self.read("server.py"), "new server")

    def test_first_install_gets_the_shipped_cache(self):
        os.remove(os.path.join(self.root, "data", "cache.json"))
        self.install()
        self.assertEqual(self.read("data/cache.json"), "shipped cache")

    def test_unsafe_and_incomplete_zips_change_nothing(self):
        bad = [
            dict(BASE, **{"../evil.py": "x"}),
            dict(BASE, **{"app/../../evil.py": "x"}),
            {k: v for k, v in BASE.items() if k != "app/service.py"},
        ]
        for files in bad:
            with self.assertRaises(updater.UpdateError):
                self.install(files)
            self.assertEqual((self.read("server.py"), self.read("app/service.py")), ("old server", "old service"))
        with mock.patch.object(net, "get", return_value=(b"not a zip", {})):
            with self.assertRaises(updater.UpdateError):
                updater.install(self.root, RELEASE_URL, lambda text: None)

    def test_mixed_top_folders_are_rejected(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("a/server.py", "x")
            archive.writestr("b/server.py", "y")
        with mock.patch.object(net, "get", return_value=(buffer.getvalue(), {})):
            with self.assertRaises(updater.UpdateError):
                updater.install(self.root, RELEASE_URL, lambda text: None)

    def test_foreign_download_address_is_refused(self):
        with mock.patch.object(net, "get") as call:
            with self.assertRaises(updater.UpdateError):
                updater.install(self.root, "https://evil.example/planner.zip", lambda text: None)
        call.assert_not_called()

    def test_failed_copy_is_rolled_back(self):
        real = updater._write
        calls = []

        def flaky(path, data):
            calls.append(path)
            if len(calls) == 2:
                raise OSError("disk full")
            return real(path, data)

        with mock.patch.object(updater, "_write", flaky):
            with self.assertRaises(updater.UpdateError) as caught:
                self.install()
        self.assertIn("old version was restored", str(caught.exception))
        self.assertEqual((self.read("server.py"), self.read("app/service.py"), self.read("app/obsolete.py")),
                         ("old server", "old service", "gone in the new version"))


class Relaunch(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "the restart helper is a Windows command line")
    def test_helper_command_is_one_string_that_copies_start_bat_and_starts_the_planner(self):
        # Regression: a list of arguments was quoted with backslashes, cmd did not understand it and nothing ran.
        with mock.patch("subprocess.Popen") as popen:
            self.assertTrue(updater.relaunch("C:\\Some Folder\\planner", "C:\\Some Folder\\planner\\.update\\start.bat"))
        command = popen.call_args[0][0]
        self.assertIsInstance(command, str)
        self.assertTrue(command.startswith('cmd.exe /d /s /c "') and command.endswith('"'))
        for part in ('copy /y "C:\\Some Folder\\planner\\.update\\start.bat" "C:\\Some Folder\\planner\\start.bat"',
                     'start "" /d "C:\\Some Folder\\planner" "C:\\Some Folder\\planner\\start.bat"'):
            self.assertIn(part, command)

    @unittest.skipUnless(os.name == "nt", "Windows only")
    def test_unchanged_start_bat_is_not_copied(self):
        with mock.patch("subprocess.Popen") as popen:
            updater.relaunch("C:\\planner", None)
        self.assertNotIn("copy /y", popen.call_args[0][0])


class Check(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def version(self, text):
        with open(os.path.join(self.tmp.name, "VERSION"), "w", encoding="utf-8") as handle:
            handle.write(text)

    def check(self, answer):
        with mock.patch.object(net, "get", return_value=(answer, {})) as call:
            return updater.check(self.tmp.name), call

    def test_newer_release_is_offered(self):
        self.version("v1.3.0 2026-12-22")
        info, _ = self.check(release_json())
        self.assertEqual((info["available"], info["latest"], info["url"]), (True, "v9.9.9", RELEASE_URL))

    def test_same_or_older_release_is_not_offered(self):
        self.version("v9.9.9 2030-01-01")
        self.assertFalse(self.check(release_json())[0]["available"])
        self.assertFalse(self.check(release_json("v1.0.0"))[0]["available"])

    def test_development_copy_never_asks_the_network(self):
        self.version("$Format:%(describe:tags)$ $Format:%cs$")
        info, call = self.check(release_json())
        self.assertEqual((info["dev"], info["available"]), (True, False))
        call.assert_not_called()

    def test_asset_from_a_foreign_address_is_ignored(self):
        self.version("v1.0.0 2026-01-01")
        info, _ = self.check(release_json(url="https://evil.example/planner.zip"))
        self.assertEqual((info["available"], info["url"]), (False, None))

    def test_network_and_data_problems_become_readable_errors(self):
        self.version("v1.0.0 2026-01-01")
        with mock.patch.object(net, "get", side_effect=net.DownloadError("api.github.com answered HTTP 403")):
            with self.assertRaises(updater.UpdateError) as caught:
                updater.check(self.tmp.name)
        self.assertIn("403", str(caught.exception))
        with self.assertRaises(updater.UpdateError):
            self.check(b"<html>not json</html>")


if __name__ == "__main__":
    unittest.main()
