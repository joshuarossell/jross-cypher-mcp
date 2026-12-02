"""Mini eval: models x modes x questions, graded by result-set comparison with gold Cypher.

    python -m eval.run_eval --check-gold                 # just run + print gold results
    python -m eval.run_eval                              # full run (2 models x 2 modes)
    python -m eval.run_eval --only q01,q09 --configs large:freeform
    python -m eval.run_eval --grade eval\\results\\run_XXXX.jsonl   # re-grade, no LLM calls

Runs are sequential. Configs are interleaved per question so each model's Groq
token-per-minute window recovers while the other model runs.

Grading. A tool result "matches" if, projected onto some ordered subset of its columns,
it equals the gold result set (order-insensitive; a single row holding a list also
matches a one-column gold set).
- result_match (PRIMARY): the LAST successful data-returning tool call matches and the
  final answer is non-empty. (An earlier "ANY call" rule over-credited runs that found
  the right rows, then kept querying and answered wrongly or not at all.)
- result_match_any (lenient): any successful tool call matches.
- answer_mentions: every gold value appears in the final answer text (gold sets of
  <= 15 values only). Credits correct answers that were assembled from several tool
  results, but does not penalise extra names.
"""
from __future__ import annotations

import argparse
import asyncio
import itertools
import json
import sys
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from client.chat import (discover_tools, make_llm, open_mcp, resolve_model,  # noqa: E402
                         run_question)
from server.cypher_server import _read  # noqa: E402
from server.validator import extract_labels_and_types  # noqa: E402

import logging  # noqa: E402



def quiet_logs() -> None:
    logging.getLogger().setLevel(logging.WARNING)
    for name in ("httpx", "httpcore", "openai", "mcp", "neo4j"):
        logging.getLogger(name).setLevel(logging.WARNING)


quiet_logs()

RESULTS = ROOT / "eval" / "results"
DEFAULT_CONFIGS = ["large:freeform", "small:freeform", "large:curated", "small:curated"]
KNOWN_LABELS = {"User", "Computer", "Group", "Domain", "OU", "GPO"}
KNOWN_RELS = {"MemberOf", "AdminTo", "HasSession", "CanRDP", "GenericAll", "GenericWrite",
              "WriteDacl", "Owns", "AllowedToDelegate", "Contains", "GPLink"}


# ------------------------------------------------------------------ normalisation
def norm(v):
    if isinstance(v, dict):
        if "nodes" in v and isinstance(v["nodes"], list):  # serialised Path
            return norm([n.get("name") if isinstance(n, dict) else n for n in v["nodes"]])
        if "name" in v:
            return norm(v["name"])
        return tuple(sorted((k, norm(x)) for k, x in v.items()))
    if isinstance(v, (list, tuple)):
        return tuple(norm(x) for x in v)
    if isinstance(v, bool) or v is None:
        return v
    if isinstance(v, float):
        return int(v) if v.is_integer() else round(v, 6)
    if isinstance(v, int):
        return v
    return str(v).strip().upper()


def gold_rows(cypher: str) -> set[tuple]:
    rows, _, _ = _read(cypher, cap=10000)
    return {tuple(norm(r[k]) for k in r) for r in rows}


def payload_to_rows(name: str, payload: dict) -> list[dict]:
    """Turn any successful tool payload into a list of row dicts."""
    if not isinstance(payload, dict) or not payload.get("ok"):
        return []
    if "rows" in payload:
        return payload["rows"]
    if name == "find_kerberoastable_users":
        return payload.get("users", [])
    if name == "shortest_path_to_domain_admins" and payload.get("path_found"):
        return [{"path": [n["name"] for n in payload["nodes"]], "source": payload["source"]}]
    return []


def rows_match(cand: list[dict], gold: set[tuple]) -> bool:
    if not cand:
        return gold == set()
    k = len(next(iter(gold))) if gold else 0
    cols = list(cand[0].keys())
    if k == 0:
        return False
    for perm in itertools.permutations(cols, k) if len(cols) <= 8 else []:
        try:
            proj = {tuple(norm(r.get(c)) for c in perm) for r in cand}
        except TypeError:
            continue
        if proj == gold:
            return True
    if k == 1 and len(cand) == 1:  # single row with a collected list
        gold_vals = {g[0] for g in gold}
        for c in cols:
            v = cand[0][c]
            if isinstance(v, list) and {norm(x) for x in v} == gold_vals:
                return True
    return False


def answer_mentions(answer: str | None, gold: set[tuple]) -> bool | None:
    vals = {x for row in gold for x in row if not isinstance(x, tuple)} | \
           {x for row in gold for t in row if isinstance(t, tuple) for x in t}
    if not vals or len(vals) > 15:
        return None
    a = (answer or "").upper()
    for ch in "‐‑‒–—−":  # model often emits unicode hyphens
        a = a.replace(ch, "-")
    return all(str(v) in a for v in vals)


def grade(rec: dict, gold: set[tuple]) -> dict:
    data_calls = [tc for tc in rec["tool_calls"]
                  if tc["name"] != "get_schema" and isinstance(tc["result"], dict)
                  and tc["result"].get("ok")]
    matches = [rows_match(payload_to_rows(tc["name"], tc["result"]), gold)
               for tc in data_calls]
    answered = bool((rec.get("final_answer") or "").strip()) and         not (rec.get("final_answer") or "").startswith("[LLM error")
    cy = [tc for tc in rec["tool_calls"] if tc["name"] == "run_cypher"]
    halluc = 0
    for tc in cy:
        q = (tc.get("arguments") or {}).get("query") or ""
        labels, rels = extract_labels_and_types(q)
        if labels - KNOWN_LABELS or rels - KNOWN_RELS:
            halluc += 1
    return {"result_match": bool(matches) and matches[-1] and answered,
            "result_match_any": any(matches), "answered": answered,
            "answer_mentions": answer_mentions(rec["final_answer"], gold),
            "cypher_calls": len(cy), "invalid_queries": sum(1 for tc in cy if not tc["ok"]),
            "hallucinated_queries": halluc,
            "llm_errors": sum(1 for e in rec["errors"] if not e["type"].startswith("rate_limit")),
            "rate_limit_waits": sum(1 for e in rec["errors"] if e["type"].startswith("rate_limit"))}


# ------------------------------------------------------------------ summary
def pct(a, b):
    return f"{100 * a / b:.0f}%" if b else "n/a"


def summarize(recs: list[dict], questions: list[dict], out_md: Path, src: Path) -> str:
    diff = {q["id"]: q["difficulty"] for q in questions}
    by_cfg = defaultdict(list)
    for r in recs:
        by_cfg[(r["model"], r["mode"])].append(r)
    levels = ["easy", "medium", "hard"]
    L = [f"# Mini eval results\n", f"Source: `{src.relative_to(ROOT).as_posix()}`  ",
         f"Generated: {datetime.now().isoformat(timespec='seconds')}  ",
         f"Questions: {len(questions)} | runs: {len(recs)}\n",
         "Both models are reasoning models (gpt-oss); latency includes reasoning tokens "
         "and Groq free-tier 429 back-off waits (shown separately).\n",
         "## Accuracy and error rates by configuration\n",
         "| model | mode | result-set acc (last call) | " +
         " | ".join(f"{l} acc" for l in levels) +
         " | result-set acc (any call) | answer-mentions acc | empty answers "
         "| invalid-query rate | hallucinated label/rel rate | "
         "avg latency (s) | avg latency excl. 429 waits (s) | avg tool calls | LLM errors |",
         "|---" * 15 + "|"]
    for (model, mode), rs in sorted(by_cfg.items()):
        g = [r["grade"] for r in rs]
        n = len(rs)
        acc = sum(x["result_match"] for x in g)
        lv = []
        for l in levels:
            sub = [r for r in rs if diff.get(r["qid"]) == l]
            lv.append(f"{sum(r['grade']['result_match'] for r in sub)}/{len(sub)}")
        am = [x["answer_mentions"] for x in g if x["answer_mentions"] is not None]
        cq = sum(x["cypher_calls"] for x in g)
        lat = sum(r["latency_s"] for r in rs) / n
        wait = sum(sum(e.get("wait_s", 0) for e in r["errors"]) for r in rs) / n
        L.append(f"| {model} | {mode} | {acc}/{n} ({pct(acc, n)}) | " + " | ".join(lv) +
                 f" | {sum(x['result_match_any'] for x in g)}/{n} "
                 f"| {sum(am)}/{len(am)} ({pct(sum(am), len(am))}) "
                 f"| {sum(not x['answered'] for x in g)} "
                 f"| {sum(x['invalid_queries'] for x in g)}/{cq} "
                 f"({pct(sum(x['invalid_queries'] for x in g), cq)}) "
                 f"| {sum(x['hallucinated_queries'] for x in g)}/{cq} "
                 f"({pct(sum(x['hallucinated_queries'] for x in g), cq)}) "
                 f"| {lat:.1f} | {lat - wait:.1f} "
                 f"| {sum(len(r['tool_calls']) for r in rs) / n:.1f} "
                 f"| {sum(x['llm_errors'] for x in g)} |")
    L += ["", "Invalid-query and hallucination rates are per `run_cypher` call "
          "(n/a in curated mode when no Cypher was written).\n",
          "## Per-question result: ✓ = last-call result-set match; (✓) = matched only on an earlier call; ✗ = no match; +A = answer mentions all gold values\n"]
    cfgs = sorted(by_cfg)
    L.append("| id | difficulty | " + " | ".join(f"{m.split('/')[-1]} {md}" for m, md in cfgs)
             + " |")
    L.append("|---|---|" + "---|" * len(cfgs))
    idx = {(r["qid"], r["model"], r["mode"]): r for r in recs}
    for q in questions:
        cells = []
        for c in cfgs:
            r = idx.get((q["id"], *c))
            if r is None:
                cells.append("—")
                continue
            g = r["grade"]
            c0 = "✓" if g["result_match"] else "(✓)" if g["result_match_any"] else "✗"
            cells.append(c0 + (" +A" if g["answer_mentions"] else ""))
        L.append(f"| {q['id']} | {q['difficulty']} | " + " | ".join(cells) + " |")
    L += ["", "## Questions\n"] + [f"- **{q['id']}** ({q['difficulty']}): {q['question']}"
                                    for q in questions]
    md = "\n".join(L) + "\n"
    out_md.write_text(md, encoding="utf-8")
    return md


# ------------------------------------------------------------------ main
def load_questions(only: str | None) -> list[dict]:
    qs = yaml.safe_load((ROOT / "eval" / "questions.yaml").read_text(encoding="utf-8"))
    if only:
        keep = set(only.split(","))
        qs = [q for q in qs if q["id"] in keep]
    return qs


async def run_all(args, questions, golds, out: Path) -> list[dict]:
    llm = make_llm()
    configs = [tuple(c.split(":")) for c in args.configs.split(",")]
    recs = []
    async with open_mcp() as session:
        quiet_logs()
        tools = {m: await discover_tools(session, m) for m in ("freeform", "curated")}
        total = len(questions) * len(configs)
        i = 0
        for q in questions:
            for model, mode in configs:
                i += 1
                print(f"[{i}/{total}] {q['id']} {resolve_model(model)} {mode}: {q['question']}")
                rec = await run_question(session, llm, tools[mode], model, mode,
                                         q["question"], args.max_iters, verbose=False)
                rec["qid"] = q["id"]
                rec["difficulty"] = q["difficulty"]
                rec["grade"] = grade(rec, golds[q["id"]])
                recs.append(rec)
                with out.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(rec, default=str) + "\n")
                g = rec["grade"]
                print(f"    -> {'CORRECT' if g['result_match'] else 'wrong'} | "
                      f"{rec['latency_s']:.1f}s | tools={len(rec['tool_calls'])} "
                      f"invalid={g['invalid_queries']} llm_err={g['llm_errors']}")
                time.sleep(args.pause)
    return recs


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--configs", default=",".join(DEFAULT_CONFIGS))
    ap.add_argument("--only", help="comma-separated question ids")
    ap.add_argument("--max-iters", type=int, default=6)
    ap.add_argument("--pause", type=float, default=3.0, help="seconds between runs")
    ap.add_argument("--check-gold", action="store_true")
    ap.add_argument("--grade", help="re-grade an existing results JSONL (no LLM calls)")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    questions = load_questions(args.only)
    golds = {q["id"]: gold_rows(q["gold_cypher"]) for q in questions}
    if args.check_gold:
        for q in questions:
            g = sorted(golds[q["id"]], key=str)
            print(f"{q['id']} [{q['difficulty']}] {len(g)} rows: {g}")
        return 0

    RESULTS.mkdir(parents=True, exist_ok=True)
    if args.grade:
        src = Path(args.grade).resolve()
        recs = [json.loads(l) for l in src.open(encoding="utf-8") if l.strip()]
        recs = [r for r in recs if r["qid"] in golds]
        for r in recs:
            r["grade"] = grade(r, golds[r["qid"]])
    else:
        src = RESULTS / f"run_{datetime.now():%Y%m%d_%H%M%S}.jsonl"
        recs = asyncio.run(run_all(args, questions, golds, src))
    md = summarize(recs, questions, RESULTS / "summary.md", src)
    print("\n" + md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
