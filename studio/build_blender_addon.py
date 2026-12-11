"""Build the small, source-only Blender add-on zip (no game data)."""
import argparse
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED, ZipInfo


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("out",type=Path)
    out=p.parse_args().out
    source=Path(__file__).with_name("blender_panel.py")
    with ZipFile(out,"x",ZIP_DEFLATED) as z:
        info=ZipInfo("d3_asset_studio/__init__.py",(2026,1,1,0,0,0))
        info.compress_type=ZIP_DEFLATED
        z.writestr(info,source.read_bytes())


if __name__=="__main__":
    main()
