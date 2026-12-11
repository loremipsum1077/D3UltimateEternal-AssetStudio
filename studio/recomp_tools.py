"""Find the NSD3Recomp checkout whose archive and pack readers the studio uses.

The studio does not carry its own copy of the game's archive reader or the PS4 pack
writer: those live in NSD3Recomp (tools/port10/cpk.py, tools/ps4/ps4pack.py). Clone
NSD3Recomp next to this repository, or set D3_RECOMP_DIR to its folder.
"""
import os
import sys
from pathlib import Path


def checkout():
    """The NSD3Recomp folder: D3_RECOMP_DIR, else a sibling folder named NSD3Recomp."""
    here = Path(__file__).resolve().parents[1]
    for candidate in (os.environ.get("D3_RECOMP_DIR"), here.parent / "NSD3Recomp"):
        if candidate and (Path(candidate) / "tools" / "port10" / "cpk.py").is_file():
            return Path(candidate).resolve()
    raise RuntimeError("NSD3Recomp not found: clone it next to this repository "
                       "or set D3_RECOMP_DIR to its folder")


def use(*parts):
    """Put NSD3Recomp's tools/<parts> on the import path, once."""
    path = str(checkout().joinpath("tools", *parts))
    if path not in sys.path:
        sys.path.insert(0, path)
