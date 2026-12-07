"""Tests of the Tableau command line built by the private-desktop launcher (no Tableau needed)."""

import os
from pathlib import Path
from unittest import TestCase

from windows_desktop_process import tableau_arguments


class TableauArgumentsTest(TestCase):
    def test_log_directory_goes_inside_the_session_temp_folder(self):
        temp = os.path.join("D:\\", "Work", "Temp", "1")
        result = tableau_arguments([r"D:\Applications\Tableau\bin\tableau.exe", r"D:\w\book.twbx"], temp)
        self.assertEqual(result, [r"D:\Applications\Tableau\bin\tableau.exe",
                                  "-DLogDir=" + os.path.join(temp, "logs"), r"D:\w\book.twbx"])


class TempFolderTest(TestCase):
    def test_new_temp_takes_the_lowest_unused_number_and_prune_keeps_other_names(self):
        import tempfile
        from windows_desktop_process import _new_temp, _prune_temp

        with tempfile.TemporaryDirectory() as root:
            os.mkdir(os.path.join(root, "1"))
            os.mkdir(os.path.join(root, "keep"))
            self.assertEqual(_new_temp(root), os.path.join(root, "2"))
            _prune_temp(root)
            self.assertEqual(sorted(os.listdir(root)), ["keep"])


class WorkRootTest(TestCase):
    def test_folders_derive_from_the_work_root_and_the_env_var_wins(self):
        from unittest.mock import patch
        import tableau_work_root as work

        with patch.dict(os.environ, {work.ROOT_ENV: "D:/Work"}):
            self.assertEqual(str(work.temp_root()), str(Path("D:/Work") / "Temp"))
            self.assertEqual(str(work.sessions_root()), str(Path("D:/Work") / "Sessions"))
            self.assertEqual(str(work.shared_root()), str(Path("D:/Work") / "Shared"))
        with patch.dict(os.environ, {"LOCALAPPDATA": "D:/Profile/Local"}):
            os.environ.pop(work.ROOT_ENV, None)
            self.assertEqual(work.temp_root(), Path("D:/Profile/Local/Tableau CLI/Temp"))
