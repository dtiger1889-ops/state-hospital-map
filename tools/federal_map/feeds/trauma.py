"""Trauma center levels for the emergency room campuses.

    PY tools/federal_map/feeds/trauma.py        print each listed campus and its levels

No network. The levels are read from the SC Department of Public Health's published trauma center list, as saved
(raw/trauma-levels-2026-11-29/dph_sc_trauma_system.html, from TRAUMA_URL): one heading per level
(adult I-IV, pediatric I-II), one list item per hospital under it. config/trauma_crosswalk.json says which licensed
campus each listed name means; it holds names only, never levels.

Rule: the published
designation list rules. The licensed hospital layer's trauma fields are a licensing record and are not used, not
even where the list is silent: a campus missing from the list has no trauma level.
"""
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

_TOOLS = str(Path(__file__).resolve().parents[2])
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)
from sc_data import paths  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import er_campuses  # noqa: E402

RAW_DIR = paths.RAW_ROOT / "trauma-levels-2026-11-29"
TRAUMA_HTML = RAW_DIR / "dph_sc_trauma_system.html"
TRAUMA_URL = "https://dph.sc.gov/professionals/healthcare-quality/ems-and-trauma/sc-trauma-system"
CROSSWALK = Path(__file__).resolve().parents[1] / "config" / "trauma_crosswalk.json"
HEADING = re.compile(r"^(Adult|Pediatric) Level (IV|I{1,3}) (Trauma )?Cent(er|ers)$")
REGION = re.compile(r"\s*\([^()]*Region\)\s*$")
LEVELS = ("I", "II", "III", "IV")


class TraumaError(ValueError):
    pass


class _ListParser(HTMLParser):
    """Collects (heading text, [list item text]) for every h2/h3 and the li items that follow it."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.sections, self._tag, self._buf = [], None, []

    def handle_starttag(self, tag, attrs):
        if tag in ("h2", "h3", "li"):
            self._tag, self._buf = tag, []

    def handle_data(self, data):
        if self._tag:
            self._buf.append(data)

    def handle_endtag(self, tag):
        if tag != self._tag:
            return
        text = " ".join("".join(self._buf).split())
        if tag in ("h2", "h3"):
            self.sections.append((text, []))
        elif self.sections:
            self.sections[-1][1].append(text)
        self._tag = None


def read_list(path=TRAUMA_HTML):
    """{listed name: {"adult": level or None, "pediatric": level or None}} from the saved state page. The region in
    brackets after each name is dropped. Stops when the page has no level headings, a heading has no hospitals, or
    one name is listed twice at the same age group."""
    p = _ListParser()
    p.feed(Path(path).read_text(encoding="utf-8"))
    out, found = {}, 0
    for head, items in p.sections:
        m = HEADING.match(head)
        if not m:
            continue
        found += 1
        group, level = m.group(1).lower(), m.group(2)
        if not items:
            raise TraumaError(f"the heading '{head}' lists no hospitals")
        for item in items:
            name = REGION.sub("", item)
            row = out.setdefault(name, {"adult": None, "pediatric": None})
            if row[group] is not None:
                raise TraumaError(f"{name} is listed twice as a {group} trauma center")
            row[group] = level
    if found == 0:
        raise TraumaError(f"no trauma level headings in {Path(path).name}")
    return out


def read_crosswalk(path=CROSSWALK):
    return json.loads(Path(path).read_text(encoding="utf-8"))["names"]


def levels(listed, crosswalk, campuses):
    """{license: {"adult", "pediatric", "listed_name"}} for each listed campus. campuses: feeds/er_campuses.py ER
    campuses. Stops on a listed name with no crosswalk row, a crosswalk row the list does not hold, a license that is
    not an emergency room campus, two names on one license, or a pair whose names share no word beyond the generic
    ones (er_campuses.same_name)."""
    by_lic = {c["license"]: c for c in campuses}
    missing = sorted(set(listed) - set(crosswalk))
    if missing:
        raise TraumaError(f"names on the state's trauma list with no row in {CROSSWALK.name}: {missing}")
    extra = sorted(set(crosswalk) - set(listed))
    if extra:
        raise TraumaError(f"{CROSSWALK.name} names hospitals the state's trauma list does not hold: {extra}")
    out = {}
    for name, lic in crosswalk.items():
        c = by_lic.get(lic)
        if c is None:
            raise TraumaError(f"{name} is matched to {lic}, which is not an emergency room campus on the map")
        if not er_campuses.same_name(name, c["name"]):
            raise TraumaError(f"{name} and {c['name']} ({lic}) share no name word; check {CROSSWALK.name}")
        if lic in out:
            raise TraumaError(f"{lic} is matched to two names: {out[lic]['listed_name']} and {name}")
        out[lic] = dict(listed[name], listed_name=name)
    return out


def load(campuses):
    return levels(read_list(), read_crosswalk(), campuses)


def load_if_present(campuses, path=None):
    """load(), except that no saved trauma list at all is not an error: a printed SKIP and {} (no hospital gets a
    trauma mark). A saved list the reader cannot parse still stops with TraumaError; so does a list the crosswalk
    does not match."""
    path = Path(path or TRAUMA_HTML)
    if not path.is_file():
        print(f"SKIP: no trauma list at {path.name} in {path.parent}; no hospital gets a trauma level "
              f"(inputs/README.md, 'The trauma center list')")
        return {}
    return levels(read_list(path), read_crosswalk(), campuses)


def main():
    campuses, _ = er_campuses.load()
    names = {c["license"]: c["name"] for c in campuses}
    lv = load(campuses)
    for lic, v in sorted(lv.items(), key=lambda kv: (LEVELS.index(kv[1]["adult"]) if kv[1]["adult"] else 9, kv[0])):
        print(f"{lic}  adult {v['adult'] or '-':<4} pediatric {v['pediatric'] or '-':<4} {names[lic]}")
    print(json.dumps({"listed": len(lv), "by_adult_level": {k: sum(1 for v in lv.values() if v["adult"] == k)
                                                           for k in LEVELS},
                      "pediatric": {k: sum(1 for v in lv.values() if v["pediatric"] == k) for k in ("I", "II")}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
