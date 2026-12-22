import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class StartBat(unittest.TestCase):
    """Regression test: a parenthesis in an echo inside a parenthesis block made start.bat crash at once."""

    def setUp(self):
        with open(os.path.join(ROOT, "start.bat"), "rb") as handle:
            self.raw = handle.read()
        self.lines = self.raw.decode("utf-8").splitlines()

    def test_no_parenthesis_blocks(self):
        for number, line in enumerate(self.lines, 1):
            self.assertFalse(re.search(r"\(\s*$", line), f"Line {number}: parenthesis block '{line}'")

    def test_no_parentheses_in_echo_text(self):
        for number, line in enumerate(self.lines, 1):
            if line.lower().startswith("echo "):
                self.assertNotRegex(line, r"[()]", f"Line {number}: {line}")

    def test_uses_crlf_and_no_bom(self):
        self.assertIn(b"\r\n", self.raw)
        self.assertNotIn(b"\n", self.raw.replace(b"\r\n", b""))
        self.assertFalse(self.raw.startswith(b"\xef\xbb\xbf"))

    def test_every_goto_target_exists(self):
        labels = {line[1:].strip().lower() for line in self.lines if line.startswith(":")}
        for line in self.lines:
            match = re.search(r"\bgoto\s+(\w+)", line, re.I)
            if match:
                self.assertIn(match.group(1).lower(), labels, line)

    def test_download_script_present(self):
        self.assertTrue(os.path.isfile(os.path.join(ROOT, "tools", "get-python.ps1")))


if __name__ == "__main__":
    unittest.main()
