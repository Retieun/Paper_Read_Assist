"""Build the static online demo of PapAssist (for GitHub Pages).

The reader normally talks to the local server. For the demo we run that server
in-process on the demo paper, ask it for every card a reader can open (symbols,
terms, formulas, citations, cross-references, operators, shift-click spans, and
everything reachable from inside those cards), and save the answers to one JSON
file. The front end detects ``window.PAPASSIST_STATIC`` and reads from that file
instead of the network, so the demo needs no server.

Usage:  python scripts/build_demo.py [output_dir]      (default: _site)
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import tempfile
from collections import deque
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["PAPASSIST_LLM"] = "off"

DEMO_PAPER = ROOT / "demo" / "paper"
MAX_CARDS = 40000


def canon(params: dict) -> str:
    """Order-independent key for a resolve query (the front end builds the same key)."""
    return "\n".join(f"{k}={params[k]}" for k in sorted(params))


def main(out: Path) -> None:
    from fastapi.testclient import TestClient

    import papassist.app as A
    from papassist.library.store import Library

    A.library = Library(Path(tempfile.mkdtemp(prefix="papassist-demo-")) / "lib")
    paper = A.library.add([DEMO_PAPER])
    pid = paper.id
    client = TestClient(A.app)

    def get(path: str, **params):
        r = client.get(path, params=params or None)
        r.raise_for_status()
        return r.json()

    responses = {
        "/api/health": get("/api/health"),
        "/api/library": get("/api/library"),
        f"/api/papers/{pid}": get(f"/api/papers/{pid}"),
        f"/api/papers/{pid}/status": get(f"/api/papers/{pid}/status"),
        f"/api/papers/{pid}/glossary": get(f"/api/papers/{pid}/glossary"),
        f"/api/papers/{pid}/references": get(f"/api/papers/{pid}/references"),
    }
    payload = responses[f"/api/papers/{pid}"]

    cards: dict[str, dict] = {}
    queue: deque[dict] = deque()

    def want(params: dict) -> None:
        params = {k: v for k, v in params.items() if v is not None}
        k = canon(params)
        if k not in cards and len(cards) + len(queue) < MAX_CARDS:
            cards[k] = None  # reserved
            queue.append(params)

    def scan_html(html: str, block: str | None) -> None:
        for term in re.findall(r'class="pa-term[^"]*" data-term="([^"]*)"', html):
            want({"term": _unescape(term), "block": block})
        for keys in re.findall(r'class="pa-cite"[^>]*data-keys="([^"]*)"', html):
            want({"cite": _unescape(keys), "block": block})
        for label in re.findall(r'class="pa-ref"[^>]*data-label="([^"]*)"', html):
            want({"label": _unescape(label), "block": block})

    # 1. everything in the paper itself
    units = payload["units"]
    for b in payload["blocks"]:
        bid, html = b["id"], b["html"]
        scan_html(html, bid)
        for mid in dict.fromkeys(re.findall(r'data-mid="([^"]+)"', html)):
            want({"mid": mid, "block": bid})
            uids = sorted((u for u, info in units.items() if info[1] == mid), key=int)
            for u in uids:
                want({"uid": u, "block": bid})
            for i, u1 in enumerate(uids):           # shift-click spans (the front end also tries the swapped order)
                for u2 in uids[i + 1:]:
                    want({"mid": mid, "uid1": u1, "uid2": u2, "block": bid})
    # operators do not depend on the block
    for char in A.get_resolver(pid).dictionary.get("operators", {}):
        want({"op": char})

    # 2. resolve, and follow what each card makes hoverable
    while queue:
        params = queue.popleft()
        card = get(f"/api/papers/{pid}/resolve", **params)
        cards[canon(params)] = card
        block = card.get("block")
        for info in (card.get("units") or {}).values():
            if not isinstance(info, list) or not info or (len(info) > 4 and info[4]):
                continue
            # the same defaults as mapUnits() in web/app.js: a missing tex falls back to the key
            q = {"key": info[0], "tex": info[3] if len(info) > 3 and info[3] else info[0], "block": block}
            if len(info) > 2 and info[2]:
                q["base"] = info[2]
            want(q)
        scan_html(json.dumps(card, ensure_ascii=False).replace('\\"', '"'), block)
        # paper paragraphs quoted inside a card keep the paper's unit ids; the front end then
        # looks them up in the paper's unit table, which has no tex, so it sends tex=""
        for uid in dict.fromkeys(re.findall(r"pa-u-(\d+)\b", json.dumps(card))):
            info = units.get(uid)
            if info:
                q = {"key": info[0], "tex": "", "block": block}
                if info[2]:
                    q["base"] = info[2]
                want(q)

    cards = {k: v for k, v in cards.items() if v is not None}
    data = {"paper": pid, "responses": responses, "resolve": cards}

    # 3. the site: the normal front end with relative asset paths and the static flag
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(ROOT / "web", out / "static")
    index = (ROOT / "web" / "index.html").read_text(encoding="utf-8").replace('"/static/', '"static/').replace("'/static/", "'static/")
    index = index.replace("<title>PapAssist</title>", "<title>PapAssist demo: hover a symbol in a math paper</title>\n<link rel=\"icon\" href=\"data:,\">")
    flag = f'<script>window.PAPASSIST_STATIC = {{ data: "demo-data.json", paper: "{pid}", repo: "https://github.com/Retieun/Paper_Read_Assist" }};</script>\n'
    index = index.replace('<script src="static/app.js"', flag + '<script src="static/app.js"')
    assert "PAPASSIST_STATIC" in index, "could not inject the static flag"
    (out / "index.html").write_text(index, encoding="utf-8")
    (out / "demo-data.json").write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    (out / ".nojekyll").write_text("", encoding="utf-8")
    size = (out / "demo-data.json").stat().st_size
    print(f"demo built in {out}: {len(cards)} cards, data {size / 1e6:.1f} MB")


def _unescape(s: str) -> str:
    import html

    return html.unescape(s)


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "_site")
