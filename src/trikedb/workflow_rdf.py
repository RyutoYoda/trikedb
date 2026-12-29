"""Portable PROV-O/P-Plan projection of one workflow run snapshot."""

from __future__ import annotations

import hashlib
from urllib.parse import quote


PROV = "http://www.w3.org/ns/prov#"
PPLAN = "http://purl.org/net/p-plan#"
DCTERMS = "http://purl.org/dc/terms/"
TRIKEDB = "https://trikedb.dev/ns#"


def workflow_run_to_rdflib(run: dict, base: str = "urn:trikedb:"):
    """Project a workflow run and its content-free action receipts to RDF.

    The caller identity is represented by a stable SHA-256 pseudonym. Tool
    arguments, user prompts, artifact contents, and evidence references are
    intentionally excluded from this export.
    """
    from rdflib import Graph, Literal, Namespace, RDF, URIRef, XSD

    prov = Namespace(PROV)
    pplan = Namespace(PPLAN)
    dcterms = Namespace(DCTERMS)
    trikedb = Namespace(TRIKEDB)
    graph = Graph(identifier=URIRef(base + "runtime"))
    graph.bind("prov", prov)
    graph.bind("pplan", pplan)
    graph.bind("dcterms", dcterms)
    graph.bind("trikedb", trikedb)

    run_id = quote(str(run["run_id"]), safe="")
    workflow_id = quote(str(run["workflow_id"]), safe="")
    run_ref = URIRef(f"{base}run/{run_id}")
    plan_ref = URIRef(f"{base}workflow/{workflow_id}")
    caller_digest = hashlib.sha256(str(run["owner"]).encode("utf-8")).hexdigest()
    caller_ref = URIRef(f"{base}agent/pseudonym/{caller_digest}")

    graph.add((run_ref, RDF.type, prov.Activity))
    graph.add((run_ref, RDF.type, pplan.Activity))
    graph.add((run_ref, pplan.correspondsToPlan, plan_ref))
    graph.add((plan_ref, RDF.type, prov.Plan))
    graph.add((plan_ref, RDF.type, pplan.Plan))
    graph.add((caller_ref, RDF.type, prov.Agent))
    graph.add((caller_ref, dcterms.description,
               Literal("Pseudonymous TrikeDB workflow caller")))
    graph.add((run_ref, prov.wasAssociatedWith, caller_ref))
    graph.add((run_ref, prov.startedAtTime,
               Literal(run["created_at"], datatype=XSD.dateTime)))

    steps = {str(item.get("id")): item for item in run.get("plan", {}).get("steps", [])
             if isinstance(item, dict) and item.get("id")}
    events = run.get("events", [])
    previous = None
    for event in events:
        if not isinstance(event, dict) or not event.get("sequence"):
            continue
        event_ref = URIRef(f"{base}run/{run_id}/event/{int(event['sequence'])}")
        graph.add((event_ref, RDF.type, prov.Activity))
        graph.add((event_ref, RDF.type, pplan.Activity))
        graph.add((event_ref, dcterms.type, Literal(str(event.get("action", "unknown")))))
        graph.add((event_ref, trikedb.status,
                   Literal(str(event.get("status", "unknown")))))
        if event.get("error_type"):
            graph.add((event_ref, trikedb.errorType,
                       Literal(str(event["error_type"]))))
        graph.add((event_ref, prov.wasAssociatedWith, caller_ref))
        graph.add((event_ref, dcterms.isPartOf, run_ref))
        if event.get("started_at"):
            graph.add((event_ref, prov.startedAtTime,
                       Literal(event["started_at"], datatype=XSD.dateTime)))
        if event.get("ended_at"):
            graph.add((event_ref, prov.endedAtTime,
                       Literal(event["ended_at"], datatype=XSD.dateTime)))
        step_id = event.get("step_id")
        if step_id and str(step_id) in steps:
            step_ref = URIRef(f"{base}workflow/{workflow_id}/step/{quote(str(step_id), safe='')}")
            graph.add((step_ref, RDF.type, pplan.Step))
            graph.add((event_ref, pplan.correspondsToStep, step_ref))
            graph.add((event_ref, prov.used, step_ref))
        server, tool = event.get("mcp_server"), event.get("mcp_tool")
        if server and tool:
            tool_ref = URIRef(
                f"{base}tool/{quote(str(server), safe='')}/{quote(str(tool), safe='')}"
            )
            graph.add((tool_ref, RDF.type, prov.Agent))
            graph.add((event_ref, prov.wasAssociatedWith, tool_ref))
        if previous is not None:
            graph.add((event_ref, prov.wasInformedBy, previous))
        previous = event_ref

    expected = {str(item.get("id")) for item in steps.values()}
    completed = run.get("completed", {})
    if expected and expected.issubset(set(completed)) and events:
        ended = next((event.get("ended_at") for event in reversed(events)
                      if event.get("ended_at")), None)
        if ended:
            graph.add((run_ref, prov.endedAtTime,
                       Literal(ended, datatype=XSD.dateTime)))
    return graph


def workflow_run_to_turtle(run: dict, base: str = "urn:trikedb:") -> str:
    """Serialize a workflow run projection as portable Turtle."""
    return workflow_run_to_rdflib(run, base).serialize(format="turtle")
