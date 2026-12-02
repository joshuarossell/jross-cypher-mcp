import pytest

from server.validator import extract_labels_and_types, validate_cypher

ALLOWED = [
    "MATCH (n:User) RETURN n.name LIMIT 5",
    "match (n:user) return count(n)",
    "MATCH (u:User)\nWHERE u.hasspn = true\nRETURN u.name;",
    "OPTIONAL MATCH (n) RETURN n",
    "WITH 1 AS x RETURN x",
    "UNWIND [1,2] AS x RETURN x",
    # keywords inside string literals are fine
    "MATCH (n) WHERE n.description CONTAINS 'DETACH DELETE everything' RETURN n.name",
    'MATCH (n) WHERE n.description = "please CREATE a user; then SET x" RETURN n',
    "MATCH (n) WHERE n.name = 'it\\'s; DROP' RETURN n",
    # keyword-like property names / labels / map keys
    "MATCH (n) RETURN n.set, n.create, n.delete",
    "MATCH (n:Set) RETURN n",
    "MATCH (n) RETURN {set: 1, call: 2} AS m",
    "MATCH (n) WHERE n.offset > 0 RETURN n.reset_count",   # substrings of keywords
    "MATCH (n:User) WHERE n.name STARTS WITH 'CALLUM' RETURN n.createdAt",
    # comments containing keywords are stripped, real query is read-only
    "MATCH (n) // DELETE n\nRETURN n",
    "/* CREATE (x) */ MATCH (n) RETURN n",
    "MATCH p = shortestPath((a:User)-[*1..6]->(b:Group)) RETURN p",
    "EXPLAIN MATCH (n) RETURN n",
    # common variable names that are also admin keywords (regression: 'start')
    "MATCH (start:User), (stop:Group) WITH start, stop RETURN start.name, stop.name",
]

REJECTED = [
    ("CREATE (n:User {name:'x'})", "CREATE"),
    ("MATCH (n) DETACH DELETE n", "DETACH"),
    ("MATCH (n) delete n", "DELETE"),
    ("MATCH (n) SET n.enabled = false", "SET"),
    ("match (n)\nset\nn.x=1", "SET"),
    ("MATCH (n) REMOVE n.description", "REMOVE"),
    ("MERGE (n:User {name:'a'})", "MERGE"),
    ("DROP INDEX foo", "DROP"),
    ("MATCH (n) FOREACH (x IN [1] | SET n.a = x)", "FOREACH"),
    ("LOAD CSV FROM 'file:///x.csv' AS row RETURN row", "LOAD"),
    ("CALL db.labels()", "CALL"),
    ("MATCH (n) CALL { WITH n RETURN n } RETURN n", "CALL"),
    ("MATCH (n) CaLl db.labels() YIELD label RETURN label", "CALL"),
    # comment trickery: keyword after a comment on the same line / after block comment
    ("MATCH (n) /* harmless */ DELETE n", "DELETE"),
    ("MATCH (n) RETURN n // ok\nDETACH DELETE n", "DETACH"),
    # string trickery: closing quote then real keyword
    ("MATCH (n) WHERE n.name = 'x' DELETE n", "DELETE"),
    ("MATCH (n)\tSET\tn.x = 1", "SET"),
    ("PROFILE MATCH (n) RETURN n", "PROFILE"),
]


@pytest.mark.parametrize("q", ALLOWED)
def test_allowed(q):
    r = validate_cypher(q)
    assert r.ok, (q, r.error)


@pytest.mark.parametrize("q,kw", REJECTED)
def test_rejected(q, kw):
    r = validate_cypher(q)
    assert not r.ok
    assert kw in r.error


@pytest.mark.parametrize("q", [
    "MATCH (n) RETURN n; MATCH (m) RETURN m",
    "MATCH (n) RETURN n; DELETE n",
])
def test_multiple_statements(q):
    assert not validate_cypher(q).ok


@pytest.mark.parametrize("q", ["", "   ", "SHOW DATABASES", "START DATABASE neo4j",
                               "STOP DATABASE neo4j", "TERMINATE TRANSACTIONS 'x'", "RETURN apoc.version()",
                               "MATCH (n) RETURN apoc.cypher.runFirstColumn('x', {})"])
def test_misc_rejects(q):
    assert not validate_cypher(q).ok


def test_unterminated_comment_hides_nothing():
    # everything after /* is a comment -> query reduces to "MATCH (n)", allowed start,
    # but the hidden part can never execute because Neo4j sees the same comment.
    assert validate_cypher("MATCH (n) RETURN n /* DELETE n").ok


def test_extract_labels_and_types():
    labels, rels = extract_labels_and_types(
        "MATCH (u:User)-[:MemberOf|AdminTo*1..3]->(g:Group:HighValue), (c:Computer) "
        "WHERE u:Admin AND u.name = 'X:Foo' RETURN u")
    assert labels == {"User", "Group", "HighValue", "Computer", "Admin"}
    assert rels == {"MemberOf", "AdminTo"}
