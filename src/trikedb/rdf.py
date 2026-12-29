"""The RDF face of the store: rdflib graphs, SPARQL reads and updates.

trikedb keeps its own list of triples and projects that list into RDF on
demand, rather than storing RDF and reading it back. Everything that
knows what an IRI is lives here, so the store itself never has to.

Reads go to Oxigraph when it is installed and fall back to rdflib when it
is not; updates always go through rdflib, which is the one that has them.
Free functions taking the store, with thin delegating methods on TrikeDB
for the three that are public: to_rdflib, sparql and update.
"""

from __future__ import annotations

import re
from datetime import date, datetime

from .model import OntologyError, Triple, _iri_node, _shorten


PPLAN = "http://purl.org/net/p-plan#"
PROV = "http://www.w3.org/ns/prov#"
TIME = "http://www.w3.org/2006/time#"
XSD = "http://www.w3.org/2001/XMLSchema#"

_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DATETIME = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?$"
)


def _time_instant(value, name: str, time_ns, xsd_ns):
    """Build an OWL-Time instant without inventing precision or a timezone."""
    from rdflib import BNode, Literal, RDF

    text = str(value)
    instant = BNode(name)
    if _DATE.fullmatch(text):
        try:
            date.fromisoformat(text)
        except ValueError:
            return None
        datatype = xsd_ns.date
        property_ = time_ns.inXSDDate
    elif _DATETIME.fullmatch(text):
        try:
            datetime.fromisoformat(text[:-1] + "+00:00" if text.endswith("Z") else text)
        except ValueError:
            return None
        if text.endswith("Z") or re.search(r"[+-]\d{2}:\d{2}$", text):
            datatype = xsd_ns.dateTimeStamp
            property_ = time_ns.inXSDDateTimeStamp
        else:
            # OWL-Time deprecates inXSDDateTime but retains it for timestamps
            # that do not carry a timezone. Do not silently assume UTC.
            datatype = xsd_ns.dateTime
            property_ = time_ns.inXSDDateTime
    else:
        return None
    return instant, [
        (instant, RDF.type, time_ns.Instant),
        (instant, property_, Literal(text, datatype=datatype)),
    ]


def _binding_value(db, term, base: str, typed: bool):
    """Keep RDF literal datatypes when returning a SELECT binding."""
    # rdflib terms are str subclasses; Oxigraph terms expose their lexical
    # value separately and stringify to N-Triples syntax.
    lexical = str(term) if isinstance(term, str) else getattr(term, "value", term)
    if not typed:
        return _internal_name(db, _shorten(lexical, base), predicates=False)
    datatype = getattr(term, "datatype", None)
    datatype = str(getattr(datatype, "value", datatype))
    if datatype == XSD + "boolean":
        if str(lexical).lower() in {"true", "1"}:
            return True
        if str(lexical).lower() in {"false", "0"}:
            return False
    elif datatype in {XSD + "integer", XSD + "long", XSD + "int",
                      XSD + "short", XSD + "byte", XSD + "nonNegativeInteger",
                      XSD + "positiveInteger", XSD + "nonPositiveInteger",
                      XSD + "negativeInteger", XSD + "unsignedLong",
                      XSD + "unsignedInt", XSD + "unsignedShort",
                      XSD + "unsignedByte"}:
        try:
            return int(lexical)
        except ValueError:
            pass
    elif datatype in {XSD + "decimal", XSD + "double", XSD + "float"}:
        try:
            return float(lexical)
        except ValueError:
            pass
    shortened = _shorten(lexical, base)
    return _internal_name(db, shortened)


def to_rdflib(db, base: str = "urn:trikedb:", node_props: bool = True,
              edge_attrs: bool = True):
    """Convert to an rdflib.Graph.

    Subjects and predicates become URIRefs under `base`. Objects become
    URIRefs too, unless they contain whitespace (e.g. change-event
    descriptions), in which case they become Literals. Node properties
    are included as literal-valued statements (so SPARQL can filter on
    them, e.g. `?x t:type "table"`) unless node_props=False. A string
    `type` also projects to rdf:type for standard RDFS and SHACL class targets.

    Edge attributes (note, prov, ...) are exported as standard RDF
    reification unless edge_attrs=False: each attributed triple gains a
    statement resource so the attributes are SPARQL-queryable::

        SELECT ?s ?o ?note WHERE {
          ?st rdf:subject ?s ; rdf:predicate t:AFFECTED_BY ;
              rdf:object ?o ; t:note ?note }
    """
    from rdflib import Graph, URIRef
    # Name the graph instead of letting rdflib mint a BNode identifier for
    # it. That BNode costs a uuid4 -- os.urandom -- on a value nothing ever
    # reads: it names the in-memory graph object and appears in no
    # serialization (nt, turtle, json-ld and xml are byte-identical either
    # way). Hosts that forbid randomness while a module is loading, such as
    # Cloudflare Workers snapshotting a Python Worker at deploy time, refuse
    # the call outright, so building a graph at import time fails there for
    # no reason at all.
    g = Graph(identifier=URIRef(base))
    g.bind("t", base)
    g.bind("pplan", PPLAN)
    g.bind("prov", PROV)
    g.bind("time", TIME)
    for triple in statements(db, base, node_props, edge_attrs):
        g.add(triple)
    return g


def statements(db, base: str, node_props: bool = True,
                edge_attrs: bool = True):
    """One typed RDF projection shared by every exporter and engine."""
    from rdflib import BNode, Literal, RDF, URIRef
    from rdflib.namespace import Namespace
    prov_ns = Namespace(PROV)
    time_ns = Namespace(TIME)
    xsd_ns = Namespace(XSD)
    # User blank nodes and synthetic statement nodes must not collide.
    used = {str(term) for t in db._triples for term in _triple_terms(db, t, base)
            if isinstance(term, BNode)}
    for i, t in enumerate(db._triples):
        s, p, o = _triple_terms(db, t, base)
        yield s, p, o
        if edge_attrs and t.attrs:
            name = f"trikedb-statement-{i}"
            while name in used:
                name += "-"
            used.add(name)
            st = BNode(name)
            yield st, RDF.type, RDF.Statement
            yield st, RDF.subject, s
            yield st, RDF.predicate, p
            yield st, RDF.object, o
            for key, value in t.attrs.items():
                yield st, URIRef(_iri_node(str(key), base)), Literal(value)
            # Keep the authored TrikeDB annotation above for backwards
            # compatibility, and add a standards-based temporal projection.
            # `at` means when this event happened; it is not a location.
            if "at" in t.attrs:
                instant_result = _time_instant(
                    t.attrs["at"], f"trikedb-event-time-{i}", time_ns, xsd_ns
                )
                if instant_result is not None:
                    instant, instant_statements = instant_result
                    yield st, RDF.type, prov_ns.InstantaneousEvent
                    yield st, time_ns.hasTime, instant
                    yield from instant_statements
                    text = str(t.attrs["at"])
                    if _DATETIME.fullmatch(text):
                        # PROV-O requires xsd:dateTime. An explicitly zoned
                        # value is also kept as the more precise OWL-Time form.
                        yield st, prov_ns.atTime, Literal(
                            text, datatype=xsd_ns.dateTime
                        )

            # valid_from / valid_to describe the period for which the
            # statement applies, distinct from `at` (when it was recorded).
            if "valid_from" in t.attrs or "valid_to" in t.attrs:
                interval = BNode(f"trikedb-valid-time-{i}")
                yield st, time_ns.hasTime, interval
                yield interval, RDF.type, time_ns.Interval
                for key, predicate in (("valid_from", time_ns.hasBeginning),
                                       ("valid_to", time_ns.hasEnd)):
                    if key not in t.attrs:
                        continue
                    instant_result = _time_instant(
                        t.attrs[key], f"trikedb-{key}-{i}", time_ns, xsd_ns
                    )
                    if instant_result is None:
                        continue
                    instant, instant_statements = instant_result
                    yield interval, predicate, instant
                    yield from instant_statements
    if node_props:
        for name, props in db.nodes_meta.items():
            for key, value in props.items():
                if key == "iri":
                    continue
                yield _node_ref(db, name, base), URIRef(_iri_node(str(key), base)), Literal(value)
                if key == "type" and isinstance(value, str) and value:
                    yield _node_ref(db, name, base), RDF.type, _node_ref(db, value, base)
    yield from _pplan_statements(db, base, node_props)


def _node_ref(db, name: str, base: str):
    from rdflib import URIRef
    iri = (db.nodes_meta.get(name) or {}).get("iri")
    iri = iri or db.predicate_iris.get(name)
    return URIRef(str(iri)) if iri else URIRef(_iri_node(name, base))


def _predicate_ref(db, name: str, base: str):
    from rdflib import URIRef
    return URIRef(db.predicate_iris.get(name, _iri_node(name, base)))


def _triple_terms(db, triple: Triple, base: str):
    """Project short authored IDs through canonical node/predicate IRIs."""
    from rdflib import BNode, Literal, URIRef
    result = []
    for key, text in zip(("s", "p", "o"), triple.spo()):
        spec = triple.rdf_terms.get(key)
        if spec:
            value = spec.get("value", text)
            if spec["kind"] == "literal":
                term = Literal(value, lang=spec.get("language"),
                               datatype=spec.get("datatype"), normalize=False)
            elif spec["kind"] == "bnode":
                term = BNode(value)
            else:
                term = URIRef(value if "value" in spec else _iri_node(text, base))
        elif key == "p":
            term = _predicate_ref(db, text, base)
        elif key == "o" and any(c.isspace() for c in text):
            term = Literal(text)
        else:
            term = _node_ref(db, text, base)
        result.append(term)
    return tuple(result)


def _internal_name(db, term: str, *, predicates: bool = False) -> str:
    predicate_map = {iri: name for name, iri in getattr(db, "predicate_iris", {}).items()}
    node_map = {str(props.get("iri")): name for name, props in db.nodes_meta.items()
                if isinstance(props, dict) and props.get("iri")}
    return (predicate_map if predicates else node_map).get(
        term, predicate_map.get(term, node_map.get(term, term)))


def _expand_authored_terms(db, query: str) -> str:
    """Let existing t:short-id SPARQL address explicit canonical IRIs."""
    aliases = {**{name: iri for name, iri in db.predicate_iris.items()},
               **{name: str(props["iri"]) for name, props in db.nodes_meta.items()
                  if isinstance(props, dict) and props.get("iri")}}
    if not aliases:
        return query
    pattern = re.compile(r"(?<![A-Za-z0-9_])t:([A-Za-z_][A-Za-z0-9_.-]*)")
    return pattern.sub(lambda match: f"<{aliases[match.group(1)]}>"
                       if match.group(1) in aliases else match.group(0), query)


def _pplan_statements(db, base: str, node_props: bool):
    """Expose the native workflow graph as P-Plan without duplicating YAML.

    P-Plan's membership and precedence properties point in the opposite
    direction to HAS_STEP and NEXT_STEP. Only declared workflow members are
    projected; an unrelated NEXT_STEP edge is not a process dependency.
    """
    from rdflib import RDF, URIRef

    workflow_ids = {name for name, meta in db.nodes_meta.items()
                    if meta.get("type") == "workflow"}
    step_ids = {name for name, meta in db.nodes_meta.items()
                if meta.get("type") == "process_step"}
    if not workflow_ids:
        return
    owners: dict[str, set[str]] = {}
    for triple in db._triples:
        if (triple.p != "HAS_STEP" or triple.s not in workflow_ids
                or triple.o not in step_ids):
            continue
        owners.setdefault(triple.o, set()).add(triple.s)
        yield (_node_ref(db, triple.o, base), URIRef(PPLAN + "isStepOfPlan"),
               _node_ref(db, triple.s, base))
    if node_props:
        for workflow in workflow_ids:
            yield _node_ref(db, workflow, base), RDF.type, URIRef(PPLAN + "Plan")
        for step in owners:
            yield _node_ref(db, step, base), RDF.type, URIRef(PPLAN + "Step")
    for triple in db._triples:
        if triple.p == "NEXT_STEP" and owners.get(triple.s, set()) & owners.get(triple.o, set()):
            yield (_node_ref(db, triple.o, base), URIRef(PPLAN + "isPrecededBy"),
                   _node_ref(db, triple.s, base))


def oxigraph_store(db, base: str):
    """Load the shared, typed RDF projection into Oxigraph."""
    from pyoxigraph import Store, RdfFormat
    store = Store()
    data = db.to_rdflib(base).serialize(format="nt")
    store.load(input=data, format=RdfFormat.N_TRIPLES)
    return store


def query_graph(db, base: str, engine: str = "rdflib"):
    """The built RDF graph for read queries, reused between them.

    Building it was two thirds of what a query cost — 769ms of 1200ms on
    50k triples — because every call started from scratch. Reads dominate
    in the shape that matters (a served graph answering agents), so the
    second query onward now pays only for the query itself.

    Any attempted mutation drops this; see ``_guard_writable``. Updates
    deliberately do not come here: ``update()`` needs a graph without node
    properties or reification so it can diff the result back, and it
    builds its own.
    """
    key = (base, engine)
    if db._rdf_cache is not None and db._rdf_cache[0] == key:
        return db._rdf_cache[1]
    graph = (oxigraph_store(db, base) if engine == "oxigraph"
             else db.to_rdflib(base))
    db._rdf_cache = (key, graph)
    return graph


def sparql(db, query: str, base: str = "urn:trikedb:", *, typed: bool = True):
    """Run real SPARQL 1.1 (via rdflib) against the graph — reads and writes.

    The prefix `t:` is bound to `base`, so predicates are written
    `t:PROVIDES`. SELECT returns a list of {var: value} dicts with URIs
    shortened back to plain names and XSD scalar literals returned as Python
    values. ``db.sparql_lexical()`` gives the legacy all-string SELECT result.
    ASK returns a bool. Update forms
    (INSERT DATA, DELETE WHERE, ...) mutate the store and return the
    change in triple count.

    >>> db.sparql("SELECT ?v ?t WHERE { ?v t:PROVIDES ?j . ?j t:INGESTS_TO ?t }")
    >>> db.sparql("INSERT DATA { t:figly t:PROVIDES t:figly-export-job }")
    """
    if not isinstance(query, str):
        raise TypeError("SPARQL query must be a string")
    # Parse only ambiguous forms. Common read queries keep their fast path.
    import re
    leading = re.sub(r"(?m)^\s*#[^\n]*(?:\n|$)", "", query).lstrip()
    word = re.match(r"[A-Za-z]+", leading)
    first = word.group().upper() if word else ""
    if first not in {"SELECT", "ASK", "CONSTRUCT", "DESCRIBE"}:
        from rdflib.plugins.sparql.parser import parseQuery, parseUpdate
        try:
            parseUpdate(query)
        except Exception:
            parseQuery(query)  # report the read parser's actual syntax error
        else:
            return db.update(query, base=base)

    query = _expand_authored_terms(db, query)
    prefixed = (
        f"PREFIX t: <{base}>\n"
        f"PREFIX pplan: <{PPLAN}>\n"
        f"PREFIX prov: <{PROV}>\n"
        f"PREFIX time: <{TIME}>\n"
        "PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>\n" + query
    )
    if db.sparql_engine == "oxigraph":
        rows = query_oxigraph(db, prefixed, base, typed=typed)
        if rows is not NotImplemented:
            return rows
        # a CONSTRUCT or DESCRIBE: rdflib owns those, unchanged

    result = query_graph(db, base).query(prefixed)
    if result.type == "ASK":
        return result.askAnswer
    if result.type in ("CONSTRUCT", "DESCRIBE"):
        # These answer with triples, not bindings, so `result.vars` is
        # None and the binding loop below raised TypeError on it. Give
        # them the same shape a triple has everywhere else in the API.
        return [{"s": _internal_name(db, _shorten(s, base)),
                 "p": _internal_name(db, _shorten(p, base), predicates=True),
                 "o": _internal_name(db, _shorten(o, base))}
                for s, p, o in result.graph]

    rows = []
    for binding in result:
        row = {}
        for var, value in zip(result.vars, binding):
            if value is not None:
                row[str(var)] = _binding_value(db, value, base, typed)
        rows.append(row)
    return rows


def query_oxigraph(db, prefixed: str, base: str, *, typed: bool = True):
    """Answer a SELECT or ASK through oxigraph, in the same shape.

    Returns ``NotImplemented`` for query forms this path does not cover
    (CONSTRUCT, DESCRIBE) so the caller can fall back rather than this
    having to parse the query to find out which form it is.
    """
    result = query_graph(db, base, "oxigraph").query(prefixed)
    if hasattr(result, "variables"):                   # SELECT
        pass
    elif hasattr(result, "__bool__") and not hasattr(result, "__iter__"):
        # ASK. pyoxigraph answers with QueryBoolean, not bool, so an
        # isinstance(result, bool) test silently missed every ASK and sent
        # it to rdflib — which also evicted the oxigraph store from the
        # one-entry graph cache, so the next read rebuilt it. An ASK cost
        # ~100ms instead of ~0.1ms and the engine reported for it was a
        # lie.
        return bool(result)
    else:                                              # CONSTRUCT/DESCRIBE
        return NotImplemented

    # oxigraph terms stringify to N-Triples (`<urn:trikedb:a>`), so the
    # raw value has to come off the term before _shorten sees it.
    names = [str(v)[1:] if str(v).startswith("?") else str(v)
             for v in result.variables]
    rows = []
    for solution in result:
        row = {}
        for name, value in zip(names, solution):
            if value is not None:
                row[name] = _binding_value(db, value, base, typed)
        rows.append(row)
    return rows


def update(db, query: str, base: str = "urn:trikedb:") -> int:
    """Apply a SPARQL 1.1 Update and sync the result back to the store.

    Attributes of surviving triples are preserved; triples inserted via
    SPARQL start with no attributes. The ontology (if any) is enforced
    on inserted predicates. Returns the net change in triple count.
    """
    db._guard_writable()
    from rdflib.plugins.sparql.parser import parseUpdate
    from rdflib.plugins.sparql.algebra import translateUpdate
    query = _expand_authored_terms(db, query)
    prefixed = (f"PREFIX t: <{base}>\n"
                f"PREFIX pplan: <{PPLAN}>\n"
                f"PREFIX prov: <{PROV}>\n"
                f"PREFIX time: <{TIME}>\n"
                "PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>\n" + query)
    parsed = translateUpdate(parseUpdate(prefixed))
    # This is a single default graph, not an RDF dataset. Reject dataset
    # operations explicitly instead of accepting and silently losing them.
    for operation in parsed.algebra:
        if operation.name not in {"InsertData", "DeleteData", "DeleteWhere", "Modify", "Clear", "Drop"}:
            raise ValueError("only default-graph INSERT/DELETE/CLEAR/DROP updates are supported")
        if operation.get("withClause") is not None and "withClause" in operation:
            raise ValueError("named graphs and WITH are not supported")
        if "using" in operation:
            raise ValueError("USING datasets are not supported")
        if operation.name in {"Clear", "Drop"} and operation.get("graphiri") != "DEFAULT":
            raise ValueError("only the DEFAULT graph can be cleared")
        for clause in (operation, operation.get("insert"), operation.get("delete")):
            if isinstance(clause, dict) and clause.get("quads") and "quads" in clause:
                raise ValueError("named graphs are not supported")
    g = db.to_rdflib(base)
    before_full = set(g)
    facts = {_triple_terms(db, t, base) for t in db._triples}
    g.update(parsed)
    after_full = set(g)
    # Synthetic metadata is readable in WHERE but not writable through RDF.
    if (before_full - after_full) - facts:
        raise ValueError("update deletes projected metadata; use set_node or edge attributes")
    wanted = (facts - (before_full - after_full)) | (after_full - before_full)
    kept = [t for t in db._triples if _triple_terms(db, t, base) in wanted]
    existing = {_triple_terms(db, t, base) for t in kept}
    for triple in sorted(wanted - existing, key=lambda row: tuple(t.n3() for t in row)):
        row = Triple.from_rdf(*triple, base=base)
        row.s = _internal_name(db, row.s)
        row.p = _internal_name(db, row.p, predicates=True)
        row.o = _internal_name(db, row.o)
        if db.ontology and row.p not in db.ontology and not row.p.startswith(("http://", "https://")):
            raise OntologyError(f"update inserts predicate {row.p!r} not in the ontology")
        db._check_link(row.s, row.p, row.o)
        kept.append(row)
    before = len(db._triples)
    if wanted != facts:
        db._triples = kept
        db._index = db._pidx = db._eidx = None
        db._autosave()
    return len(db._triples) - before
