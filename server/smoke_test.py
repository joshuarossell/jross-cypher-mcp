"""Smoke-test the MCP server over stdio (like a real client would).

    python -m server.smoke_test
"""
import asyncio
import json
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parent.parent


def text_of(res) -> dict:
    if getattr(res, "structured_content", None):
        sc = res.structured_content
        return sc.get("result", sc) if isinstance(sc, dict) else sc
    return json.loads(res.content[0].text)


def short(d, n=400):
    s = json.dumps(d, default=str)
    return s if len(s) <= n else s[:n] + " ..."


async def main():
    params = StdioServerParameters(command=sys.executable,
                                   args=["-m", "server.cypher_server"], cwd=str(ROOT))
    async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
        await s.initialize()
        tools = (await s.list_tools()).tools
        print("TOOLS:", [t.name for t in tools])

        sch = text_of(await s.call_tool("get_schema", {}))
        print("get_schema labels:", sch["labels"])
        print("get_schema rels:", sch["relationship_types"])

        cases = [
            ("count users", "MATCH (u:User) RETURN count(u) AS users"),
            ("write attempt", "MATCH (n) DETACH DELETE n"),
            ("CALL attempt", "CALL db.labels()"),
            ("syntax error", "MATCH (u:User RETURN u"),
            ("hallucinated label", "MATCH (a:Admin)-[:HasAccess]->(c) RETURN a"),
            ("row cap", "MATCH (a), (b) RETURN a.name, b.name"),
            ("keyword in string", "MATCH (n) WHERE n.description CONTAINS "
                                  "'DETACH DELETE' RETURN n.name AS name"),
        ]
        for label, q in cases:
            res = text_of(await s.call_tool("run_cypher", {"query": q}))
            res.pop("rows", None) if label == "row cap" else None
            print(f"\nrun_cypher [{label}]: {short(res)}")

        print("\nfind_kerberoastable_users:",
              short(text_of(await s.call_tool("find_kerberoastable_users", {})), 700))
        for src in ["bwilson", "CJONES@CORP.LOCAL", "svc_sql", "AANDERSON", "nobody"]:
            res = text_of(await s.call_tool("shortest_path_to_domain_admins",
                                            {"source_name": src}))
            print(f"\nshortest_path({src}):", res.get("steps") or short(res))

    # Layer 2: bypass the validator and push a write into the READ transaction directly
    sys.path.insert(0, str(ROOT))
    from server import cypher_server as cs
    try:
        cs._read("CREATE (x:Pwned {synthetic:true}) RETURN x")
        print("\nLAYER 2 FAILED: write succeeded inside read transaction!")
    except Exception as e:  # noqa: BLE001
        print("\nLayer 2 (execute_read) blocked direct write:", cs._classify_db_error(e))
    n = cs._read("MATCH (x:Pwned) RETURN count(x) AS c")[0][0]["c"]
    print("Pwned nodes in DB:", n)


if __name__ == "__main__":
    asyncio.run(main())
