"""Compile the common TrikeDB YAML mapping form into standard R2RML RDF."""

from __future__ import annotations

import re
from urllib.parse import quote

from rdflib import BNode, Graph, Literal, Namespace, RDF, URIRef


RR = Namespace("http://www.w3.org/ns/r2rml#")
_PREFIX = re.compile(r"^[A-Za-z][A-Za-z0-9_-]*$")
_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z_0-9]*$")


def _mapping(value, context):
    if not isinstance(value, dict):
        raise ValueError(f"{context} must be a mapping")
    return value


def _iri(value, prefixes, context):
    if not isinstance(value, str) or not value:
        raise ValueError(f"{context} must be a non-empty IRI or prefixed name")
    if value.startswith(("http://", "https://", "urn:")):
        return URIRef(value)
    prefix, separator, local = value.partition(":")
    if separator and prefix in prefixes and local:
        return URIRef(prefixes[prefix] + local)
    raise ValueError(f"{context} {value!r} must be absolute or use a declared prefix")


def _term_map(graph, node, spec, prefixes, context, *, subject=False):
    spec = _mapping(spec, context)
    allowed = {"template", "column", "constant", "term_type", "datatype", "language"}
    unknown = set(spec) - allowed
    if unknown:
        raise ValueError(f"{context} has unsupported keys: {sorted(unknown)}")
    choices = [key for key in ("template", "column", "constant") if key in spec]
    if len(choices) != 1:
        raise ValueError(f"{context} requires exactly one of template, column, or constant")
    source = choices[0]
    value = spec[source]
    if not isinstance(value, str) or not value:
        raise ValueError(f"{context}.{source} must be a non-empty string")
    if source == "column" and not _IDENTIFIER.fullmatch(value):
        raise ValueError(f"{context}.column must be a simple SQL identifier")
    if source == "template" and not value.startswith(("http://", "https://", "urn:")):
        raise ValueError(f"{context}.template must start with an absolute IRI")
    if "term_type" in spec and spec["term_type"] not in {"IRI", "Literal", "BlankNode"}:
        raise ValueError(f"{context}.term_type must be IRI, Literal, or BlankNode")
    if subject and spec.get("term_type", "IRI") != "IRI":
        raise ValueError(f"{context} subject terms must be IRIs")
    if subject and source == "column":
        raise ValueError(f"{context} subject columns are not supported; use an absolute IRI template")
    if "datatype" in spec and "language" in spec:
        raise ValueError(f"{context} cannot declare both datatype and language")
    if "language" in spec and spec.get("term_type", "Literal") != "Literal":
        raise ValueError(f"{context}.language requires term_type: Literal")

    predicate = {"template": RR.template, "column": RR.column, "constant": RR.constant}[source]
    if source == "constant":
        kind = spec.get("term_type", "IRI" if subject else "Literal")
        term = (_iri(value, prefixes, f"{context}.constant") if kind == "IRI" else
                BNode(value) if kind == "BlankNode" else Literal(value))
    else:
        term = Literal(value)
    graph.add((node, predicate, term))
    if "term_type" in spec:
        graph.add((node, RR.termType, RR[spec["term_type"]]))
    if "datatype" in spec:
        graph.add((node, RR.datatype, _iri(spec["datatype"], prefixes, f"{context}.datatype")))
    if "language" in spec:
        graph.add((node, RR.language, Literal(spec["language"])))


def mapping_to_graph(mapping: dict, *, base_iri="urn:trikedb:r2rml:") -> Graph:
    """Compile one validated YAML mapping into the standard R2RML RDF graph."""
    mapping = _mapping(mapping, "R2RML mapping")
    if mapping.get("standard") != "R2RML":
        raise ValueError("mapping.standard must be 'R2RML'")
    unknown = set(mapping) - {"standard", "prefixes", "triples_maps"}
    if unknown:
        raise ValueError(f"R2RML mapping has unsupported keys: {sorted(unknown)}")
    prefixes = mapping.get("prefixes", {})
    if not isinstance(prefixes, dict):
        raise ValueError("R2RML mapping prefixes must be a mapping")
    namespaces = {"rr": str(RR)}
    for prefix, namespace in prefixes.items():
        if not isinstance(prefix, str) or not _PREFIX.fullmatch(prefix) or prefix == "rr":
            raise ValueError(f"invalid or reserved R2RML mapping prefix: {prefix!r}")
        if not isinstance(namespace, str) or not namespace.startswith(("http://", "https://", "urn:")):
            raise ValueError(f"namespace for prefix {prefix!r} must be an absolute IRI")
        namespaces[prefix] = namespace
    maps = mapping.get("triples_maps")
    if not isinstance(maps, dict) or not maps:
        raise ValueError("R2RML mapping requires a non-empty triples_maps mapping")

    graph = Graph(identifier=URIRef(base_iri))
    for prefix, namespace in namespaces.items():
        graph.bind(prefix, Namespace(namespace))
    map_nodes = {name: URIRef(base_iri.rstrip("#") + "#" + quote(name, safe="-._~"))
                 for name in maps if isinstance(name, str) and name}
    if len(map_nodes) != len(maps):
        raise ValueError("R2RML triples map IDs must be non-empty strings")

    for name, raw_spec in maps.items():
        context = f"triples_maps.{name}"
        spec = _mapping(raw_spec, context)
        if set(spec) != {"logical_table", "subject_map", "predicate_object_maps"}:
            raise ValueError(f"{context} requires logical_table, subject_map, and predicate_object_maps")
        triples_map = map_nodes[name]
        graph.add((triples_map, RDF.type, RR.TriplesMap))

        logical = _mapping(spec["logical_table"], f"{context}.logical_table")
        if set(logical) not in ({"table_name"}, {"sql_query"},
                                {"table_name", "sql_version"}, {"sql_query", "sql_version"}):
            raise ValueError(f"{context}.logical_table requires table_name or sql_query, optionally sql_version")
        logical_node = BNode()
        graph.add((triples_map, RR.logicalTable, logical_node))
        if "table_name" in logical:
            table = logical["table_name"]
            if not isinstance(table, str) or not table:
                raise ValueError(f"{context}.logical_table.table_name must be non-empty")
            graph.add((logical_node, RR.tableName, Literal(table)))
        else:
            query = logical["sql_query"]
            if not isinstance(query, str) or not query.strip():
                raise ValueError(f"{context}.logical_table.sql_query must be non-empty")
            graph.add((logical_node, RR.sqlQuery, Literal(query)))
        if "sql_version" in logical:
            if logical["sql_version"] not in {"SQL2008", "rr:SQL2008"}:
                raise ValueError(f"{context}.logical_table.sql_version must be SQL2008")
            graph.add((logical_node, RR.sqlVersion, RR.SQL2008))

        subject_spec = _mapping(spec["subject_map"], f"{context}.subject_map")
        subject_node = BNode()
        graph.add((triples_map, RR.subjectMap, subject_node))
        classes = subject_spec.get("class", [])
        if isinstance(classes, str):
            classes = [classes]
        if not isinstance(classes, list):
            raise ValueError(f"{context}.subject_map.class must be a string or list")
        for class_iri in classes:
            graph.add((subject_node, RR["class"], _iri(class_iri, namespaces, context + ".subject_map.class")))
        _term_map(graph, subject_node, {key: value for key, value in subject_spec.items()
                                       if key != "class"}, namespaces,
                  f"{context}.subject_map", subject=True)

        poms = spec["predicate_object_maps"]
        if not isinstance(poms, list) or not poms:
            raise ValueError(f"{context}.predicate_object_maps must be a non-empty list")
        for index, raw_pom in enumerate(poms):
            pom_context = f"{context}.predicate_object_maps[{index}]"
            pom = _mapping(raw_pom, pom_context)
            if set(pom) != {"predicate", "object_map"}:
                raise ValueError(f"{pom_context} requires predicate and object_map")
            pom_node = BNode()
            graph.add((triples_map, RR.predicateObjectMap, pom_node))
            predicates = pom["predicate"] if isinstance(pom["predicate"], list) else [pom["predicate"]]
            if not predicates:
                raise ValueError(f"{pom_context}.predicate must not be empty")
            for predicate in predicates:
                graph.add((pom_node, RR.predicate, _iri(predicate, namespaces, pom_context + ".predicate")))
            obj_spec = _mapping(pom["object_map"], f"{pom_context}.object_map")
            parent = obj_spec.get("parent_triples_map")
            obj_node = BNode()
            graph.add((pom_node, RR.objectMap, obj_node))
            if parent is not None:
                if set(obj_spec) != {"parent_triples_map", "join_conditions"}:
                    raise ValueError(f"{pom_context}.object_map parent map requires only join_conditions")
                if parent not in map_nodes:
                    raise ValueError(f"{pom_context} references unknown triples map {parent!r}")
                graph.add((obj_node, RR.parentTriplesMap, map_nodes[parent]))
                joins = obj_spec["join_conditions"]
                if not isinstance(joins, list) or not joins:
                    raise ValueError(f"{pom_context}.object_map.join_conditions must be a non-empty list")
                for join in joins:
                    join = _mapping(join, f"{pom_context}.join_conditions")
                    if set(join) != {"child", "parent"}:
                        raise ValueError(f"{pom_context} join condition requires child and parent")
                    for key in ("child", "parent"):
                        if not isinstance(join[key], str) or not _IDENTIFIER.fullmatch(join[key]):
                            raise ValueError(f"{pom_context} join {key} must be a simple SQL identifier")
                    join_node = BNode()
                    graph.add((obj_node, RR.joinCondition, join_node))
                    graph.add((join_node, RR.child, Literal(join["child"])))
                    graph.add((join_node, RR.parent, Literal(join["parent"])))
            else:
                _term_map(graph, obj_node, obj_spec, namespaces, f"{pom_context}.object_map")
    return graph


def validate_mapping(mapping: dict) -> None:
    """Raise ValueError unless a mapping uses the supported YAML form."""
    mapping_to_graph(mapping)


def mapping_to_turtle(mapping: dict) -> str:
    """Explicitly serialize a YAML mapping as standard R2RML Turtle."""
    return mapping_to_graph(mapping).serialize(format="turtle")
