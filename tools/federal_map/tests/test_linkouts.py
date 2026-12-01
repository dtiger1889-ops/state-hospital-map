"""Link out to the maps that already exist, where a visitor sees them: point to the detailed maps others already
publish (such as rfa.sc.gov's) instead of rebuilding them."""
import json
from html.parser import HTMLParser
from pathlib import Path

PAGE = Path(__file__).resolve().parents[1] / "page"
NEEDED = ["https://rfa.sc.gov/resources/data-services/analytics-mapping",        # RFA Hospital Service Areas
          "https://dph.sc.gov/public/data-maps-reports/find-health-facility",    # the state's facility map
          "https://careshq.org/ss_whatsnewitem/new-maps-hospital-drive-time/",   # statewide drive times
          "https://rfa.maps.arcgis.com/apps/instant/lookup/index.html?appid=689fd82b343045988251f0cbad8f1620"]


class _Finder(HTMLParser):
    """Records whether the element with the given id sits inside a <details> that starts closed (no open attribute),
    and whether it sits inside any <details> at all (a panel the visitor can fold away)."""
    def __init__(self, target):
        super().__init__()
        self.target, self.stack, self.inside, self.foldable = target, [], None, None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if a.get("id") == self.target:
            self.inside = any(t == "details" and not o for t, o in self.stack)
            self.foldable = any(t == "details" for t, _ in self.stack)
        if tag not in ("input", "br", "img", "meta", "link"):
            self.stack.append((tag, "open" in a))

    def handle_endtag(self, tag):
        if any(t == tag for t, _ in self.stack):
            while self.stack and self.stack.pop()[0] != tag:
                pass


def hidden_in_details(html, target="outbound"):
    f = _Finder(target)
    f.feed(html)
    return f.inside


def foldable(html, target="outbound"):
    f = _Finder(target)
    f.feed(html)
    return f.foldable


def test_every_existing_map_is_linked():
    urls = [o["url"] for o in json.loads((PAGE / "config" / "links.json").read_text(encoding="utf-8"))["outbound"]]
    assert [u for u in NEEDED if u not in urls] == []


BUILD_YOURS = "https://github.com/dtiger1889-ops/state-hospital-map"


def test_the_build_it_for_your_state_repo_is_linked_with_its_label_and_a_reason():
    rows = [o for o in json.loads((PAGE / "config" / "links.json").read_text(encoding="utf-8"))["outbound"]
            if o["url"] == BUILD_YOURS]
    assert len(rows) == 1, "exactly one entry points at the build-your-state repo"
    assert rows[0]["label"] == "Build this map for your state (code and guide)"
    assert rows[0]["why"].strip()


def test_related_maps_start_closed():
    # the Layers panel must not open with this section expanded; the section is its own heading in the menu, closed
    # until tapped
    assert hidden_in_details((PAGE / "index.html").read_text(encoding="utf-8")) is True


def test_negative_an_open_section_is_caught():
    assert hidden_in_details('<div id="m"><details open><summary>x</summary><div id="outbound"></div></details></div>') is False


def test_related_maps_fold_away():
    # the section folds away again once opened
    assert foldable((PAGE / "index.html").read_text(encoding="utf-8")) is True


def test_heading_does_not_say_more_detailed():
    # an old heading, "More detailed maps", read as if the other maps beat this one
    html = (PAGE / "index.html").read_text(encoding="utf-8")
    assert "More detailed maps" not in html and "<summary>Related maps and sources</summary>" in html


def test_negative_a_bare_list_does_not_fold():
    assert foldable('<div id="m"><p>More detailed maps</p><div id="outbound"></div></div>') is False
    assert hidden_in_details('<div id="m"><details open><summary>x</summary><div id="outbound"></div></details></div>') is False
