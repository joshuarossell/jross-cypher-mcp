# Mini eval results

Source: `eval/results/run_20261202_111708.jsonl`  
Generated: 2026-12-02T11:35:56  
Questions: 12 | runs: 48

Both models are reasoning models (gpt-oss); latency includes reasoning tokens and Groq free-tier 429 back-off waits (shown separately).

## Accuracy and error rates by configuration

| model | mode | result-set acc (last call) | easy acc | medium acc | hard acc | result-set acc (any call) | answer-mentions acc | empty answers | invalid-query rate | hallucinated label/rel rate | avg latency (s) | avg latency excl. 429 waits (s) | avg tool calls | LLM errors |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| openai/gpt-oss-120b | curated | 10/12 (83%) | 4/4 | 4/4 | 2/4 | 11/12 | 12/12 (100%) | 0 | 2/14 (14%) | 0/14 (0%) | 10.0 | 3.7 | 2.2 | 1 |
| openai/gpt-oss-120b | freeform | 7/12 (58%) | 3/4 | 3/4 | 1/4 | 10/12 | 10/12 (83%) | 1 | 6/22 (27%) | 0/22 (0%) | 11.2 | 5.3 | 2.8 | 1 |
| openai/gpt-oss-20b | curated | 9/12 (75%) | 4/4 | 4/4 | 1/4 | 9/12 | 10/12 (83%) | 1 | 7/17 (41%) | 0/17 (0%) | 30.2 | 2.8 | 2.5 | 1 |
| openai/gpt-oss-20b | freeform | 8/12 (67%) | 4/4 | 3/4 | 1/4 | 9/12 | 9/12 (75%) | 2 | 13/24 (54%) | 0/24 (0%) | 23.1 | 3.5 | 3.0 | 0 |

Invalid-query and hallucination rates are per `run_cypher` call (n/a in curated mode when no Cypher was written).

## Per-question result: ✓ = last-call result-set match; (✓) = matched only on an earlier call; ✗ = no match; +A = answer mentions all gold values

| id | difficulty | gpt-oss-120b curated | gpt-oss-120b freeform | gpt-oss-20b curated | gpt-oss-20b freeform |
|---|---|---|---|---|---|
| q01 | easy | ✓ +A | ✓ +A | ✓ +A | ✓ +A |
| q02 | easy | ✓ +A | ✓ +A | ✓ +A | ✓ +A |
| q03 | easy | ✓ +A | ✓ +A | ✓ +A | ✓ +A |
| q04 | easy | ✓ +A | ✗ +A | ✓ +A | ✓ +A |
| q05 | medium | ✓ +A | ✓ +A | ✓ +A | (✓) +A |
| q06 | medium | ✓ +A | ✓ +A | ✓ +A | ✓ +A |
| q07 | medium | ✓ +A | (✓) +A | ✓ +A | ✓ +A |
| q08 | medium | ✓ +A | ✓ +A | ✓ +A | ✓ +A |
| q09 | hard | ✓ +A | ✗ | ✓ | ✗ |
| q10 | hard | ✓ +A | ✓ +A | ✗ | ✓ +A |
| q11 | hard | (✓) +A | (✓) +A | ✗ +A | ✗ |
| q12 | hard | ✗ +A | (✓) | ✗ +A | ✗ |

## Questions

- **q01** (easy): How many user accounts are in the domain?
- **q02** (easy): Which computers are domain controllers?
- **q03** (easy): Which enabled user accounts are Kerberoastable?
- **q04** (easy): Which users are direct members of the Domain Admins group?
- **q05** (medium): Which users are members of Domain Admins, either directly or through nested groups?
- **q06** (medium): Which users have a session on the computer WS-FIN-07?
- **q07** (medium): Which computers can SVC_SQL administer, directly or through group membership?
- **q08** (medium): Which group has the most direct members, and how many members does it have?
- **q09** (hard): What is the shortest attack path from CJONES to the Domain Admins group? List the nodes in order.
- **q10** (hard): Which users that are not already members of Domain Admins (directly or through nested groups) have an attack path to the Domain Admins group?
- **q11** (hard): Which users, directly or through group membership, own or have write access to a GPO that is linked to the OU containing the domain controllers?
- **q12** (hard): Which Kerberoastable users have local admin rights on a domain controller, directly or through group membership?
