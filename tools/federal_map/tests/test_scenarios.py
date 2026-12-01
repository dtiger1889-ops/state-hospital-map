"""Scenarios (feeds/scenarios.py). The truth tests read only saved outside files:
the text of Public Law 119-21, the senators' letter, the raw cost report cut and CMS's approved preprint."""
import csv
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

FM = Path(__file__).resolve().parents[1]
ROOT = FM.parents[1]
sys.path.insert(0, str(FM))
sys.path.insert(0, str(FM / "feeds"))
import check_layers  # noqa: E402
import scenarios  # noqa: E402

DATA = FM / "page" / "data"
RAW = scenarios.paths.RAW_ROOT
LAW = RAW / "closure-scenarios-2026-11-29" / "plaw_119-21_one_big_beautiful_bill_act.htm"
LETTER = RAW / "closure-scenarios-2026-11-29" / "markey_2025-06_letter_on_rural_hospitals.txt"
RPT = RAW / "sc-hospital-funding-2026-11"
PREPRINT = RAW / "sc-hospital-funding-2026-11" / "cms_sdp_preprint_SC_IPH_OPH_2024-07_2025-06.txt"
CUT = scenarios.paths.BULK / "hcris" / "sc"
FIXTURES = FM / "tests" / "fixtures"
# the build runs in a subprocess, so its missing inputs are checked here; in a fresh copy these tests skip
_INPUTS = [DATA / "hospitals.geojson", scenarios.MASTER, scenarios.AMOUNTS]
NEEDS_BUILD = pytest.mark.skipif(not all(p.is_file() for p in _INPUTS),
                                 reason="needs " + ", ".join(p.name for p in _INPUTS) + ": run the feeds first")
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December"]


@pytest.fixture(scope="module")
def built():
    f = DATA / "scenarios.json"
    if not f.exists():
        pytest.skip("scenarios.json not built")
    return {s["id"]: s for s in json.loads(f.read_text(encoding="utf-8"))["scenarios"]}


# ---- the law ----

def law_text():
    """Section 71116 of Public Law 119-21 as one line of text (the saved govinfo page, section start to section 71117)."""
    text = LAW.read_text(encoding="utf-8")
    a = text.index("SEC. 71116.")
    b = text.index("SEC. 71117.")
    return " ".join(re.sub(r"<[^>]+>", " ", text[a:b]).split())


def law_misses(law, text):
    """The law facts of a scenario that section 71116 does not say, as the strings searched for."""
    y, m, d = (int(x) for x in law["first_period"].split("-"))
    want = [f"{law['limit_pct']} percent", f"{law['step_points']} percentage points", f"{MONTHS[m - 1]} {d}, {y}"]
    return [w for w in want if w not in text]


def test_truth_scenarios_law(built):
    law = built["medicaid-2025-law"]["law"]
    assert law == {"limit_pct": 110, "step_points": 10, "first_period": "2028-01-01"}
    assert law_misses(law, law_text()) == []


def test_negative_law_fixture_saying_2027_fails():
    bad = {"limit_pct": 110, "step_points": 10, "first_period": "2027-01-01"}
    assert law_misses(bad, law_text()) == ["January 1, 2027"]


# ---- the senators' list ----

def letter_rows(text, state="SC"):
    """The rows of the letter's table whose state column is `state`, read line by line: the text before the district
    code ("SC-03") and the state column."""
    rows = []
    for line in text.splitlines():
        m = re.search(r"\b" + state + r"-\d\d\s+" + state + r"\b", line)
        if m:
            rows.append(" ".join(line[:m.start()].split()))
    return rows


def list_problems(hospitals, text):
    """Hospitals the letter does not list, and letter rows no hospital matches (matched by city at the end of a row)."""
    rows = letter_rows(text)
    problems, used = [], set()
    for h in hospitals:
        hit = [i for i, r in enumerate(rows) if r.upper().endswith(h["city"].upper()) and i not in used]
        if not hit:
            problems.append(f"{h['name']}, {h['city']}: not a South Carolina row of the letter")
        else:
            used.add(hit[0])
    problems += [f"letter row not in the scenario: {r}" for i, r in enumerate(rows) if i not in used]
    return problems


def test_truth_scenarios_named_list(built):
    hospitals = built["named-at-risk-2025"]["hospitals"]
    text = LETTER.read_text(encoding="utf-8", errors="replace")
    assert len(letter_rows(text)) == 5
    assert {h["city"] for h in hospitals} == {"Seneca", "Chester", "Mullins", "Orangeburg", "Abbeville"}
    assert list_problems(hospitals, text) == []


def test_negative_a_sixth_hospital_fails(built):
    hospitals = built["named-at-risk-2025"]["hospitals"] + [{"name": "Roper Hospital", "city": "Charleston"}]
    assert list_problems(hospitals, LETTER.read_text(encoding="utf-8", errors="replace")) != []


# ---- the money: a second, line-based reader of the raw cost report cut ----

def rpt_index():
    """{(ccn, fy_end ISO): [(report record number, file year)]} from the saved report index files, read line by line."""
    out = {}
    for year in (2022, 2023, 2024):
        for line in (RPT / f"hcris_hosp10_fy{year}_SC_rpt.csv").read_text(encoding="utf-8").splitlines():
            f = line.split(",")
            mm, dd, yyyy = f[6].split("/")
            out.setdefault((f[2], f"{yyyy}-{mm}-{dd}"), []).append((int(f[0]), year))
    return out


def cut_values(year, wanted):
    """{record number: {(worksheet, line, column): value}} for the wanted cells of one year's raw cut."""
    out = {}
    for line in (CUT / f"hosp10_fy{year}_SC_nmrc.csv").read_text(encoding="utf-8").splitlines():
        f = line.split(",")
        if len(f) == 5 and (f[1], f[2], f[3]) in wanted:
            out.setdefault(int(f[0]), {})[(f[1], f[2], f[3])] = float(f[4])
    return out


NET_INCOME = ("G300000", "02900", "00100")      # worksheet G-3 line 29
NET_PATIENT = ("G300000", "00500", "00100")     # worksheet G-3 line 5, net income from service to patients
EXTRA = ("S100001", "00500", "00100")           # worksheet S-10 line 5
EXTRA_OLD = ("S100000", "00500", "00100")       # the same line on the older form version one hospital's report uses


class Cut:
    def __init__(self):
        if not CUT.is_dir():
            pytest.skip("raw cost report cut not on this machine")
        self.index = rpt_index()
        wanted = {NET_INCOME, NET_PATIENT, EXTRA, EXTRA_OLD}
        self.cells = {y: cut_values(y, wanted) for y in (2022, 2023, 2024)}

    def figures(self, ccn, fy_end):
        """(net income, net income from patients, extra Medicaid) of the highest-numbered report of that hospital for
        that year end that carries net income (a replacement report has a higher number than the one it replaces)."""
        for rec, year in sorted(self.index.get((ccn, fy_end), []), reverse=True):
            c = self.cells[year].get(rec, {})
            if NET_INCOME in c:
                return c[NET_INCOME], c.get(NET_PATIENT), c.get(EXTRA, c.get(EXTRA_OLD))
        return None


@pytest.fixture(scope="module")
def cut():
    return Cut()


def sc_ccns():
    """{ccn: (name, city)} of the emergency rooms on the map that have a Medicare number of their own."""
    return {p["ccn"]: (p["name"], p["city"]) for p in scenarios.read_doors().values() if p.get("ccn")}


def money_problems(rows, cut):
    out = []
    for h in rows:
        if not h["compared"]:
            continue
        ccn = h["id"].split(":")[1]
        fig = cut.figures(ccn, h["fy_end"])
        if fig is None:
            out.append(f"{h['id']}: no report ending {h['fy_end']} in the cut")
            continue
        if h["net_income"] != fig[0]:
            out.append(f"{h['id']}: net income {h['net_income']} but the report says {fig[0]}")
        if h["extra_medicaid"] != fig[2]:
            out.append(f"{h['id']}: extra Medicaid {h['extra_medicaid']} but the report says {fig[2]}")
    return out


def approved_total():
    """The total dollar amount CMS approved for the year, from the saved preprint."""
    m = re.search(r"estimated total dollar amount.*?directed payment:\s*([\d,]+)",
                  PREPRINT.read_text(encoding="utf-8", errors="replace"), re.S)
    return int(m.group(1).replace(",", ""))


def test_truth_scenarios_money(built, cut):
    rows = built["medicaid-2025-law"]["hospitals"]
    assert sum(1 for h in rows if h["compared"]) == 46
    assert money_problems(rows, cut) == []
    assert approved_total() == 2_506_527_190
    assert sum(h["extra_medicaid"] for h in rows if h["compared"]) <= approved_total()


def test_negative_a_row_with_another_hospitals_net_income_fails(built, cut):
    rows = [dict(h) for h in built["medicaid-2025-law"]["hospitals"] if h["compared"]]
    rows[0]["net_income"], rows[1]["net_income"] = rows[1]["net_income"], rows[0]["net_income"]
    assert money_problems(rows, cut) != []


# ---- the break-even steps ----

STOPS = (0.1, 0.3, 0.5, 0.7)
EXPECT = {0.1: set(), 0.3: {"Oconee"}, 0.5: {"Oconee", "Carolina Pines", "Black River", "Beaufort", "Edgefield"},
          0.7: {"Oconee", "Carolina Pines", "Black River", "Beaufort", "Edgefield", "Laurens"}}


def raw_figures(cut):
    """{ccn: (net income, net income from patients, extra)} of each map emergency room's latest report in the cut that
    carries net income and the extra Medicaid line, found from the saved report index alone."""
    out = {}
    for ccn in sc_ccns():
        ends = sorted({e for (c, e) in cut.index if c == ccn}, reverse=True)
        for e in ends:
            fig = cut.figures(ccn, e)
            if fig:  # the latest report that carries net income; a hospital whose latest lacks line 5 is left out
                if fig[2] is not None:
                    out[ccn] = fig
                break
    return out


def crossings(figs, share, column=0):
    """ccns above zero before and below zero after `share` of their extra payments is taken away; column 0 is net income,
    column 1 the operating figure (net income from service to patients)."""
    return {c for c, f in figs.items() if f[column] is not None and f[column] >= 0
            and f[column] - share * f[2] < 0}


def named(ccns):
    names = sc_ccns()
    return {k for c in ccns for k in EXPECT[0.7] if k in names[c][0]}


def test_truth_scenarios_break_even(built, cut):
    figs = raw_figures(cut)
    assert len(figs) == 46
    got = {s: crossings(figs, s) for s in STOPS}
    assert [len(got[s]) for s in STOPS] == [0, 1, 5, 6]
    for s in STOPS:
        assert named(got[s]) == EXPECT[s] and len(named(got[s])) == len(got[s]), s
    page = built["medicaid-2025-law"]
    for st in page["stops"]:
        assert {h["id"].split(":")[1] for h in page["hospitals"] if scenarios.falls_below(h, st["share"])} == got[st["share"]]


def test_negative_operating_margin_count_differs(cut):
    figs = raw_figures(cut)
    on_operating = [len(crossings(figs, s, column=1)) for s in STOPS]
    assert on_operating != [0, 1, 5, 6]


# ---- a bill is a data entry ----

def page_hashes():
    page = FM / "page"
    return {str(p.relative_to(page)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(page.rglob("*")) if p.is_file()}


@NEEDS_BUILD
def test_scenario_added_without_code(tmp_path):
    before = page_hashes()
    out = tmp_path / "scenarios.json"
    r = subprocess.run([sys.executable, "-I", str(FM / "feeds" / "scenarios.py"), "--src",
                        str(FIXTURES / "scenario_extra.json"), "--out", str(out)], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    data = json.loads(out.read_text(encoding="utf-8"))
    extra = {s["id"]: s for s in data["scenarios"]}["example-future-bill"]
    assert len(extra["hospitals"]) == 63 and any(h["compared"] for h in extra["hospitals"])
    assert page_hashes() == before  # no page file, data file or config changed


def test_the_empty_collection_the_what_if_layers_load_is_written_by_the_feed(tmp_path):
    p = scenarios.write_empty_collection(tmp_path)
    assert p.name == "whatif_empty.geojson" and json.loads(p.read_text(encoding="utf-8")) == {
        "type": "FeatureCollection", "features": []}
    committed = DATA / "whatif_empty.geojson"
    if committed.is_file():
        assert committed.read_bytes() == p.read_bytes()  # the file the live page serves is this exact content


def test_every_file_the_layers_and_what_if_script_load_from_data_has_a_writer():
    """negative: a data file named in layers.json or whatif.js that no feed writes would be missing from a new
    state's build (whatif_empty.geojson was one). Every data file here must be named in a feed's source text."""
    layers = json.loads((FM / "page" / "config" / "layers.json").read_text(encoding="utf-8"))
    layers = layers["layers"] if isinstance(layers, dict) and "layers" in layers else layers
    named = {Path(l["file"]).name for l in layers if str(l.get("file", "")).startswith("data/")}
    named |= set(re.findall(r"data/([\w.-]+\.geojson)", (FM / "page" / "whatif.js").read_text(encoding="utf-8")))
    feed_text = "".join(p.read_text(encoding="utf-8") for p in (FM / "feeds").glob("*.py"))
    unwritten = sorted(n for n in named if n not in feed_text and n.rsplit(".", 1)[0] not in feed_text)
    assert not unwritten, f"no feed writes: {unwritten}"


def src_with(tmp_path, **changes):
    entry = json.loads((FIXTURES / "scenario_extra.json").read_text(encoding="utf-8"))["scenarios"][0]
    entry.update(changes)
    p = tmp_path / "src.json"
    p.write_text(json.dumps({"scenarios": [entry]}), encoding="utf-8")
    return p


def run_build(src, tmp_path):
    return subprocess.run([sys.executable, "-I", str(FM / "feeds" / "scenarios.py"), "--src", str(src), "--out",
                           str(tmp_path / "o.json")], capture_output=True, text=True)


@NEEDS_BUILD
def test_negative_a_hospital_with_no_emergency_room_stops_the_build(tmp_path):
    # hospital:420102 is Prisma Health Patewood Hospital: on the map, no emergency room
    src = src_with(tmp_path, kind="named_list", hospitals=[{"id": "hospital:420102", "note": None}])
    r = run_build(src, tmp_path)
    assert r.returncode == 1 and "hospital:420102" in r.stdout and "not an emergency room" in r.stdout


@NEEDS_BUILD
def test_negative_no_source_or_an_http_source_stops_the_build(tmp_path):
    r = run_build(src_with(tmp_path, sources=[]), tmp_path)
    assert r.returncode == 1 and "no source address" in r.stdout
    r = run_build(src_with(tmp_path, sources=[{"label": "x", "url": "http://example.org/x"}]), tmp_path)
    assert r.returncode == 1 and "not https" in r.stdout


def test_negative_a_stop_that_runs_a_list_out_stops_the_build(tmp_path, monkeypatch):
    import whatif
    real = whatif.what_if

    def runs_out(ranked, tracts, closed):
        res = real(ranked, tracts, closed)
        res["out_tracts"] = ["45001950100"]
        return res
    monkeypatch.setattr(whatif, "what_if", runs_out)
    with pytest.raises(scenarios.ScenarioError, match="raise CANDIDATES in pull_door_times.py and pull again"):
        scenarios.build()


# ---- check_layers --scenarios ----

def test_check_scenarios_passes_on_the_built_file(built):
    entries, problems = check_layers.check_scenarios(DATA / "scenarios.json")
    assert len(entries) == 3 and problems == []


def test_negative_a_scenario_with_an_empty_sources_list_fails(tmp_path):
    data = json.loads((DATA / "scenarios.json").read_text(encoding="utf-8"))
    data["scenarios"][0]["sources"] = []
    p = tmp_path / "s.json"
    p.write_text(json.dumps(data), encoding="utf-8")
    assert check_layers.check_scenarios(p)[1] != []


def test_negative_a_dollar_figure_with_no_report_year_fails(tmp_path):
    data = json.loads((DATA / "scenarios.json").read_text(encoding="utf-8"))
    h = next(h for h in data["scenarios"][0]["hospitals"] if h["compared"])
    h["fy_end"] = None
    p = tmp_path / "s.json"
    p.write_text(json.dumps(data), encoding="utf-8")
    assert any("report year" in x for x in check_layers.check_scenarios(p)[1])
