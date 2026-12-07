"""Where Tableau works: the work root and the folders derived from it.

Tableau's TEMP, the session folders with their workbook copies, the shared session and the deliverables all live
under one root outside the code repositories, because paths under them can end up recorded in a saved workbook.
Set TABLEAU_WORK_ROOT to choose a location. The default is a per-user directory.
Subfolder names are configured in tableau_cli_rules.json.
"""

import json
import os
from pathlib import Path

RULES_PATH = Path(__file__).with_name("tableau_cli_rules.json")
ROOT_ENV = "TABLEAU_WORK_ROOT"
_folders = None


def _config():
    global _folders
    if _folders is None:
        rules = json.loads(RULES_PATH.read_text(encoding="utf-8"))
        _folders = rules["workFolders"]
    return _folders


def work_root():
    local_app_data = os.environ.get("LOCALAPPDATA")
    default = Path(local_app_data) / "Tableau CLI" if local_app_data else Path.home() / ".tableau-cli"
    return Path(os.environ.get(ROOT_ENV) or default).expanduser().absolute()


def _folder(key):
    return work_root() / _config()[key]


def temp_root():
    """The parent of every launched Tableau's own TEMP folder (Temp/<n>)."""
    return _folder("temp")


def sessions_root():
    """Where session folders live (one per workbook, named like the workbook)."""
    return _folder("sessions")


def shared_root():
    """The folder of the always-on shared session."""
    return _folder("shared")
