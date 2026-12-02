"""Local demo UI for Cypher-MCP. Same code path as the CLI (client.chat.run_question).

    python -m web.app            # then open http://127.0.0.1:8000

Binds to 127.0.0.1 only: not reachable from other machines on the network.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import sys
from pathlib import Path

import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse
from starlette.routing import Route

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from client.chat import (DEFAULT_LOG, MODEL_ALIASES, append_log,  # noqa: E402
                         discover_tools, make_llm, open_mcp, resolve_model,
                         run_question, tool_result_payload)

STATE: dict = {}
LOCK = asyncio.Lock()  # one question at a time: single MCP session + Groq rate limits
MAX_ROWS_TO_BROWSER = 50


def trim(rec: dict) -> dict:
    """Shrink tool results before sending to the browser."""
    rec = json.loads(json.dumps(rec, default=str))
    for tc in rec.get("tool_calls", []):
        res = tc.get("result") or {}
        if tc["name"] == "get_schema":
            tc["result"] = {"ok": res.get("ok"), "labels": res.get("labels"),
                            "relationship_types": res.get("relationship_types")}
        elif isinstance(res.get("rows"), list) and len(res["rows"]) > MAX_ROWS_TO_BROWSER:
            res["rows"] = res["rows"][:MAX_ROWS_TO_BROWSER]
            res["rows_trimmed_for_display"] = True
    return rec


@contextlib.asynccontextmanager
async def lifespan(app):
    async with open_mcp() as session:
        STATE["session"] = session
        STATE["tools"] = {m: await discover_tools(session, m) for m in ("freeform", "curated")}
        try:
            STATE["llm"] = make_llm()
        except SystemExit as e:  # no API key: UI still works for direct queries + replay
            STATE["llm"] = None
            STATE["llm_error"] = str(e)
        print("Cypher-MCP UI ready: http://127.0.0.1:8000", flush=True)
        yield


async def index(request: Request):
    return FileResponse(ROOT / "web" / "index.html")


async def info(request: Request):
    return JSONResponse({
        "models": {k: v for k, v in MODEL_ALIASES.items() if k in ("large", "small")},
        "tools": {m: [t["function"]["name"] for t in ts] for m, ts in STATE["tools"].items()},
        "llm_ready": STATE.get("llm") is not None,
        "llm_error": STATE.get("llm_error"),
    })


async def ask(request: Request):
    body = await request.json()
    q = (body.get("question") or "").strip()
    model = body.get("model", "large")
    mode = body.get("mode", "curated")
    if not q:
        return JSONResponse({"error": "empty question"}, status_code=400)
    if mode not in STATE["tools"]:
        return JSONResponse({"error": "bad mode"}, status_code=400)
    if STATE.get("llm") is None:
        return JSONResponse({"error": STATE.get("llm_error", "LLM unavailable")}, status_code=503)
    if LOCK.locked():
        return JSONResponse({"error": "busy: another question is running"}, status_code=429)
    async with LOCK:
        rec = await run_question(STATE["session"], STATE["llm"], STATE["tools"][mode],
                                 model, mode, q, verbose=False)
        rec["source"] = "web"
        append_log(rec, DEFAULT_LOG)
    return JSONResponse(trim(rec))


async def direct_cypher(request: Request):
    """Call the MCP run_cypher tool directly (no LLM): shows the validator + read-only tx."""
    body = await request.json()
    query = body.get("query") or ""
    async with LOCK:
        res = await STATE["session"].call_tool("run_cypher", {"query": query})
    payload = tool_result_payload(res)
    if isinstance(payload.get("rows"), list):
        payload["rows"] = payload["rows"][:MAX_ROWS_TO_BROWSER]
    return JSONResponse(payload)


async def recorded(request: Request):
    """Previously logged runs (offline fallback): CLI/web logs and eval results."""
    runs = []
    files = [DEFAULT_LOG, ROOT / "logs" / "demo_trials.jsonl",
             *sorted((ROOT / "eval" / "results").glob("run_*.jsonl"))]
    for f in files:
        if not f.exists():
            continue
        for line in f.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            r["_file"] = f.relative_to(ROOT).as_posix()
            runs.append(trim(r))
    runs.sort(key=lambda r: r.get("ts", ""), reverse=True)
    return JSONResponse(runs[:300])


app = Starlette(lifespan=lifespan, routes=[
    Route("/", index),
    Route("/api/info", info),
    Route("/api/ask", ask, methods=["POST"]),
    Route("/api/cypher", direct_cypher, methods=["POST"]),
    Route("/api/recorded", recorded),
])

if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    uvicorn.run(app, host="127.0.0.1", port=8000, log_level="warning")
