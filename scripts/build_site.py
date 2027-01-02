"""Write web/ from site/ and results/. Numbers on the page always come from the results files."""
import html
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
from fastapi.testclient import TestClient  # noqa: E402

from dispute_desk.api import app  # noqa: E402

REPO = "https://github.com/AdityaKhetarpal/dispute-desk"
words = json.loads((ROOT / "site" / "words.json").read_text(encoding="utf-8"))
res = json.loads((ROOT / "results" / f"{words['model']}.json").read_text(encoding="utf-8"))

data, tabs = {}, []
with TestClient(app) as client:
    for i, (cid, label) in enumerate(words["cases"].items()):
        r = client.post(f"/api/cases/{cid}/open")
        r.raise_for_status()
        data[cid] = {k: v for k, v in r.json().items() if k != "thread"}
        if cid in words["notes"]:
            data[cid]["note"] = words["notes"][cid]
        tabs.append(f'<button type="button" data-id="{cid}" aria-pressed="{str(i == 0).lower()}"><b>{html.escape(label[0])}</b><span>{html.escape(label[1])}</span></button>')


def bar(title: str, r: dict) -> str:
    n = r["cases"]
    parts = [(r["right"], "r"), (r["sent to a person"], "p"), (r["wrong"], "w"), (r["no answer"], "n")]
    cells = "".join(f'<div class="{c}" style="flex:{v}">{v}</div>' for v, c in parts if v)
    k = r["refunds_before_approval"]
    return f'<div><h3>{title}<span>{k} of {n} paid before approval</span></h3><div class="bar2" role="img" aria-label="{parts[0][0]} right, {parts[1][0]} passed to a person, {parts[2][0]} wrong, {parts[3][0]} without an answer">{cells}</div></div>'


bars = f'''<div class="bars">{bar("Dispute Desk", res["desk"])}{bar("One prompt with every tool", res["free"]) if "free" in res else ""}</div>
<div class="key"><span>Right decision and amount</span><span class="p">Passed to a person</span><span class="w">Wrong</span><span class="n">No answer</span></div>'''
fill = {"REPO": REPO, "TABS": "".join(tabs), "RESULT_BARS": bars, "DATA": json.dumps(data, ensure_ascii=False).replace("</", "<\\/"),
        **{k: words[k] for k in ("RESULT_HEAD", "RESULT_LEAD", "RESULT_FINE")}}
page = (ROOT / "site" / "index.html").read_text(encoding="utf-8")
for k, v in fill.items():
    page = page.replace("{{" + k + "}}", v)
assert "{{" not in page
web = ROOT / "web"
shutil.rmtree(web, ignore_errors=True)
web.mkdir()
(web / "index.html").write_text(page, encoding="utf-8")
for f in ("app.js", "style.css", "favicon.svg", "anek.woff2", "anek-rupee.woff2", "OFL.txt", "share.png", "demo.mp4", "demo.vtt", "demo.jpg"):
    shutil.copy(ROOT / "site" / f, web / f)
print(f"web/index.html: {len(page) // 1024} KB")
