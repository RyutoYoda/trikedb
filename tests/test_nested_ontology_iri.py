from pathlib import Path

import pytest
from rdflib import RDF, URIRef

from trikedb import TrikeDB, persistence


SAMPLE = Path(__file__).parents[1] / "examples" / "trikedb_ontology_template.yaml"


def validate_nested(path):
    db = TrikeDB(path, autosave=False)
    persistence.validate_nested(db)
    return db


def test_validate_nested_cli_checks_the_authoring_contract():
    from trikedb.cli import main

    assert main(["validate-nested", str(SAMPLE)]) == 0


def test_comprehensive_nested_example_loads_and_projects_canonical_iris():
    db = validate_nested(SAMPLE)
    graph = db.to_rdflib()
    ingredient_lot = URIRef("https://data.example.invalid/ingredients/lots/LOT-2042")
    run = URIRef("https://data.example.invalid/runs/recipe-check-2042")
    prov_used = URIRef("http://www.w3.org/ns/prov#used")
    assert (ingredient_lot, RDF.type, URIRef("http://www.w3.org/ns/prov#Entity")) in graph
    assert (run, prov_used, ingredient_lot) in graph
    assert db.nodes_meta["ingredient-lot-2042"]["iri"] == str(ingredient_lot)
    assert db.predicate_iris["USED"] == str(prov_used)
    assert db._workflow_states["new-flavor-launch"]["membership"]


def test_nested_iri_and_workflow_references_round_trip(tmp_path):
    db = TrikeDB(SAMPLE, autosave=False)
    db.set_node("vanilla-comet-product", description="Updated product")
    output = tmp_path / "roundtrip.yaml"
    db.save(output)

    loaded = validate_nested(output)
    assert loaded.nodes_meta["ingredient-lot-2042"]["iri"] == (
        "https://data.example.invalid/ingredients/lots/LOT-2042")
    assert loaded.predicate_iris["USED"] == "http://www.w3.org/ns/prov#used"
    assert len(loaded.nodes_meta) == len(db.nodes_meta)
    assert len(list(loaded)) == len(list(db))
    assert loaded._workflow_states["new-flavor-launch"]["membership"] == (
        db._workflow_states["new-flavor-launch"]["membership"])


def test_sparql_iri_query_and_update_map_back_to_short_ids(tmp_path):
    db = TrikeDB(SAMPLE, autosave=False)
    rows = db.sparql("""
        SELECT ?input WHERE { t:recipe-check-run-2042 t:USED ?input }
    """)
    assert rows == [{"input": "ingredient-lot-2042"}]

    inserted = db.sparql("""
        INSERT DATA {
          <https://data.example.invalid/runs/recipe-check-2042>
          <http://www.w3.org/ns/prov#used>
          <https://data.example.invalid/events/recipe-approval-2042>
        }
    """)
    assert inserted == 1
    assert db.triples(s="recipe-check-run-2042", p="USED", o="recipe-approval-event-2042")


def test_oxigraph_and_shacl_see_the_same_canonical_iri_projection():
    db = TrikeDB(SAMPLE, autosave=False, sparql_engine="oxigraph")
    assert db.sparql("""
        ASK { t:recipe-check-run-2042 t:USED t:ingredient-lot-2042 }
    """)
    conforms, report = db.validate("""@prefix sh: <http://www.w3.org/ns/shacl#> .
      @prefix prov: <http://www.w3.org/ns/prov#> .
      [] a sh:NodeShape ;
        sh:targetNode <https://data.example.invalid/runs/recipe-check-2042> ;
        sh:property [ sh:path prov:used ; sh:minCount 1 ] .
    """)
    assert conforms, report


@pytest.mark.parametrize("engine", ["rdflib", "oxigraph"])
def test_sparql_engines_return_the_same_iri_backed_bindings(engine):
    db = TrikeDB(SAMPLE, autosave=False, sparql_engine=engine)
    assert db.sparql("""
        SELECT ?actor ?used WHERE {
          <https://data.example.invalid/runs/recipe-check-2042>
            <http://www.w3.org/ns/prov#wasAssociatedWith> ?actor ;
            <http://www.w3.org/ns/prov#used> ?used .
        }
    """) == [{"actor": "quality-reviewer", "used": "ingredient-lot-2042"}]
    # The standard RDF class IRI remains a full IRI in the binding; the
    # author's compact ID is used only for nodes declared with an `iri`.
    assert db.sparql("""
        SELECT ?class WHERE {
          <https://data.example.invalid/ingredients/lots/LOT-2042>
            a ?class
        }
    """) == [{"class": "http://www.w3.org/ns/prov#Entity"}]


def test_shacl_targets_standard_class_and_standard_predicate_iris():
    db = TrikeDB(SAMPLE, autosave=False)
    shapes = """@prefix sh: <http://www.w3.org/ns/shacl#> .
      @prefix prov: <http://www.w3.org/ns/prov#> .
      [] a sh:NodeShape ;
        sh:targetClass prov:Activity ;
        sh:property [ sh:path prov:used ; sh:minCount 1 ] .
    """
    conforms, report = db.validate(shapes)
    assert conforms, report

    missing_actor = """@prefix sh: <http://www.w3.org/ns/shacl#> .
      @prefix prov: <http://www.w3.org/ns/prov#> .
      [] a sh:NodeShape ;
        sh:targetNode <https://data.example.invalid/runs/recipe-check-2042> ;
        sh:property [ sh:path prov:wasAssociatedWith ; sh:minCount 2 ] .
    """
    conforms, report = db.validate(missing_actor)
    assert not conforms
    assert "MinCountConstraintComponent" in report


def test_owl_inference_keeps_short_ids_for_iri_backed_nodes():
    db = TrikeDB(SAMPLE, autosave=False)
    db.ontology["RELATED_TO"] = "related resource"
    db.predicate_iris["RELATED_TO"] = "https://data.example.invalid/relations/related-to"
    db.set_node("iri-a", type="resource", iri="https://data.example.invalid/resources/a")
    db.set_node("iri-b", type="resource", iri="https://data.example.invalid/resources/b")
    db.set_node("iri-c", type="resource", iri="https://data.example.invalid/resources/c")
    db.add("iri-a", "RELATED_TO", "iri-b")
    db.add("iri-b", "RELATED_TO", "iri-c")
    db.declare("RELATED_TO", "transitive")
    inferred = db.infer(apply=True)
    assert ("iri-a", "RELATED_TO", "iri-c") in inferred
    assert db.triples(s="iri-a", p="RELATED_TO", o="iri-c")


def test_strict_nested_load_requires_declared_triples(tmp_path):
    graph = tmp_path / "missing.yaml"
    graph.write_text("""ontology:
  predicates:
    USES: A relationship
  nodes:
    known: {type: service}
  triples:
    - {s: known, p: USES, o: missing}
""", encoding="utf-8")
    with pytest.raises(ValueError, match="not declared under ontology.nodes"):
        persistence.validate_nested(TrikeDB(graph, autosave=False))


def test_strict_nested_load_requires_declared_predicates_even_when_missing_section(tmp_path):
    graph = tmp_path / "missing-predicate.yaml"
    graph.write_text("""ontology:
  predicates: {}
  nodes:
    source: {type: service}
    target: {type: service}
  triples:
    - {s: source, p: CONNECTS_TO, o: target}
""", encoding="utf-8")
    with pytest.raises(ValueError, match="CONNECTS_TO.*not declared under ontology.predicates"):
        persistence.validate_nested(TrikeDB(graph, autosave=False))


def test_validate_nested_requires_agent_output_and_affected_nodes(tmp_path):
    graph = tmp_path / "missing-agent-refs.yaml"
    graph.write_text("""ontology:
  predicates: {}
  nodes:
    review:
      type: process_step
      agent:
        outputs: [review-result]
        affects:
          - {concept: report}
  triples: []
""", encoding="utf-8")
    with pytest.raises(ValueError, match="agent.outputs references undeclared node"):
        persistence.validate_nested(TrikeDB(graph, autosave=False))


@pytest.mark.parametrize("relative", [
    "advanced/agent_global_playbook.yaml",
    "advanced/agent_playbook.yaml",
    "advanced/agent_workflow.yaml",
    "advanced/agent_workflow_decision.yaml",
    "graphs/acme/acme_pipeline.yaml",
    "advanced/provenance_workflow.yaml",
    "review_app/demo.yaml",
])
def test_workflow_examples_use_explicit_nodes_and_load_strictly(relative):
    path = SAMPLE.parent / relative
    db = validate_nested(path)
    assert db._workflow_states


@pytest.mark.parametrize("relative", [
    "workspace_split/workspace.yaml",
    "graphs/freebase/freebase_workspace.yaml",
])
def test_multi_graph_workspaces_validate_after_member_union(relative):
    path = SAMPLE.parent / relative
    db = validate_nested(path)
    assert db.workspace
    assert len(db.nodes_meta) > 0


def test_all_standalone_graph_examples_pass_strict_nested_validation():
    examples = SAMPLE.parent
    cross_graph_members = set()
    for path in sorted(examples.rglob("*.yaml")):
        relative = path.relative_to(examples).as_posix()
        if relative == "review_app/compose.yaml" or relative in cross_graph_members:
            continue
        validate_nested(path)
