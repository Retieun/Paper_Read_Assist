import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_demo_site_builds_and_answers_from_the_data_file(tmp_path, monkeypatch):
    sys.path.insert(0, str(ROOT / "scripts"))
    import build_demo

    monkeypatch.setattr(build_demo, "MAX_CARDS", 300)          # keep the test fast
    out = tmp_path / "site"
    build_demo.main(out)
    index = (out / "index.html").read_text(encoding="utf-8")
    assert "window.PAPASSIST_STATIC" in index
    assert '"/static/' not in index                              # relative paths, so the site works under /<repo>/
    assert (out / "static" / "app.js").exists() and (out / "static" / "vendor" / "mathjax4" / "tex-chtml.js").exists()
    data = json.loads((out / "demo-data.json").read_text(encoding="utf-8"))
    pid = data["paper"]
    paper = data["responses"][f"/api/papers/{pid}"]
    assert paper["title"].startswith("Persistent Betti numbers")
    assert len(data["resolve"]) >= 100
    # keys are order-independent, as the front end expects
    assert all(k.split("\n") == sorted(k.split("\n"), key=lambda l: l.split("=", 1)[0]) for k in data["resolve"])
