import json
import threading
from functools import partial
from http.server import HTTPServer, SimpleHTTPRequestHandler

import pytest

from sc_data import cache


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


@pytest.fixture
def server(tmp_path):
    root = tmp_path / "www"
    root.mkdir()
    (root / "big.csv").write_bytes(b"id,v\n42a,1\n37b,2\n42c,3\n")
    srv = HTTPServer(("127.0.0.1", 0), partial(Quiet, directory=str(root)))
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()
    srv.server_close()


def test_fetch_and_skip(server, tmp_path):
    m = {}
    dest = tmp_path / "out" / "big.csv"
    e = cache.fetch(server + "/big.csv", dest, m)
    assert e["bytes"] == dest.stat().st_size and e["sha256"] == cache.sha256_file(dest)
    assert e["national_bytes"] == e["bytes"]
    first = dest.stat().st_mtime_ns
    cache.fetch(server + "/nothing-there.csv", dest, m)  # on disk with same sha256: no request made
    assert dest.stat().st_mtime_ns == first


def test_stream_filter(server, tmp_path):
    m = {}
    dest = tmp_path / "sc.csv"
    e = cache.stream_filter(server + "/big.csv", dest, lambda t: t.startswith("42"), 1, m, "id starts with 42")
    assert dest.read_text(encoding="utf-8") == "id,v\n42a,1\n42c,3\n"
    assert e["rows"] == 2 and e["national_bytes"] == len("id,v\n42a,1\n37b,2\n42c,3\n")
    assert e["filter"] == "id starts with 42" and e["bytes"] == dest.stat().st_size


def test_verify_ok_and_cli(server, tmp_path, capsys):
    m = {}
    cache.fetch(server + "/big.csv", tmp_path / "big.csv", m)
    mp = tmp_path / "manifest.json"
    cache.save_manifest(m, mp)
    assert cache.verify(mp) == []
    assert cache.main(["verify", str(mp)]) == 0
    assert capsys.readouterr().out.strip() == "OK 1 files"


def test_verify_names_a_changed_byte(server, tmp_path, capsys):
    m = {}
    dest = tmp_path / "big.csv"
    cache.fetch(server + "/big.csv", dest, m)
    mp = tmp_path / "manifest.json"
    cache.save_manifest(m, mp)
    data = bytearray(dest.read_bytes())
    data[-3] ^= 1  # one byte changed, same size
    dest.write_bytes(bytes(data))
    assert cache.main(["verify", str(mp)]) == 1
    out = capsys.readouterr().out
    assert "big.csv" in out and "sha256" in out


def test_verify_missing_file(tmp_path, capsys):
    mp = tmp_path / "manifest.json"
    mp.write_text(json.dumps({"gone.csv": {"bytes": 1, "sha256": "x"}}), encoding="utf-8")
    assert cache.main(["verify", str(mp)]) == 1
    assert "gone.csv" in capsys.readouterr().out
