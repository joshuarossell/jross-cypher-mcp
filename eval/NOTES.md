# Preliminary eval notes (run 2026-12-02, `results/run_20261202_111708.jsonl`)

12 questions × {gpt-oss-120b, gpt-oss-20b} × {freeform, curated} = 48 runs,
sequential on the Groq free tier. Numbers are in `results/summary.md`. This file is
the manual review of every failure. n = 12 per config: treat as preliminary.

## Headline

| config | last-call result-set | answer mentions all gold values |
|---|---|---|
| 120b curated | 10/12 | 12/12 |
| 120b freeform | 7/12 | 10/12 |
| 20b curated | 9/12 | 10/12 |
| 20b freeform | 8/12 | 9/12 |

True accuracy sits between the two columns (see grader caveats). Every config
gets all **easy** questions right except one grader false negative (q04). The
**hard** questions separate the configs. Curated tools help most on path questions
(q09: both curated ✓, both freeform ✗). The small model writes far more invalid
Cypher (54% of freeform calls vs 27% for 120b). Neither model used a label or
relationship type outside the schema (0% hallucination). Labels/rel types were
always grounded by `get_schema`.

## Failure taxonomy (manual review)

| run | what happened | category |
|---|---|---|
| q09 120b freeform, q09 20b freeform | Used **undirected** `shortestPath((a)-[*..10]-(b))` → bogus path CJONES → DOMAIN USERS ← ADMINISTRATOR → DA | semantic (edge direction) |
| q10 20b curated | 4 syntax errors (`nodes()` on a relationship list), hit 6-round cap, **empty answer** | syntax + iteration cap |
| q11 20b freeform | Called `CALL db.schema.visualization()`, then `get_schema`, then returned an **empty answer** | gave up |
| q11 20b curated | Query used `UNION` of overly broad rights; returned 11 users incl. LCHEN, FNGUYEN, GWARD… | semantic (over-broad) |
| q11 120b curated, q11 120b freeform | First query correct (5 users); later "refinements" broadened it, and the 120b-curated final answer listed dozens of users incl. KRBTGT/GUEST | over-querying |
| q12 120b freeform | Right rows early, then repeated `shortestPath` syntax errors, hit cap, **empty answer** | syntax + iteration cap |
| q12 20b freeform | 3× "expected Path but was List<Relationship>", no answer | syntax |
| q12 20b curated | Tried `CALL find_kerberoastable_users()` (confused tool with procedure), recovered, answer **correct** | grader false negative |
| q12 120b curated | Combined `find_kerberoastable_users` + DC list in its head; answer **correct** | grader false negative |
| q04 120b freeform | Query returned 3 users + TIER0 OPERATORS group; answer correctly filtered to users | grader false negative |
| q07 120b freeform, q05 20b freeform | Right rows, then a follow-up "explanation" query; answer correct | last-call rule false negative |

Recurring small-model habit: almost every 20b freeform run starts with
`CALL db.schema.visualization()`, which is blocked, and then recovers via `get_schema`.

## Grader caveats

- **Last-call rule (primary)**: credits a run only if the last data-returning tool
  result equals gold *and* the answer is non-empty. It is conservative: it misses
  correct answers whose last query was an "explanation" query or which were assembled
  from several tool results.
- **Any-call rule** (shown for reference) over-credited 3 runs. Those found the right
  rows, then answered wrongly (q11 120b curated) or not at all (q12 120b freeform,
  hit the iteration cap). This is why it is not primary.
- **Answer-mentions** checks that every gold value appears in the final text. It
  does not penalize extra names, so q11 120b curated passes it despite listing
  dozens of wrong users.
- For the full eval: add a precision check on answer text (extract names, compare
  sets) or an LLM-as-judge pass, and run ≥3 seeds per config.

## Client issue found (fixed after this run)

At the 6-round cap the client asked for a final answer with `tool_choice="none"`.
gpt-oss still emitted a tool call and Groq returned 400 `tool_use_failed`, so 3 runs
ended with empty answers. Fixed in `client/chat.py` (final round now omits tools and
explicitly asks for an answer). These results were produced **before** the fix.

## Gold queries least certain

1. **q11 (GPO control)**: most interpretation-dependent. Gold = users who, directly or
   via nested groups, have Owns/GenericAll/GenericWrite/WriteDacl on a GPO linked to
   an OU that contains a DC → EGARCIA + 4 Domain Admins members (via DOMAIN ADMINS
   owning the GPO). It *excludes* GPOs linked to the Domain object (DEFAULT DOMAIN
   POLICY also applies to DCs in real AD) and treats "write access" as those 4 edge
   types.
2. **q10 (non-DA users with a path to DA)**: "attack path" = any directed path ≤ 10
   hops over *all* edge types, including Contains/GPLink and AllowedToDelegate
   (SVC_WEB via constrained delegation to DC02 → admin session). Excludes JHALL as
   already a nested DA member. 8 users.
3. **q04 (direct members of DA)**: gold counts *users* only (3). A reader could include
   the TIER0 OPERATORS group (4 members).
4. **q08 (largest group)**: counts all member types; DOMAIN USERS = 93 either way, so
   low risk.
