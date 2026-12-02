# Architecture notes

```
user ─► client/chat.py ─► Groq (OpenAI-compatible chat completions, tool calling)
             │  ▲                    │ tool_calls
             ▼  │ tool results       ▼
        MCP ClientSession ──stdio──► server/cypher_server.py (MCPServer, ex-FastMCP)
                                       ├─ get_schema
                                       ├─ run_cypher ─► validator.py ─► READ transaction
                                       ├─ find_kerberoastable_users        (timeout, row cap)
                                       └─ shortest_path_to_domain_admins
                                                       │
                                                       ▼
                                            Neo4j Desktop (bolt://localhost:7687)
```

## Components

| Path | Role |
|---|---|
| `data/generate_graph.py` | Seeded synthetic AD graph: 153 nodes / 483 rels, 5 planted attack paths, 1 prompt-injection node. Refuses to wipe a non-synthetic DB. |
| `server/validator.py` | Static check: strips comments/strings, then rejects write and side-effect clauses, `CALL`, APOC, and multiple statements. Also extracts labels/rel types to flag hallucinated schema. |
| `server/cypher_server.py` | MCP server (stdio). All DB access goes through `execute_read` with a 10 s timeout and a 200-row cap. Errors are returned as structured `{ok:false, error_type, message, hint}` so the LLM can self-correct. |
| `client/chat.py` | Discovers tools via `list_tools()`, converts their JSON Schemas to OpenAI function specs, runs the tool loop (max 6 rounds), backs off on 429, condenses old tool results to fit Groq's 8k-TPM limit, and logs every run to JSONL. |
| `eval/run_eval.py` | 2 models × 2 modes × N questions, graded by comparing result sets with gold Cypher. |

**Modes.** `freeform` exposes only `get_schema` + `run_cypher` (the LLM writes all
Cypher). `curated` also exposes the two task-specific tools. Same server either way:
the client filters the discovered tool list.

**Models.** `openai/gpt-oss-120b` ("large") and `openai/gpt-oss-20b` ("small"): same
open-weight family, clear size gap. Groq no longer serves Llama 3.x 70B/8B chat
models. Both are reasoning models, so latency includes reasoning tokens. Don't compare
them with non-reasoning models without saying so.

## Read-only enforcement (defense in depth)

1. **Static validation** (`validator.py`): rejects CREATE, MERGE, DELETE, DETACH, SET,
   REMOVE, DROP, FOREACH, LOAD CSV, CALL, plus admin keywords, APOC and `;`.
   Comments and string literals are stripped first, so keywords inside strings or
   comments neither trigger false positives nor hide anything.
2. **READ transaction**: queries run via `session.execute_read` with
   `default_access_mode=READ`. Neo4j itself refuses writes. Verified in
   `server/smoke_test.py` by sending `CREATE` directly, bypassing the validator.
3. *(Optional, not yet implemented)* **Read-only database user**: the instance
   reports Neo4j **Enterprise**, which supports role-based access control. A
   dedicated user with only the built-in `reader` role would make writes impossible
   even if layers 1–2 had a bug:
   ```cypher
   // run once as admin, in the system database
   CREATE USER cypher_ro SET PASSWORD 'changeme' CHANGE NOT REQUIRED;
   GRANT ROLE reader TO cypher_ro;
   ```
   Then point a separate `NEO4J_RO_USER/NEO4J_RO_PASSWORD` in `.env` at the MCP
   server (the generator still needs the admin user).

Prompt injection: the system prompt and the `get_schema` descriptions mark node
properties as untrusted data. That is a soft control. The hard guarantee is that
even a fully compromised model can only issue reads.

## Direct API calls vs. MCP

**Direct API (function calling only).** The application defines tool JSON schemas
inside its own code, sends them with each chat-completions request, receives
`tool_calls`, executes them in-process (e.g. a Python function that calls Neo4j) and
returns results. Tool definitions, execution and the LLM provider are all coupled
inside one program. Reusing the tools from another app (Claude Desktop, an IDE agent)
means re-implementing the schemas and execution there.

**MCP.** The tools live in a separate server process that speaks a standard
protocol (JSON-RPC over stdio or HTTP). Any MCP client can connect, call
`tools/list` to *discover* the tools and their input schemas at runtime, and call
`tools/call` to execute them. The LLM provider still does function calling. Here,
`client/chat.py` translates the discovered MCP tool schemas into Groq/OpenAI
function specs. But the tool *definitions and execution* are decoupled from the
model and the app.

What MCP buys in this project:
- **Runtime discovery**: the client has no hard-coded tool schemas. Adding a tool
  to the server makes it available to every client on next start.
- **One server, many clients**: the same `server/cypher_server.py` is used by our
  Groq CLI, by Claude Desktop (`docs/claude_desktop_config.json`), and by the MCP
  Inspector.
- **Security boundary**: the database credentials and the read-only enforcement
  live in the server process. The LLM-facing client never holds a writable DB
  handle.

Costs: an extra process and protocol hop (small: tool latency is dominated by the
Neo4j query, about 0.1–0.6 s, versus 2–30 s of LLM time), plus schema-translation
glue between MCP and the provider's function-calling format.
