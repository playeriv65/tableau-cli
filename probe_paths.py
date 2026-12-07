"""Locate the official MCP checkout next to this repository, also when running from a git worktree."""

import os
from pathlib import Path

PROBE = Path(__file__).resolve().parent


def main_checkout(start: Path = PROBE) -> Path:
    """The main checkout of this repository: in a worktree, `.git` is a file naming <main>/.git/worktrees/<name>."""
    marker = start / ".git"
    if marker.is_file():
        gitdir = Path(marker.read_text(encoding="utf-8").split(":", 1)[1].strip())
        return gitdir.parents[2]
    return start


def mcp_root() -> Path:
    """TABLEAU_MCP_ROOT, else the tableau-mcp checkout beside the main checkout of this repository."""
    return Path(os.environ.get("TABLEAU_MCP_ROOT") or main_checkout().parent / "tableau-mcp")
