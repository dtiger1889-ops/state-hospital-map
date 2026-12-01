"""Make the map's link preview image (site/preview.png, 1200 by 630): the page as a wide screen first shows it.

    CPY tools/federal_map/make_site_preview.py [--base http://127.0.0.1:8803/]

Mirrors tools/funding_sankey/make_site_preview.py. Needs the page served on this PC (page/ or build/site/sc/). Run with the
camoufox venv python. Rerun when the map's look changes; build_site.py --target site copies the file to sc/assets/preview.png.
"""
import argparse
import sys
from pathlib import Path

from camoufox.sync_api import Camoufox

HERE = Path(__file__).resolve().parent
OUT = HERE / "site" / "preview.png"
W, H = 1200, 630


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default="http://127.0.0.1:8803/")
    ap.add_argument("--out", default=str(OUT))
    a = ap.parse_args(argv)
    with Camoufox(headless=True, main_world_eval=True) as browser:
        ctx = browser.new_context(viewport={"width": W, "height": H}, color_scheme="light")
        page = ctx.new_page()
        page.goto(a.base, wait_until="load")
        for _ in range(300):
            if page.evaluate("mw:!!(window.scMap && window.scMap.loaded() && window.scMap.areTilesLoaded())"):
                break
            page.wait_for_timeout(100)
        page.wait_for_timeout(2500)
        page.screenshot(path=a.out)
        ctx.close()
    print(f"make_site_preview: wrote {a.out} ({W} by {H})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
