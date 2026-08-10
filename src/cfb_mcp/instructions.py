"""Guidance delivered to the model at connect.

The MCP server cannot assume the cfb-report skill is installed — in another
client, or on another machine, it will not be. This file is the guidance, and
carrying it here is what lets the server replace the skill rather than depend
on one sitting beside it.
"""

from __future__ import annotations

from functools import cache
from importlib.resources import files


@cache
def load_instructions() -> str:
    """Read the packaged instructions. Cached; the file never changes at runtime."""
    return files("cfb_mcp").joinpath("instructions.md").read_text(encoding="utf-8")
