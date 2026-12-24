import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core import paths


class SafePath(unittest.TestCase):
    def test_allowed_folders_keep_their_type(self):
        d = tempfile.mkdtemp()
        self.assertEqual(paths.safe_path(d), os.path.realpath(d))
        self.assertIsInstance(paths.safe_path(Path(d)), Path)
        self.assertIsNone(paths.safe_path(None))
        self.assertEqual(paths.safe_path(""), "")

    def test_outside_is_refused_until_opted_in(self):
        with self.assertRaises(SystemExit):
            paths.safe_path("/etc/hosts")
        with mock.patch.dict(os.environ, {paths.ENV: "/etc"}):
            self.assertTrue(paths.safe_path("/etc/hosts").endswith("hosts"))

    def test_a_link_cannot_escape(self):
        link = Path(tempfile.mkdtemp()) / "link"
        link.symlink_to("/etc/hosts")
        with self.assertRaises(SystemExit):
            paths.safe_path(str(link))


if __name__ == "__main__":
    unittest.main()
