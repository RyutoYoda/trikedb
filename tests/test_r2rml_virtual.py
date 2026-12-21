"""A W3C R2RML mapping over a DB-API connection, without graph storage."""

import sqlite3
import subprocess
import sys

import pytest
from rdflib import Graph, Literal, URIRef
import yaml

from trikedb import TrikeDB
from trikedb.r2rml import R2RMLVirtualGraph
from trikedb.r2rml_yaml import mapping_to_graph, mapping_to_turtle


MAPPING = """@prefix rr: <http://www.w3.org/ns/r2rml#> .
@prefix ex: <https://example.org/> .

<#Person> a rr:TriplesMap ;
  rr:logicalTable [ rr:tableName "people" ] ;
  rr:subjectMap [ rr:template "https://example.org/person/{id}" ; rr:class ex:Person ] ;
  rr:predicateObjectMap [ rr:predicate ex:name ; rr:objectMap [ rr:column "name" ] ] ;
  rr:predicateObjectMap [ rr:predicate ex:worksFor ; rr:objectMap [
    rr:parentTriplesMap <#Company> ;
    rr:joinCondition [ rr:child "company_id" ; rr:parent "id" ]
  ] ] .

<#Company> a rr:TriplesMap ;
  rr:logicalTable [ rr:tableName "companies" ] ;
  rr:subjectMap [ rr:template "https://example.org/company/{id}" ; rr:class ex:Company ] ;
  rr:predicateObjectMap [ rr:predicate ex:label ; rr:objectMap [ rr:column "name" ] ] .
"""

YAML_MAPPING = {
    "standard": "R2RML",
    "prefixes": {"ex": "https://example.org/"},
    "triples_maps": {
        "Person": {
            "logical_table": {"table_name": "people"},
            "subject_map": {"template": "https://example.org/person/{id}", "class": "ex:Person"},
            "predicate_object_maps": [
                {"predicate": "ex:name", "object_map": {"column": "name"}},
                {"predicate": "ex:worksFor", "object_map": {
                    "parent_triples_map": "Company",
                    "join_conditions": [{"child": "company_id", "parent": "id"}],
                }},
            ],
        },
        "Company": {
            "logical_table": {"table_name": "companies"},
            "subject_map": {"template": "https://example.org/company/{id}", "class": "ex:Company"},
            "predicate_object_maps": [
                {"predicate": "ex:label", "object_map": {"column": "name"}}
            ],
        },
    },
}


def _fixture(tmp_path):
    connection = sqlite3.connect(":memory:")
    connection.execute("CREATE TABLE people (id INTEGER PRIMARY KEY, name TEXT, company_id INTEGER)")
    connection.execute("CREATE TABLE companies (id INTEGER PRIMARY KEY, name TEXT)")
    connection.executemany("INSERT INTO people VALUES (?, ?, ?)",
                           [(1, "Ada", 10), (2, "Bo", None)])
    connection.execute("INSERT INTO companies VALUES (10, 'Example Co')")
    mapping = tmp_path / "mapping.ttl"
    mapping.write_text(MAPPING, encoding="utf-8")
    return connection, mapping


def test_r2rml_virtual_sparql_joins_live_rows_without_graph_copy(tmp_path):
    connection, mapping = _fixture(tmp_path)
    graph = R2RMLVirtualGraph(mapping, connection)
    result = list(graph.sparql("""PREFIX ex: <https://example.org/>
        SELECT ?person ?company WHERE {
          ?person ex:worksFor ?company .
          ?person ex:name "Ada" .
        }"""))
    assert result == [(URIRef("https://example.org/person/1"),
                       URIRef("https://example.org/company/10"))]
    connection.execute("UPDATE people SET name = 'Adele' WHERE id = 1")
    assert not list(graph.sparql('SELECT ?s WHERE { ?s <https://example.org/name> "Ada" }'))
    assert list(graph.sparql('SELECT ?s WHERE { ?s <https://example.org/name> "Adele" }'))


def test_same_mapping_exports_standard_rdf_for_neo4j(tmp_path):
    connection, mapping = _fixture(tmp_path)
    graph = R2RMLVirtualGraph(mapping, connection)
    rdf = graph.export_rdf("nt")
    assert '<https://example.org/person/1> <https://example.org/worksFor> <https://example.org/company/10> .' in rdf
    assert '<https://example.org/person/1> <https://example.org/name> "Ada" .' in rdf
    independent = Graph().parse(data=rdf, format="nt")
    assert (URIRef("https://example.org/person/1"),
            URIRef("https://example.org/worksFor"),
            URIRef("https://example.org/company/10")) in independent
    assert graph.graph.value(URIRef("https://example.org/person/1"),
                             URIRef("https://example.org/name")) == Literal("Ada")


def test_sql_query_mapping_reads_relational_source(tmp_path):
    connection, mapping = _fixture(tmp_path)
    mapping.write_text(MAPPING.replace('rr:tableName "people"',
                                      'rr:sqlQuery "SELECT * FROM people"'), encoding="utf-8")
    graph = R2RMLVirtualGraph(mapping, connection)
    assert '<https://example.org/person/1> <https://example.org/name> "Ada" .' in graph.export_rdf("nt")


def test_untyped_mapping_allows_metadata_and_uses_base_iri_concatenation(tmp_path):
    connection, mapping = _fixture(tmp_path)
    mapping.write_text("""@prefix rr: <http://www.w3.org/ns/r2rml#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix ex: <https://example.org/> .
<#People> rdfs:label "People mapping" ;
  rr:logicalTable [ rr:tableName "people" ] ;
  rr:subjectMap [ rr:column "name" ; rr:termType rr:IRI ] ;
  rr:predicateObjectMap [ rr:predicate ex:id ; rr:objectMap [ rr:column "id" ] ] .
""", encoding="utf-8")
    view = R2RMLVirtualGraph(mapping, connection, base_iri="https://example.org/base/")
    assert (URIRef("https://example.org/base/Ada"), URIRef("https://example.org/id"),
            Literal(1)) in view.graph
    connection.execute("INSERT INTO people VALUES (3, '../relative', NULL)")
    assert (URIRef("https://example.org/base/../relative"),
            URIRef("https://example.org/id"), Literal(3)) in view.graph


def test_yaml_mapping_compiles_to_standard_r2rml_and_queries_live_rows(tmp_path):
    connection, _ = _fixture(tmp_path)
    graph = R2RMLVirtualGraph(YAML_MAPPING, connection)
    rows = list(graph.sparql("""PREFIX ex: <https://example.org/>
        SELECT ?person ?company WHERE {
          ?person ex:worksFor ?company . ?person ex:name "Ada" .
        }"""))
    assert rows == [(URIRef("https://example.org/person/1"),
                     URIRef("https://example.org/company/10"))]
    standard = Graph().parse(data=mapping_to_turtle(YAML_MAPPING), format="turtle")
    assert any(str(obj).endswith("#TriplesMap") for _, _, obj in standard)
    assert len(mapping_to_graph(YAML_MAPPING)) > 0


def test_nested_mapping_coexists_with_workflow_and_round_trips(tmp_path):
    path = tmp_path / "ontology.yaml"
    document = {
        "ontology": {
            "predicates": {"MAPS_TO": {"description": "Maps a mapping to a virtual graph"}},
            "nodes": {
                "sales-map": {"type": "r2rml_mapping", "label": "Sales map"},
                "sales-graph": {"type": "virtual_graph", "label": "Sales graph"},
                "inspect-sales": {"type": "workflow", "label": "Inspect sales"},
                "inspect-sales-data": {"type": "process_step", "label": "Read product sales"},
            },
            "triples": [{"s": "sales-map", "p": "MAPS_TO", "o": "sales-graph"}],
            "workflows": {"inspect-sales": {"steps": [{"id": "inspect-sales-data", "next": "end"}]}},
            "mappings": {"sales-map": YAML_MAPPING},
        }
    }
    path.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
    db = TrikeDB(path)
    assert db.mapping("sales-map") == YAML_MAPPING
    assert db.triples(s="inspect-sales", p="HAS_STEP", o="inspect-sales-data")
    assert not list(db.sparql("""PREFIX t: <urn:trikedb:>
        SELECT ?value WHERE { <urn:trikedb:sales-map> t:mapping ?value }"""))
    db.save()
    reloaded = TrikeDB(path)
    assert reloaded.mapping("sales-map") == YAML_MAPPING
    assert reloaded.triples(s="inspect-sales", p="HAS_STEP", o="inspect-sales-data")


def test_mapping_must_match_a_r2rml_mapping_node(tmp_path):
    path = tmp_path / "bad-mapping.yaml"
    path.write_text(yaml.safe_dump({"ontology": {
        "nodes": {"sales-map": {"type": "virtual_graph"}},
        "mappings": {"sales-map": YAML_MAPPING},
    }}), encoding="utf-8")
    with pytest.raises(ValueError, match="type: r2rml_mapping"):
        TrikeDB(path)


def test_virtual_graph_uses_mapping_from_trikedb_yaml(tmp_path):
    connection, _ = _fixture(tmp_path)
    path = tmp_path / "graph.yaml"
    path.write_text(yaml.safe_dump({"ontology": {
        "nodes": {"sales-map": {"type": "r2rml_mapping"}},
        "mappings": {"sales-map": YAML_MAPPING},
    }}), encoding="utf-8")
    db = TrikeDB(path)
    graph = R2RMLVirtualGraph.from_trikedb(db, "sales-map", connection)
    assert list(graph.sparql('SELECT ?s WHERE { ?s <https://example.org/name> "Ada" }'))


def test_cli_exports_mapping_as_standard_turtle(tmp_path):
    path = tmp_path / "graph.yaml"
    path.write_text(yaml.safe_dump({"ontology": {
        "nodes": {"sales-map": {"type": "r2rml_mapping"}},
        "mappings": {"sales-map": YAML_MAPPING},
    }}), encoding="utf-8")
    output = tmp_path / "sales-map.ttl"
    result = subprocess.run(
        [sys.executable, "-m", "trikedb.cli", "r2rml-turtle", str(path),
         "sales-map", "-o", str(output)], capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
    assert any(str(obj).endswith("#TriplesMap")
               for _, _, obj in Graph().parse(output, format="turtle"))


def test_workspace_union_carries_mapping_definitions_without_flattening_them(tmp_path):
    source = tmp_path / "source.yaml"
    source.write_text(yaml.safe_dump({"ontology": {
        "nodes": {"sales-map": {"type": "r2rml_mapping"}},
        "mappings": {"sales-map": YAML_MAPPING},
    }}), encoding="utf-8")
    domain = tmp_path / "domain.yaml"
    domain.write_text(yaml.safe_dump({"ontology": {
        "predicates": {"MAPS_TO": {"description": "maps to a virtual graph"}},
        "nodes": {"sales-graph": {"type": "virtual_graph"}},
        "triples": [{"s": "sales-map", "p": "MAPS_TO", "o": "sales-graph"}],
    }}), encoding="utf-8")
    workspace = tmp_path / "workspace.yaml"
    workspace.write_text(yaml.safe_dump({"graphs": {
        "source": source.name,
        "domain": domain.name,
    }}), encoding="utf-8")
    db = TrikeDB(workspace)
    assert db.mapping("sales-map") == YAML_MAPPING
    assert any(t.s == "sales-map" and t.p == "MAPS_TO" for t in db.triples())


def test_null_join_and_iri_escape(tmp_path):
    connection, mapping = _fixture(tmp_path)
    connection.execute("INSERT INTO people VALUES (3, 'A / B', NULL)")
    graph = R2RMLVirtualGraph(mapping, connection)
    assert (URIRef("https://example.org/person/3"),
            URIRef("https://example.org/name"), Literal("A / B")) in graph.graph
    assert not list(graph.sparql("""SELECT ?company WHERE {
      <https://example.org/person/3> <https://example.org/worksFor> ?company
    }"""))


def test_rejects_unsafe_identifier_and_accepts_predicate_map(tmp_path):
    connection, mapping = _fixture(tmp_path)
    mapping.write_text(MAPPING.replace('rr:tableName "people"',
                                      'rr:tableName "people; DROP TABLE companies"'),
                       encoding="utf-8")
    with pytest.raises(ValueError, match="invalid SQL identifier"):
        R2RMLVirtualGraph(mapping, connection)
    assert connection.execute("SELECT COUNT(*) FROM companies").fetchone()[0] == 1

    mapping.write_text(MAPPING.replace('rr:predicate ex:name',
                                      'rr:predicateMap [ rr:constant ex:name ]'),
                       encoding="utf-8")
    graph = R2RMLVirtualGraph(mapping, connection)
    assert '<https://example.org/person/1> <https://example.org/name> "Ada" .' in graph.export_rdf("nt")


def test_query_pushes_bound_subject_into_sql(tmp_path):
    connection, mapping = _fixture(tmp_path)
    statements = []
    connection.set_trace_callback(statements.append)
    graph = R2RMLVirtualGraph(mapping, connection)
    statements.clear()
    list(graph.sparql("""SELECT ?name WHERE {
      <https://example.org/person/1> <https://example.org/name> ?name
    }"""))
    assert any('"id" = ' in sql for sql in statements)


def test_basic_graph_pattern_joins_and_literal_filter_run_in_one_sql_query(tmp_path):
    connection, mapping = _fixture(tmp_path)
    statements = []
    connection.set_trace_callback(statements.append)
    graph = R2RMLVirtualGraph(mapping, connection)
    statements.clear()

    rows = list(graph.sparql("""PREFIX ex: <https://example.org/>
        SELECT ?person ?company WHERE {
          ?person ex:worksFor ?company .
          ?person ex:name "Ada" .
        }"""))

    assert rows == [(URIRef("https://example.org/person/1"),
                     URIRef("https://example.org/company/10"))]
    selects = [sql for sql in statements if sql.lstrip().upper().startswith("SELECT")]
    assert len(selects) == 1
    assert 'JOIN "companies"' in selects[0]
    assert '"name" = ' in selects[0]


def test_complex_sparql_keeps_rdflib_semantics(tmp_path):
    connection, mapping = _fixture(tmp_path)
    graph = R2RMLVirtualGraph(mapping, connection)
    rows = list(graph.sparql("""PREFIX ex: <https://example.org/>
        SELECT ?person WHERE {
          ?person ex:name ?name .
          FILTER(?name = "Ada")
        }"""))
    assert rows == [(URIRef("https://example.org/person/1"),)]


def test_basic_graph_pattern_ask_matches_general_engine(tmp_path):
    connection, mapping = _fixture(tmp_path)
    graph = R2RMLVirtualGraph(mapping, connection)
    for name, expected in (("Ada", True), ("Nobody", False)):
        query = ("ASK WHERE { ?person <https://example.org/name> "
                 f'"{name}"' + " }")
        assert bool(graph.sparql(query)) is expected
        assert bool(graph.sparql(query)) == bool(graph.graph.query(query))


def test_pushdown_preserves_graph_join_when_one_subject_has_multiple_source_rows(tmp_path):
    connection = sqlite3.connect(":memory:")
    connection.execute("CREATE TABLE facts (id INTEGER, name TEXT, tag TEXT)")
    connection.executemany("INSERT INTO facts VALUES (?, ?, ?)",
                           [(1, "Ada", None), (1, None, "reviewed")])
    mapping = tmp_path / "facts.ttl"
    mapping.write_text("""@prefix rr: <http://www.w3.org/ns/r2rml#> .
      @prefix ex: <https://example.org/> .
      <#Facts> a rr:TriplesMap ;
        rr:logicalTable [ rr:tableName "facts" ] ;
        rr:subjectMap [ rr:template "https://example.org/person/{id}" ] ;
        rr:predicateObjectMap [ rr:predicate ex:name ; rr:objectMap [ rr:column "name" ] ] ;
        rr:predicateObjectMap [ rr:predicate ex:tag ; rr:objectMap [ rr:column "tag" ] ] .
    """)
    graph = R2RMLVirtualGraph(mapping, connection)
    query = """PREFIX ex: <https://example.org/>
      SELECT ?person WHERE { ?person ex:name "Ada" ; ex:tag "reviewed" }"""
    assert list(graph.sparql(query)) == list(graph.graph.query(query))
    assert list(graph.sparql(query)) == [(URIRef("https://example.org/person/1"),)]


def test_cross_map_subject_join_uses_general_sparql(tmp_path):
    connection = sqlite3.connect(":memory:")
    connection.execute("CREATE TABLE names (id INTEGER, name TEXT, tag TEXT)")
    connection.execute("CREATE TABLE tags (id INTEGER, tag TEXT)")
    connection.execute("INSERT INTO names VALUES (1, 'Ada', NULL)")
    connection.execute("INSERT INTO tags VALUES (1, 'reviewed')")
    mapping = tmp_path / "mapping.ttl"
    mapping.write_text("""@prefix rr: <http://www.w3.org/ns/r2rml#> .
      @prefix ex: <https://example.org/> .
      <#Names> a rr:TriplesMap ; rr:logicalTable [ rr:tableName "names" ] ;
        rr:subjectMap [ rr:template "https://example.org/person/{id}" ] ;
        rr:predicateObjectMap [ rr:predicate ex:name ; rr:objectMap [ rr:column "name" ] ] ;
        rr:predicateObjectMap [ rr:predicate ex:tag ; rr:objectMap [ rr:column "tag" ] ] .
      <#Tags> a rr:TriplesMap ; rr:logicalTable [ rr:tableName "tags" ] ;
        rr:subjectMap [ rr:template "https://example.org/person/{id}" ] ;
        rr:predicateObjectMap [ rr:predicate ex:tag ; rr:objectMap [ rr:column "tag" ] ] .
    """, encoding="utf-8")
    graph = R2RMLVirtualGraph(mapping, connection)
    query = """PREFIX ex: <https://example.org/>
      SELECT ?person WHERE { ?person ex:name "Ada" ; ex:tag "reviewed" }"""
    assert list(graph.sparql(query)) == list(graph.graph.query(query))
    assert list(graph.sparql(query)) == [(URIRef("https://example.org/person/1"),)]


def test_typed_literal_filter_does_not_use_lossy_sql_coercion(tmp_path):
    connection = sqlite3.connect(":memory:")
    connection.execute("CREATE TABLE facts (id INTEGER, value TEXT)")
    connection.execute("INSERT INTO facts VALUES (1, '01')")
    mapping = tmp_path / "mapping.ttl"
    mapping.write_text("""@prefix rr: <http://www.w3.org/ns/r2rml#> .
      @prefix ex: <https://example.org/> .
      <#Facts> a rr:TriplesMap ; rr:logicalTable [ rr:tableName "facts" ] ;
        rr:subjectMap [ rr:template "https://example.org/fact/{id}" ] ;
        rr:predicateObjectMap [ rr:predicate ex:value ; rr:objectMap [
          rr:column "value" ; rr:datatype <http://www.w3.org/2001/XMLSchema#integer>
        ] ] .
    """, encoding="utf-8")
    graph = R2RMLVirtualGraph(mapping, connection)
    query = """PREFIX ex: <https://example.org/>
      SELECT ?s WHERE { ?s ex:value "1"^^<http://www.w3.org/2001/XMLSchema#integer> }"""
    assert list(graph.sparql(query)) == list(graph.graph.query(query))
    assert list(graph.sparql(query)) == [(URIRef("https://example.org/fact/1"),)]


@pytest.mark.parametrize("dialect", ["snowflake", "bigquery", "databricks"])
def test_dbapi_dialects_emit_safe_selects_and_bind_values(tmp_path, dialect):
    base, mapping = _fixture(tmp_path)
    statements = []

    class Cursor:
        def __init__(self):
            self.inner = base.cursor()

        def execute(self, sql, params=()):
            statements.append((sql, params))
            self.inner.execute(sql.replace("%s", "?").replace("`", '"'), params)

        def fetchmany(self, size):
            return self.inner.fetchmany(size)

        def close(self):
            self.inner.close()

        @property
        def description(self):
            return self.inner.description

    class Connection:
        def cursor(self):
            return Cursor()

    graph = R2RMLVirtualGraph(mapping, Connection(), dialect=dialect)
    assert list(graph.sparql("""SELECT ?name WHERE {
      <https://example.org/person/1> <https://example.org/name> ?name
    }"""))
    assert all(sql.startswith("SELECT ") for sql, _ in statements)
    assert any(params == ("1",) for _, params in statements)
    assert any(("%s" if dialect == "snowflake" else "?") in sql
               for sql, _ in statements)
    quote = '"' if dialect == "snowflake" else '`'
    assert any(f'{quote}people{quote}' in sql and f'{quote}name{quote}' in sql
               for sql, _ in statements)


def test_bigquery_executes_unbound_queries_without_an_empty_parameter_tuple(tmp_path):
    base, mapping = _fixture(tmp_path)

    class Cursor:
        def __init__(self):
            self.inner = base.cursor()

        def execute(self, sql, params=None):
            if "?" not in sql and params is not None:
                raise TypeError("BigQuery DB-API expects omitted params for unbound SQL")
            self.inner.execute(sql.replace("`", '"'), params or ())

        def fetchmany(self, size):
            return self.inner.fetchmany(size)

        def close(self):
            self.inner.close()

        @property
        def description(self):
            return self.inner.description

    class Connection:
        def cursor(self):
            return Cursor()

    graph = R2RMLVirtualGraph(mapping, Connection(), dialect="bigquery")
    assert Graph().parse(data=graph.export_rdf("nt"), format="nt")


def test_legacy_sql_document_urls_are_rejected():
    from trikedb import TrikeDB
    from trikedb import storage

    for url in ("snowflake://db.schema.graphs/example", "bigquery://project.dataset.graphs/example"):
        with pytest.raises(ValueError, match="no backend handles"):
            TrikeDB(url)
        with pytest.raises(ValueError, match="no backend handles"):
            storage.read_text(url)
    with pytest.raises(ValueError, match="R2RMLVirtualGraph"):
        TrikeDB("graph.yaml", connection=object())
