"""Build the D3 Studio Blender add-on zip: source only, no game data.

The add-on is one module (blender_studio.py, installed as the d3_studio package); it imports
the rest of the studio from the checkout its settings name."""
import argparse
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED, ZipInfo


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("out", type=Path)
    out = p.parse_args().out
    source = Path(__file__).with_name("blender_studio.py")
    with ZipFile(out, "x", ZIP_DEFLATED) as z:
        info = ZipInfo("d3_studio/__init__.py", (2026, 1, 1, 0, 0, 0))
        info.compress_type = ZIP_DEFLATED
        z.writestr(info, source.read_bytes())


if __name__ == "__main__":
    main()
