"""Shared test setup: in a fresh copy that has no map data yet, a test that reads it skips and names the file.

The map's built data (tools/federal_map/page/data/) and the saved source pulls (sc_data/paths.py RAW_ROOT, BULK) are
made by the feeds and are not shipped. A test or test module that stops on a missing file is reported as skipped,
"needs <file>: run the feeds first", only when that file's whole data folder is absent: page/data/ missing or empty,
or the pull's own folder under RAW_ROOT or BULK missing. Where the data folder exists, a missing file still fails.
"""
import sys
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))
from sc_data import paths  # noqa: E402

PAGE_DATA = TOOLS / "federal_map" / "page" / "data"


def _folder_gone(root, rel):
    if root == PAGE_DATA:
        return not root.is_dir() or not any(root.iterdir())
    return not rel.parts or not (root / rel.parts[0]).exists()


def missing_data(filename):
    """`needs <file>: ...` when `filename` lies in a data folder that is absent altogether, else None."""
    if not filename:
        return None
    p = Path(filename).absolute()
    for root in (PAGE_DATA, paths.RAW_ROOT, paths.BULK):
        try:
            rel = p.relative_to(root.absolute())
        except ValueError:
            continue
        if not _folder_gone(root, rel):
            return None
        try:
            shown = p.relative_to(paths.ROOT.absolute()).as_posix()
        except ValueError:
            shown = p.name
        return f"needs {shown}: run the feeds first"
    return None


def needs(*files):
    """A skip mark for a test that reads these data files (through a subprocess, say) when their folder is absent."""
    reasons = [r for r in (missing_data(f) for f in files if not Path(f).exists()) if r]
    return pytest.mark.skipif(bool(reasons), reason="; ".join(reasons))


def _skip_reason(excinfo):
    if excinfo is None or not isinstance(excinfo.value, FileNotFoundError):
        return None
    return missing_data(excinfo.value.filename)


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    rep = outcome.get_result()
    reason = _skip_reason(call.excinfo) if rep.failed else None
    if reason:
        rep.outcome = "skipped"
        rep.longrepr = (str(item.path), item.location[1] or 0, f"Skipped: {reason}")


@pytest.hookimpl(hookwrapper=True)
def pytest_make_collect_report(collector):
    outcome = yield
    rep = outcome.get_result()
    if rep.failed and getattr(rep, "longrepr", None) is not None:
        text = str(rep.longrepr)
        for root in (PAGE_DATA, paths.RAW_ROOT, paths.BULK):
            if "FileNotFoundError" in text and str(root.absolute()) in text.replace("\\\\", "\\"):
                start = text.replace("\\\\", "\\").find(str(root.absolute()))
                name = text.replace("\\\\", "\\")[start:].split("'")[0]
                reason = missing_data(name)
                if reason:
                    rep.outcome = "skipped"
                    rep.longrepr = (str(collector.path), 0, f"Skipped: {reason}")
                break
