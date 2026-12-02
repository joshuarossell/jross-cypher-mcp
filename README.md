# jross-cypher-mcp

**Cypher-MCP**: a natural-language interface for attack-path analysis over a
*synthetic* Active Directory graph (BloodHound-style schema) in Neo4j, exposed
through an MCP server. LLM course final project.

```
CLI client ──► Groq LLM (OpenAI-compatible, tool calling)
     │                │ tool calls
     ▼                ▼
 MCP client ──stdio──► MCP server (server/cypher_server.py) ──READ tx──► Neo4j Desktop
```

All data is synthetic (`data/generate_graph.py`, seeded). The LLM can never write
to the graph: queries are statically validated (`server/validator.py`) **and**
executed inside a read-only transaction.

## Setup (Windows / PowerShell)

1. **Neo4j Desktop**: create a local DBMS (any 5.x or 2025+ version), set a password,
   and click *Start*. It listens on `bolt://localhost:7687`. Use a dedicated DBMS:
   the generator **wipes** the target database.
2. **Python 3.11+ venv**
   ```powershell
   py -3.12 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```
3. **Settings**: copy `.env.example` to `.env` and fill in values
   (`.env` is gitignored):
   ```powershell
   Copy-Item .env.example .env
   notepad .env
   ```
   `NEO4J_URI=bolt://localhost:7687`, `NEO4J_USER=neo4j`, `NEO4J_PASSWORD=...`,
   `NEO4J_DATABASE=neo4j`, `GROQ_API_KEY=...`
4. **Check connectivity**
   ```powershell
   python data\check_connection.py
   ```
5. **Load the synthetic graph** (shows current node count; refuses to wipe a
   non-empty DB without `synthetic=true` nodes unless `--force`)
   ```powershell
   python data\generate_graph.py --dry-run   # preview only
   python data\generate_graph.py --yes       # wipe + load + verify
   ```

## Run

```powershell
python -m pytest server -q                  # validator unit tests
python -m server.smoke_test                 # MCP server end-to-end over stdio
python -m client.chat                       # interactive chat (default: large model, curated mode)
python -m client.chat --model small --mode freeform -q "Which enabled users are kerberoastable?"
```

* `--model`: `large` (= `openai/gpt-oss-120b`), `small` (= `openai/gpt-oss-20b`),
  `qwen` (= `qwen/qwen3.8-27b`), or any Groq model id.
* `--mode freeform`: only `get_schema` + `run_cypher`. `--mode curated`: also
  `find_kerberoastable_users` and `shortest_path_to_domain_admins`.
* Every run is appended to `logs/runs.jsonl` (question, tool calls, queries, results,
  errors, latency, token usage).

### Local demo UI
```powershell
python -m web.app        # open http://127.0.0.1:8000  (Ctrl+C to stop)
```
Three tabs: **Ask** (same agent loop as the CLI, shows every MCP tool call and its
Cypher), **Direct run_cypher** (no LLM: shows the validator allowing and blocking
queries), and **Recorded runs** (replays logged CLI/UI/eval runs, works offline).
Binds to 127.0.0.1 only.

### Evaluation
```powershell
python -m eval.run_eval --check-gold     # print gold result sets (no LLM)
python -m eval.run_eval                  # 12 questions x 2 models x 2 modes (sequential, ~20-40 min on Groq free tier)
python -m eval.run_eval --grade eval\results\run_YYYYMMDD_HHMMSS.jsonl   # re-grade without LLM calls
```
Results: `eval\results\run_*.jsonl` (one record per run) and `eval\results\summary.md`.
Grading compares result sets (order-insensitive), never query strings.

### Claude Desktop
See `docs/claude_desktop_config.json`. Replace `C:\PATH\TO\jross-cypher-mcp` with
your project path and merge it into `%APPDATA%\Claude\claude_desktop_config.json`.

## Layout
```
server/  MCP server, validator (+ tests), smoke test
client/  CLI chat client (MCP client + Groq tool-calling loop)
data/    connectivity check, synthetic graph generator
eval/    questions, eval runner, results
docs/    architecture notes, demo script, Claude Desktop config
```
