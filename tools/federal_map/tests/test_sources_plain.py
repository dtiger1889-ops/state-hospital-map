"""The plain-words "Used for" lines on the map's source list keep every number the research file's own lines give,
and never call a hospital whose Medicare record ended "closed"."""
import importlib.util
import re
import sys
from pathlib import Path

FEEDS = Path(__file__).resolve().parents[1] / "feeds"
TOOLS = str(Path(__file__).resolve().parents[2])
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)
from sc_data import paths  # noqa: E402


def load_feed():
    sys.path.insert(0, str(FEEDS))
    spec = importlib.util.spec_from_file_location("hospitals_feed_plain", FEEDS / "hospitals.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


H = load_feed()


def research_used_for():
    out = {}
    for line in (paths.HOSPITAL_RAW / "SOURCES.md").read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 6 and cells[0] in H.RESEARCH_USED_FOR:
            out[cells[0]] = cells[5]
    return out


def numbers_lost(old, new):
    """Numbers in the research line (field-name years such as fy2026 count as 2026) missing from the plain line."""
    return sorted(set(re.findall(r"\d+(?:/\d+)?", old)) - set(re.findall(r"\d+(?:/\d+)?", new)))


def test_every_plain_line_keeps_the_research_numbers():
    old = research_used_for()
    assert set(old) == set(H.RESEARCH_USED_FOR), old.keys()
    lost = {k: numbers_lost(old[k], H.RESEARCH_USED_FOR[k]) for k in old}
    assert not any(lost.values()), lost


def test_negative_dropping_the_provider_types_is_caught():
    old = research_used_for()["7"]
    assert "16/17" in numbers_lost(old, H.RESEARCH_USED_FOR["7"].replace(" (Medicare provider types 16/17 and 7/17)", ""))


def test_ended_medicare_records_are_not_called_closed():
    assert "closed" not in H.RESEARCH_USED_FOR["5"]
    assert "Medicare record ended" in H.RESEARCH_USED_FOR["5"]
