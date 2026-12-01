"""The drive-to-the-door pull (feeds/pull_door_times.py): saved answers are bound to the request they answered, and
the candidate list is long enough for the truth review's router answers (drive-time fix audit findings 2 and 4)."""
import hashlib
import json
import sys
from pathlib import Path

import pytest

FM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FM / "feeds"))
import pull_door_times as pdt  # noqa: E402

AT = {"45001000100": (-81.0, 34.0), "45001000200": (-81.1, 34.1), "45001000300": (-81.2, 34.2)}
DOOR = (-81.05, 34.05)


def saved_dir(tmp_path, origins=("45001000100", "45001000200")):
    body = json.dumps({"code": "Ok", "durations": [[60.0 * (i + 1)] for i in range(len(origins))]}).encode()
    (tmp_path / "420004_0.json").write_bytes(body)
    manifest = {"420004_0.json": {"url": pdt.table_url([AT[o] for o in origins], DOOR), "origins": list(origins),
                                  "door": list(DOOR), "bytes": len(body),
                                  "sha256": hashlib.sha256(body).hexdigest(), "pulled": "2026-11-29"}}
    return manifest


def test_saved_answer_is_read_with_its_own_origins(tmp_path):
    m = saved_dir(tmp_path)
    assert pdt.saved_answers(m, tmp_path, {"420004": DOOR}, AT) == [
        ("420004_0.json", "420004", ["45001000100", "45001000200"])]


def test_changed_origin_list_is_not_relabelled(tmp_path):
    """The audit's scenario: one origin swapped, same batch length. The old code parsed batch 0 against today's
    origins and gave 45001000300 the time of 45001000200; now the saved file keeps its own origins, the missing pair
    gets a new batch number, and nothing is re-asked over the saved file."""
    m = saved_dir(tmp_path)
    saved = pdt.saved_answers(m, tmp_path, {"420004": DOOR}, AT)
    covered = {(o, c) for _, c, os_ in saved for o in os_}
    cands = {"45001000100": ["420004"], "45001000300": ["420004"], "45001000200": []}
    centers = [{"geoid": g} for g in sorted(AT)]
    assert pdt.jobs(cands, centers, covered, pdt.next_numbers(saved)) == [("420004", 1, ["45001000300"])]


def test_tampered_answer_stops(tmp_path):
    m = saved_dir(tmp_path)
    (tmp_path / "420004_0.json").write_bytes(b'{"code":"Ok","durations":[[1],[2]]}')
    with pytest.raises(ValueError, match="sha256"):
        pdt.saved_answers(m, tmp_path, {"420004": DOOR}, AT)


def test_moved_door_stops(tmp_path):
    m = saved_dir(tmp_path)
    with pytest.raises(ValueError, match="door"):
        pdt.saved_answers(m, tmp_path, {"420004": (-81.5, 34.5)}, AT)


def test_moved_tract_center_stops(tmp_path):
    m = saved_dir(tmp_path)
    moved = dict(AT, **{"45001000200": (-81.3, 34.3)})
    with pytest.raises(ValueError, match="origins"):
        pdt.saved_answers(m, tmp_path, {"420004": DOOR}, moved)


def test_unlisted_answer_file_stops(tmp_path):
    m = saved_dir(tmp_path)
    (tmp_path / "420009_0.json").write_bytes(b"{}")
    with pytest.raises(ValueError, match="no manifest"):
        pdt.saved_answers(m, tmp_path, {"420004": DOOR}, AT)


def test_real_saved_answers_all_check_out():
    mpath = pdt.RAW_DIR / "manifest.json"
    if not mpath.exists():
        pytest.skip("door times not pulled")
    centers = pdt.access.read_centers(pdt.RAW / "CenPop2020_Mean_TR45.txt")
    doors = {k.split(":", 1)[1]: v for k, v in pdt.check_times.hospital_points().items()}
    at = {c["geoid"]: (c["lon"], c["lat"]) for c in centers}
    m = json.loads(mpath.read_text(encoding="utf-8"))
    assert len(pdt.saved_answers(m, pdt.RAW_DIR, doors, at)) == len(m)


# ---- finding 2: the candidates hold the truth review's router answers ----
KEYFILE = pdt.paths.RAW_ROOT / "map-truth-review-2026-11-29" / "derived_compare.json"


def panel_misses(k):
    rows = [r for r in json.loads(KEYFILE.read_text(encoding="utf-8")) if r["id"].startswith("tract:")]
    centers = [c for c in pdt.access.read_centers(pdt.RAW / "CenPop2020_Mean_TR45.txt")
               if c["geoid"] in {r["tract"] for r in rows}]
    hbt = pdt.access.tract_ers(pdt.er_campuses.load()[0],
                               pdt.access.read_border_matched(pdt.RAW / "border_er_geocoded.csv"))
    cands = pdt.candidates(centers, pdt.access.read_cut(pdt.RAW / "opentimes_cut_sc_tract_to_er_tract.csv"), hbt, k)
    return [(r["tract"], key) for r in rows for key in ("osrm_n1", "osrm_n2")
            if r[key] and r[key].split(":", 1)[1] not in cands[r["tract"]]]


def test_candidates_hold_the_routers_nearest_two():
    """Review panel: the independent router's nearest and second-nearest emergency rooms are among the ones asked
    about, for all 171 tracts."""
    assert panel_misses(pdt.CANDIDATES) == []


def test_negative_four_candidates_miss_the_routers_second():
    """The old 4 leaves out the router's second for 5 panel tracts (two in Anderson by more than 2 minutes)."""
    assert len(panel_misses(4)) >= 5
