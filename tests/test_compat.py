import ast
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MINIMUM = (3, 9)  # start.bat accepts Python 3.9 or newer


class OldestSupportedPython(unittest.TestCase):
    """The planner only uses the standard library and has to run on the oldest Python that start.bat accepts."""

    def test_all_sources_parse_with_the_grammar_of_the_oldest_python(self):
        checked = 0
        for folder, _, files in os.walk(ROOT):
            if any(part in folder for part in (".git", "__pycache__", ".venv", os.sep + "python", os.sep + "export")):  # .venv: third-party packages
                continue
            for name in files:
                if name.endswith(".py"):
                    path = os.path.join(folder, name)
                    with open(path, encoding="utf-8") as handle:
                        source = handle.read()
                    try:
                        ast.parse(source, filename=path, feature_version=MINIMUM)
                    except SyntaxError as error:
                        self.fail(f"{os.path.relpath(path, ROOT)} needs a newer Python than {MINIMUM}: {error}")
                    checked += 1
        self.assertGreater(checked, 10)

    def test_only_the_standard_library_is_imported(self):
        # No pip install on the friend's PC: every import must be standard library or the planner's own package.
        if not hasattr(sys, "stdlib_module_names"):
            self.skipTest("sys.stdlib_module_names needs Python 3.10 or newer (the check runs on newer Pythons)")
        own = {"app", "server", "cli"}
        stdlib = set(sys.stdlib_module_names)
        for folder in (os.path.join(ROOT, "app"), ROOT):
            for name in os.listdir(folder):
                if not name.endswith(".py"):
                    continue
                with open(os.path.join(folder, name), encoding="utf-8") as handle:
                    tree = ast.parse(handle.read())
                for node in ast.walk(tree):
                    modules = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                        [node.module] if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module else []
                    for module in modules:
                        self.assertIn(module.split(".")[0], stdlib | own, f"{name} imports {module}")


if __name__ == "__main__":
    unittest.main()
