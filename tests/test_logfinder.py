import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import config  # noqa: E402


def session(folder, name="log_2025.03.12_18-20-10_1.0.0.0.1", mtime=None):
    path = os.path.join(folder, name)
    os.makedirs(path, exist_ok=True)
    if mtime:
        os.utime(path, (mtime, mtime))
    return path


class FindLogFolders(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name

    def find(self, *roots):
        return config.find_log_dirs(extra_roots=roots, use_system=False)

    def test_launcher_layout(self):
        logs = os.path.join(self.root, "Battlestate Games", "Escape from Tarkov", "Logs")
        session(logs)
        session(logs, "log_2025.03.13_09-00-00_1.0.0.0.1")
        found = self.find(os.path.join(self.root, "Battlestate Games"))
        self.assertEqual([(f["path"], f["sessions"]) for f in found], [(logs, 2)])

    def test_steam_layout_with_build_folder(self):
        logs = os.path.join(self.root, "SteamLibrary", "steamapps", "common", "Escape from Tarkov", "build", "Logs")
        session(logs)
        self.assertEqual([f["path"] for f in self.find(os.path.join(self.root, "SteamLibrary", "steamapps", "common", "Escape from Tarkov"))], [logs])

    def test_found_by_content_not_by_folder_name(self):
        odd = os.path.join(self.root, "my own place", "tarkov logs here")
        session(odd)
        self.assertEqual([f["path"] for f in self.find(self.root)], [odd])

    def test_most_recently_used_folder_comes_first(self):
        old, new = os.path.join(self.root, "a", "Logs"), os.path.join(self.root, "b", "Logs")
        session(old, mtime=1_000_000_000)
        session(new, mtime=1_700_000_000)
        self.assertEqual([f["path"] for f in self.find(self.root)], [new, old])
        self.assertEqual(config.find_log_dir(extra_roots=[self.root], use_system=False), new)

    def test_folders_without_sessions_and_too_deep_ones_are_ignored(self):
        os.makedirs(os.path.join(self.root, "empty", "Logs"))
        deep = os.path.join(self.root, "1", "2", "3", "4", "5", "6", "Logs")
        session(deep)
        self.assertEqual(self.find(self.root), [])

    def test_missing_roots_and_duplicates_are_harmless(self):
        logs = os.path.join(self.root, "Logs")
        session(logs)
        found = self.find(self.root, self.root, os.path.join(self.root, "does-not-exist"), logs)
        self.assertEqual([f["path"] for f in found], [logs])

    def test_nothing_found_returns_none(self):
        self.assertIsNone(config.find_log_dir(extra_roots=[self.root], use_system=False))


class ResolveLogFolder(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.game = os.path.join(self.tmp.name, "Escape from Tarkov")
        self.logs = os.path.join(self.game, "Logs")
        session(self.logs)

    def test_logs_folder_itself(self):
        self.assertEqual(config.resolve_log_dir(self.logs), self.logs)

    def test_game_folder_resolves_to_the_logs_folder_inside(self):
        self.assertEqual(config.resolve_log_dir(self.game), self.logs)

    def test_folder_without_sessions_and_missing_folder(self):
        os.makedirs(os.path.join(self.tmp.name, "other"))
        self.assertIsNone(config.resolve_log_dir(os.path.join(self.tmp.name, "other")))
        self.assertIsNone(config.resolve_log_dir(os.path.join(self.tmp.name, "gone")))
        self.assertIsNone(config.resolve_log_dir(""))


class SteamLibraries(unittest.TestCase):
    def test_libraries_are_read_from_libraryfolders_vdf(self):
        with tempfile.TemporaryDirectory() as steam:
            os.makedirs(os.path.join(steam, "steamapps"))
            with open(os.path.join(steam, "steamapps", "libraryfolders.vdf"), "w", encoding="utf-8") as handle:
                handle.write('"libraryfolders"\n{\n\t"0"\n\t{\n\t\t"path"\t\t"C:\\\\Program Files (x86)\\\\Steam"\n\t}\n'
                             '\t"1"\n\t{\n\t\t"path"\t\t"D:\\\\Games\\\\SteamLibrary"\n\t}\n}\n')
            self.assertEqual(config.steam_libraries(steam),
                             [steam, "C:\\Program Files (x86)\\Steam", "D:\\Games\\SteamLibrary"])

    def test_missing_file_gives_only_the_steam_folder(self):
        with tempfile.TemporaryDirectory() as steam:
            self.assertEqual(config.steam_libraries(steam), [steam])


class SystemSearchIsSafe(unittest.TestCase):
    def test_search_of_this_pc_runs_and_returns_well_formed_results(self):
        for item in config.find_log_dirs():
            self.assertEqual(set(item), {"path", "sessions", "newest"})
            self.assertGreater(item["sessions"], 0)


if __name__ == "__main__":
    unittest.main()
