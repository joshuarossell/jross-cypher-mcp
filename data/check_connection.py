"""Verify Neo4j connectivity and print server version. Never prints credentials."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from server.config import NEO4J_DATABASE, NEO4J_URI, get_driver  # noqa: E402


def main() -> int:
    try:
        with get_driver() as driver:
            driver.verify_connectivity()
            info = driver.get_server_info()
            rec, _, _ = driver.execute_query(
                "CALL dbms.components() YIELD name, versions, edition "
                "RETURN name, versions[0] AS version, edition",
                database_=NEO4J_DATABASE,
            )
            n, _, _ = driver.execute_query(
                "MATCH (n) RETURN count(n) AS c", database_=NEO4J_DATABASE
            )
    except Exception as e:  # noqa: BLE001
        print(f"FAILED to connect to {NEO4J_URI}: {type(e).__name__}: {e}")
        return 1
    print(f"Connected to {NEO4J_URI} (database '{NEO4J_DATABASE}')")
    print(f"Server agent: {info.agent}  protocol: {info.protocol_version}")
    for r in rec:
        print(f"Component: {r['name']} {r['version']} ({r['edition']})")
    print(f"Node count in '{NEO4J_DATABASE}': {n[0]['c']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
