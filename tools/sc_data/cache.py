"""Download and verify raw files with a manifest.

    PY tools/sc_data/cache.py verify <manifest.json>

The manifest is a dict {file name: entry}. An entry holds url, filter, rows, bytes, sha256,
source_last_modified, national_bytes and, when the file is not next to the manifest, path
(project-root-relative, or absolute for the bulk folder). fetch() and stream_filter() fill entries
and skip a file already on disk with the manifest's sha256. verify() prints "OK <n> files" or names
each mismatch and exits 1.
"""
import hashlib
import json
import sys
import urllib.request
from pathlib import Path

_TOOLS = str(Path(__file__).resolve().parent.parent)
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

from sc_data import paths  # noqa: E402

CHUNK = 1 << 20
USER_AGENT = "state-hospital-map/1.0"


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(CHUNK), b""):
            h.update(chunk)
    return h.hexdigest()


def load_manifest(path):
    p = Path(path)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def save_manifest(manifest, path):
    Path(path).write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _entry_path(name, entry, base):
    p = entry.get("path")
    if not p:
        return Path(base) / name
    p = Path(p)
    return p if p.is_absolute() else paths.ROOT / p


def _stored_path(dest):
    dest = Path(dest).resolve()
    try:
        return dest.relative_to(paths.ROOT).as_posix()
    except ValueError:
        return dest.as_posix()


def _on_disk_matches(dest, manifest):
    dest = Path(dest)
    entry = manifest.get(dest.name)
    return bool(entry and dest.exists() and entry.get("sha256") == sha256_file(dest))


def _open(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": USER_AGENT}), timeout=120)


def _length(resp):
    v = resp.headers.get("Content-Length")
    return int(v) if v and v.isdigit() else None


def fetch(url, dest, manifest, filter_text="whole file"):
    """Download url to dest, add its manifest entry. Skips when dest is on disk with the manifest's sha256."""
    dest = Path(dest)
    if _on_disk_matches(dest, manifest):
        return manifest[dest.name]
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    h = hashlib.sha256()
    size = 0
    with _open(url) as resp, open(tmp, "wb") as out:
        national = _length(resp)
        modified = resp.headers.get("Last-Modified")
        for chunk in iter(lambda: resp.read(CHUNK), b""):
            out.write(chunk)
            h.update(chunk)
            size += len(chunk)
    tmp.replace(dest)
    entry = {"url": url, "filter": filter_text, "rows": None, "bytes": size, "sha256": h.hexdigest(),
             "source_last_modified": modified, "national_bytes": national, "path": _stored_path(dest)}
    manifest[dest.name] = entry
    return entry


def stream_filter(url, dest, keep_line, header_lines, manifest, filter_text):
    """Read the reply line by line and write only the lines keep_line(text) accepts.

    The first header_lines lines are always kept. national_bytes comes from Content-Length.
    Skips when dest is on disk with the manifest's sha256.
    """
    dest = Path(dest)
    if _on_disk_matches(dest, manifest):
        return manifest[dest.name]
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    h = hashlib.sha256()
    size = rows = 0
    with _open(url) as resp, open(tmp, "wb") as out:
        national = _length(resp)
        modified = resp.headers.get("Last-Modified")
        for i, raw in enumerate(resp):
            text = raw.decode("utf-8", errors="replace")
            if i < header_lines:
                keep = True
            else:
                keep = bool(keep_line(text))
                rows += keep
            if keep:
                b = text.encode("utf-8")
                out.write(b)
                h.update(b)
                size += len(b)
    tmp.replace(dest)
    entry = {"url": url, "filter": filter_text, "rows": rows, "bytes": size, "sha256": h.hexdigest(),
             "source_last_modified": modified, "national_bytes": national, "path": _stored_path(dest)}
    manifest[dest.name] = entry
    return entry


def verify(manifest, base=None):
    """Problems as a list of strings, empty when every file matches its entry.

    manifest is a dict or a path to a manifest file; files without a path are looked up next to it.
    """
    if isinstance(manifest, (str, Path)):
        base = base or Path(manifest).parent
        manifest = json.loads(Path(manifest).read_text(encoding="utf-8"))
    base = Path(base) if base else Path(".")
    problems = []
    for name, entry in sorted(manifest.items()):
        p = _entry_path(name, entry, base)
        if not p.exists():
            problems.append(f"{name}: file missing ({p})")
            continue
        size = p.stat().st_size
        if entry.get("bytes") is not None and size != entry["bytes"]:
            problems.append(f"{name}: {size} bytes on disk, manifest says {entry['bytes']}")
        want = entry.get("sha256")
        if not want:
            problems.append(f"{name}: manifest has no sha256")
        elif sha256_file(p) != want:
            problems.append(f"{name}: sha256 differs from the manifest")
    return problems


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 2 or argv[0] != "verify":
        print("usage: cache.py verify <manifest.json>")
        return 2
    mpath = Path(argv[1])
    if not mpath.exists():
        print(f"manifest not found: {mpath}")
        return 1
    manifest = json.loads(mpath.read_text(encoding="utf-8"))
    problems = verify(manifest, mpath.parent)
    if problems:
        for p in problems:
            print("MISMATCH " + p)
        return 1
    print(f"OK {len(manifest)} files")
    return 0


if __name__ == "__main__":
    sys.exit(main())
