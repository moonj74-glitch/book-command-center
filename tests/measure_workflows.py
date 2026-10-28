"""Measures what AIs receive in five workflows, the 0.3.2 way and the 0.4 way, on a realistically sized book.

Run:  py -3 tests\\measure_workflows.py      (prints a table; changes nothing outside a temporary folder)

Sizes are measured exactly (bytes of each real HTTP response). Token figures are ESTIMATES at about 4 characters per
token for English text and JSON; no AI's actual token count is measured here. Each row says what the workflow
accomplished: a reused packet or "nothing changed" answer is a reference to earlier material, not new work.
"""
import json
import random
import sys
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))

from bookcc import access, assign, handoff, logic            # noqa: E402
from bookcc.scan import scan                                 # noqa: E402
from tests.fixture import make_docx                          # noqa: E402
from tests.test_release_040 import Env, coverage, pages, receipt   # noqa: E402

WORDS = ("consciousness experience brain neuron awareness qualia mind perception memory attention theory evidence "
         "philosophy science model signal pattern feeling self body world question problem explanation physical "
         "subjective objective integrated information global workspace higher order prediction error emergence "
         "complexity network cortex thalamus sleep dream anesthesia patient study experiment observer report").split()


def prose(rng, words):
    out, n = [], 0
    while n < words:
        k = rng.randint(80, 160)
        out.append(" ".join(rng.choice(WORDS) for _ in range(k)).capitalize() + ".")
        n += k
    return out


def est(n_chars):
    return round(n_chars / 4)


def main():
    env = Env()
    rows = []
    try:
        con, rng = env.con, random.Random(7)
        chapters = {}
        for i in range(1, 21):
            paras = [f"Chapter {i}: Part {i} of the argument"] + prose(rng, 4500)
            make_docx(env.moc / f"MOC C{i}v5 - Part {i}.docx", paras)
            chapters[i] = paras
        ms = ["The Mystery of Consciousness"] + [p for i in range(1, 21) for p in chapters[i]]
        make_docx(env.moc / "MOC Mv5 - The Mystery of Consciousness.docx", ms)
        scan(con, env.cfg)
        for u in [f"C{i}" for i in range(1, 21)] + ["M"]:
            name = "MOC Mv5 - The Mystery of Consciousness.docx" if u == "M" else f"MOC {u}v5 - Part {u[1:]}.docx"
            f = con.execute("SELECT id FROM files WHERE name=?", (name,)).fetchone()
            logic.accept(con, env.cfg, f["id"], "measurement")
        access.set_next_action(con, "MOC", "Content review of the accepted manuscript", "Claude")
        access.set_hold(con, "MOC", "C14", "Keep the case studies")

        def size(*paths):
            return sum(len(env.get(p)[1]) for p in paths)

        acc = {r["unit"]: r for r in con.execute("SELECT * FROM accepted WHERE code='MOC' AND superseded_at IS NULL")}
        words_ms = sum(len(p.split()) for p in ms)

        # 1. resume an assignment
        a = assign.create(con, "MOC", "review", "Claude", "Content review of MOC Mv5 for the multi-AI round.")
        old = size("/api/book/MOC", "/api/book/MOC/access?task=review", "/api/work?book=MOC")
        new = size("/api/resume/MOC?task=review&ai=Claude", f"/api/assignment/{a['id']}")
        rows.append(("Resume an assignment", old, new,
                     "0.3.2: book + access + work lists; 0.4: one resume answer + the assignment card"))

        # 2. repair one finding in chapter 6
        c6 = acc["C6"]
        old = size("/api/book/MOC", "/api/book/MOC/accepted/C6", "/api/work?book=MOC")
        r = assign.create(con, "MOC", "drafting", "Claude", "Repair finding MOC-0001 in chapter 6.", scope="C6")
        new = size(f"/api/resume/MOC?task=drafting&ai=Claude&assignment={r['id']}") + sum(
            len(json.dumps(p)) for p in pages(env, f"A{c6['id']}", 40000))
        rows.append(("Repair one finding (chapter 6)", old, new,
                     "both include chapter 6's full text once; 0.4 replaces the whole-book listing with a scoped answer"))

        # 3. repeat an unchanged request
        p1 = handoff.create(con, env.cfg, "MOC", "review", "Claude")
        p2 = handoff.create(con, env.cfg, "MOC", "review", "Claude")
        packet_bytes = sum(e.stat().st_size for e in Path(p1["path"]).rglob("*") if e.is_file())
        rev = env.jget("/api/resume/MOC")[1]["revision"]
        old = size("/api/book/MOC", "/api/book/MOC/access?task=review") + len(env.get(f"/api/book/MOC/accepted/M")[1])
        new = size(f"/api/changes?since={rev}&book=MOC")
        rows.append(("Repeat an unchanged request", old, new,
                     f"0.3.2: fetch the book and manuscript again; 0.4: 'changes since' says nothing changed and the "
                     f"existing packet is returned (reused: {p2['reused']}, {packet_bytes:,} bytes not copied again). "
                     f"Nothing is re-read or re-reviewed: this is a reference to earlier material, not new work"))

        # 4. change one chapter
        rev = env.jget("/api/resume/MOC")[1]["revision"]
        f9 = con.execute("SELECT * FROM files WHERE name='MOC C9v5 - Part 9.docx'").fetchone()
        make_docx(Path(f9["path"]), chapters[9][:-1] + ["A substantively revised closing paragraph."])
        scan(con, env.cfg)
        old = size("/api/book/MOC") + sum(len(env.get(f"/api/file/{x['id']}")[1]) for x in con.execute(
            "SELECT id FROM files WHERE book='MOC' AND name LIKE 'MOC C%v5 - Part %'"))
        ch = env.jget(f"/api/changes?since={rev}&book=MOC")[1]
        changed = [x["ref"] for x in ch["files"]]
        new = size(f"/api/changes?since={rev}&book=MOC") + sum(len(json.dumps(p)) for x in changed for p in pages(env, x, 40000))
        rows.append(("Change one chapter (find and read it)", old, new,
                     f"0.3.2: re-read every chapter to find the change; 0.4: 'changes since' names {', '.join(changed)}, read only that"))

        # 5. whole-book review
        mref = f"A{acc['M']['id']}"
        old = len(env.get(f"/api/book/MOC/accepted/M")[1]) + sum(len(env.get(f"/api/book/MOC/accepted/C{i}")[1]) for i in range(1, 21))
        rv = assign.create(con, "MOC", "review", "Gemini", "Whole-book review of MOC Mv5.")
        card = env.jget(f"/api/assignment/{rv['id']}")[1]
        inside = sum(1 for i in card["inputs"] if i.get("in_manuscript"))
        pgs = pages(env, mref, 40000)
        new = size(f"/api/resume/MOC?task=review&ai=Gemini") + sum(len(json.dumps(p)) for p in pgs)
        st, res = env.post_json("/api/receipts", receipt(card, coverage(pgs), text="Whole-book review."))
        rows.append(("Whole-book review (manuscript + chapters)", old, new,
                     f"{words_ms:,}-word manuscript; {inside} of 20 chapters' extracted text matched inside it, so "
                     f"not paged twice; {len(pgs)} pages of at most 40,000 characters; receipt {res['state']}, "
                     f"extracted-text coverage {'complete (page fingerprints checked)' if res['validation']['coverage']['complete'] else 'incomplete'}"
                     f" -- evidence of text delivered, not of reading or judgment"))
    finally:
        env.close()
    print(f"{'Workflow':44} {'0.3.2 bytes':>12} {'0.4 bytes':>11} {'est. tokens 0.3.2':>18} {'est. tokens 0.4':>16} {'saved':>6}")
    for name, old, new, note in rows:
        print(f"{name:44} {old:>12,} {new:>11,} {est(old):>18,} {est(new):>16,} {(1 - new / old):>6.0%}")
        print(f"    {note}")
    print("\nBytes are measured (real HTTP responses). Tokens are estimates (characters / 4), not measured counts.")
    return rows


if __name__ == "__main__":
    main()
