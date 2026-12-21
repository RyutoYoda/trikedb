<b>English</b> · [English](ARCHITECTURE.md) · [日本語](ARCHITECTURE_jp.md) · [简体中文](ARCHITECTURE_zh.md)

# Architecture

One curated graph is one YAML or JSON document. Storage owns bytes and version tokens; the core owns facts and metadata; adapters expose Python, CLI, MCP and HTTP. A separate R2RML read path projects existing relational rows as virtual RDF without copying them into that document. This is a small embedded graph library, not a transactional RDF dataset server.

```mermaid
flowchart TB
    LA["<b>LAYER 1</b><br/>Interface — writing"]
    LG[" "]
    LB["<b>LAYER 2</b><br/>Core — exactly one"]
    LC["<b>LAYER 3</b><br/>Storage — pick exactly one"]
    LD["<b>LAYER 4</b><br/>Projection — never stored"]
    LE["<b>LAYER 1</b><br/>Interface — reading"]
    LA ~~~ LG ~~~ LB ~~~ LC ~~~ LD ~~~ LE

    WA("agent<br/>MCP")
    WC("app<br/>REST · Python")
    WI("bulk import<br/>CSV · Markdown · YAML<br/>Turtle · N-Triples · JSON-LD<br/>optional SHACL before save")
    WP("program<br/>SPARQL UPDATE")
    G{{"declaration & write guard<br/>vocabulary · domain → range · requires · by<br/>type changes re-check edges · batch settles atomically"}}
    C("<b>ONE document</b><br/>triples · nodes · predicate declarations · workflows · R2RML mappings")
    subgraph pick["a graph lives in ONE of these — never in two"]
        direction LR
        SF("file<br/>graph.yaml · graph.json")
        SO("object<br/>s3:// · gs:// · az://")
    end
    RT("existing SQL tables<br/>SQLite · Snowflake · BigQuery · Databricks")
    RM("R2RML mapping<br/>TrikeDB YAML or Turtle · read-only DB-API")
    RV("virtual RDF graph<br/>SPARQL · RDF export")
    PO("oxigraph<br/>SPARQL SELECT · ASK")
    PR("rdflib.Graph<br/>updates · owlrl · pyshacl<br/>Turtle · JSON-LD export")
    PN("networkx<br/>graph algorithms")
    PD("no engine at all<br/>the document inside the page")
    subgraph query["<b>query & retrieval</b> — derived, never stored"]
        direction TB
        QAPI["user API<br/>sparql · query/match · find · search"]
        QENG["internal engines<br/>Oxigraph: SPARQL SELECT / ASK<br/>rdflib: updates · CONSTRUCT · OWL / SHACL<br/>lazy embeddings: query-time · per-sentence cache"]
        QAPI --> QENG
    end
    RQ("agent MCP · CLI · REST · Python · HTML<br/>every reader of the graph itself")
    RG("program<br/>Python")

    WA --> G
    WC --> G
    WI --> G
    WP --> G
    G --> C
    C <--> SF
    C <--> SO
    SF ~~~ PO
    SF ~~~ PR
    SO ~~~ PN
    C -.-> PO
    C -.-> PR
    C -.-> PN
    C -.-> PD
    C -.-> QAPI
    C -.-> RM
    RT --> RM --> RV --> RG
    QENG --> RQ
    PO --> RQ
    PR --> RQ
    PN --> RG
    PD --> RQ

    style pick fill:none,stroke:#9aa4b3,stroke-width:1px,stroke-dasharray:4 6,color:#8d97a6
    style query fill:#f5f0ff,stroke:#8055e6,stroke-width:2px,color:#3a2568
    classDef lbl fill:none,stroke:none,color:#4b5563
    classDef iface fill:#eef1f6,stroke:#8d9aad,color:#1f2937,rx:10,ry:10
    classDef core fill:#fbf1d8,stroke:#b07d17,color:#5a4409,rx:10,ry:10
    classDef store fill:#e3f3f4,stroke:#2b8a9c,color:#0c454f,rx:10,ry:10
    classDef proj fill:#efe9fb,stroke:#8055e6,color:#3a2568,rx:10,ry:10
    class LA,LG,LB,LC,LD,LE lbl
    class WA,WC,WI,WP,RQ,RG iface
    class C,G core
    class SF,SO,RT store
    class PO,PR,PN,PD,QAPI,QENG,RM,RV proj
```

Read the diagram top to bottom: the core is one document, storage is one
chosen destination, and projections are derived views rather than additional
copies. Solid arrows move or persist the document; dotted arrows are built on
demand. The guard protects supported API writes; hand-edited files open for
repair by default, while `audit` and opt-in strict loading reject audit errors.

The R2RML path is independent of the document storage choice. The common YAML
authoring form lives under `ontology.mappings`, keyed by an `r2rml_mapping`
node ID; it is configuration, not an RDF node property or ordinary triple.
TrikeDB compiles it to standard R2RML RDF in memory, then reads source tables
through the caller's DB-API connection and exposes a virtual RDF graph through
Python. Turtle mappings remain supported. The first implementation pushes
simple bound terms into SQL; RDFLib evaluates SPARQL joins. It does not provide
a general SPARQL-to-SQL optimizer or expose virtual rows through the existing
MCP and HTML adapters. See [the mapping contract](VIRTUAL_GRAPH.md).

The native YAML workflow notation remains in the one stored document as
workflow declarations, triples, and node metadata. R2RML mapping definitions
can live in the same YAML document but are separate mapping configuration, not
part of the curated RDF projection. RDF files are interchange formats, not
another storage layer. Import with optional SHACL shapes stages the changes in
memory and saves only after validation succeeds.

## Agent workflow and shared Markdown policy

Workflow definitions and Markdown guidance remain reviewable source files.
`scope: global` playbooks are delivered before workflow selection; ordinary
workflow-linked playbooks are delivered after `start`. The workflow API gates
selection and start on a caller-scoped task context, and records content digests
rather than Markdown bodies in its run ledger. Delivery is auditable, but does
not prove that an agent read or obeyed the text.

```mermaid
flowchart LR
    Y["Graph YAML<br/>global playbook + workflow triples"]
    M["Local Markdown<br/>global and workflow playbooks"]
    B["Optional Worker bundle<br/>embedded graph + linked Markdown"]
    T["Runtime<br/>standard MCP or Cloudflare Worker"]
    P["prepare_task(query)<br/>deliver global Markdown"]
    A["Agent<br/>choose a workflow explicitly"]
    R["recommend / select / list<br/>same task_id"]
    S["start(workflow_id, task_id)<br/>validate candidate + definition"]
    L["Run ledger<br/>SQLite or optional Worker D1<br/>IDs, hashes, state — no prompt/body"]
    X["execute_step<br/>only with a trusted host executor"]
    Y --> T
    M --> T
    Y --> B --> T
    M --> B
    T --> P --> A --> R --> S --> L
    S --> X
    R -. "candidate selection" .-> A
```

The Worker bundles declared Markdown assets: global playbooks,
workflow-linked playbooks, and workflow-linked local skills. It uses D1 for
task contexts and run state. It does not fetch remote skills or execute
external MCP tools.
See the [Worker deployment guide](../mcp/cloudflare-worker/README.md).

## Data and projections

`Triple` stores `s`, `p`, `o`, edge attributes and optional `rdf_terms`. Existing documents retain the legacy mapping: names become IRIs under `urn:trikedb:` (http/https/urn stay absolute); whitespace-containing objects become literals. Explicit RDF terms preserve IRIs, blank nodes, literal datatypes and language tags. Use an explicit IRI object for entity names with spaces.

`_statements()` defines the RDF projection. rdflib and Oxigraph consume it; Turtle and JSON-LD serialize the same projection. Node properties become literals; a string `type` also becomes `rdf:type` for standard class targets. Edge attributes attach to generated blank-node statements. These synthetic triples are readable in UPDATE WHERE but cannot be deleted through SPARQL. NetworkX exposes a lexical property-graph projection from the document; it is not a lossless RDF dataset.

## Writes and failures

With a nonempty ontology, `add`, imports and SPARQL insertions check predicates. Absolute HTTP(S) predicates are an intentional exception for RDF/OWL vocabulary. Ordinary load keeps hand-edited files repairable; `audit()` reports undeclared predicates as errors, and `validate_on_load=True` rejects all audit errors at open/reload. This is separate from SHACL validation. `reload()` rebuilds ontology from the stored document.

Public Triple/property returns are detached snapshots. Mutate through APIs to invalidate query caches; direct changes to `nodes_meta`, `ontology` or internal fields are unsupported as cache-coherent writes. `batch()` rolls back in-memory triples, metadata and ontology if its body or final save fails, including nested batches. It is not a distributed transaction; explicit saves or external side effects inside it cannot be undone.

## Persistence and concurrency

Local saves compare a content hash under a stable per-file lock in the user's cache, then write and fsync a same-directory temporary file and replace the destination. Existing permissions and symlink targets are preserved; newly created files are private (0600). Failure before replacement preserves previous bytes. This coordinates TrikeDB processes using the same cache on one host; external programs that ignore the lock can still race. Directory-fsync power-loss durability is not claimed.

S3 uses conditional single PUT (ETag/If-Match or create-if-absent). The successful write returns **its own** committed token. Never read HEAD after saving to discover that token: another writer could already have committed. S3 multipart conditional writes are deliberately unsupported. Other fsspec backends have no compare-and-swap guarantee.

REST and MCP in one `serve` process share one TrikeDB and serialize operations under its reentrant lock. They check local content hashes and reload external edits before each request. MCP retries conditional conflicts by reloading and reapplying its mutation. Separate processes do not share memory. Python callers must serialize access themselves and reload after a conflict. Read-only flags guard public mutations, not arbitrary Python memory access.

## Modules and layering

`model` holds what a fact is. `rules`, `rdf` and `reasoning` say what a document means; `storage` and `persistence` move it; `audit` reads the finished thing and `merge` says what an incoming batch would do to it. `db` is the store those add up to — a facade whose methods delegate to those modules, which take the store as their first argument rather than importing it back. `html`, `importers`, `extract` and `embeddings` sit **above** the core, not inside it: a graph must not depend on the page that draws it, on the file formats it can be built from, on an extractor, or on an embedding model that may not be installed. `prompts` is at the bottom with `templates` — prompt text is data, so a change to extraction accuracy arrives as a diff somebody can read. `cli`, `mcp_server` and `serve` are entry points on top.

Imports run one way only, from a higher layer to a strictly lower one. An import inside a function is how an optional adapter stays optional, so it does not count as a dependency — `db.to_html()` imports `html` when called, and `db.extract()` imports `extract`. A regression test also parses `extract.py` and fails if it ever imports anything but the standard library and trikedb itself: declining to bundle a model provider is the feature, and a guarantee nothing checks is a guarantee until somebody adds an import. `tests/test_architecture.py` declares the layers and fails the build when the code stops matching them, including when a new module is added without being placed in one. The layering is a declaration that is enforced, which is the same argument the library makes about ontologies.

## Query execution and boundaries

Oxigraph normally answers SELECT and ASK. rdflib handles CONSTRUCT/DESCRIBE and fallback reads, SPARQL updates, OWL and SHACL. Pattern queries use the core's own matching code. Prefixes and comments are parsed when dispatching ambiguous SPARQL text.

`search()` is a semantic retrieval projection: it turns the current triples and
node properties into sentences, embeds only when a query asks for it, and keeps
vectors as a replaceable per-sentence cache outside the graph document.
`find()` composes that broad semantic recall with an exact structured filter;
neither changes the stored facts.

Updates support INSERT/DELETE and CLEAR/DROP DEFAULT on one default graph. Named-graph writes, WITH/USING datasets, LOAD, CREATE, COPY, MOVE and ADD are rejected before persistence. Deleting projected metadata is rejected; use property APIs instead. SPARQL response rows expose lexical strings, not a full typed SPARQL-results protocol. Use `to_rdflib()`/`to_jsonld()` for typed RDF export.

Query caches rebuild after API mutations. Semantic embeddings are cached per sentence and changed sentences are encoded as needed. Whole-document storage still rewrites the document on save. Historical timing charts describe their recorded versions and hardware; they are not a current performance guarantee.

## HTML and verification

The workbench is distributed as one HTML file. It loads vis-network and Oxigraph WASM from CDNs by default; `offline=True` embeds pinned JS/WASM assets and license notices for network-free `file://` use. Graph data is encoded as script-safe JSON and escaped according to DOM context. Internal numeric visualization IDs avoid special-name collisions; original names remain visible. Nonfinite numeric properties display as text.

`tests/test_review_regressions.py` covers audit failures and RDF/storage edge cases; `tests/browser_smoke.py` exercises a fresh browser against ordinary and hostile graph data. Release verification also tests packaged sdists and the declared dependency floor. Fake storage tests establish protocol behavior, not live cloud durability. See [the API reference](REFERENCE.md) and [benchmarks](../benchmarks/README.md) for contracts and measurement limits.

### What the write guard accepts and rejects

The guard is declaration-driven; it does not ask an LLM whether a fact sounds
reasonable. A declaration can be only a description (allowed vocabulary), or a
rule with `domain`, `range`, `requires` and `by` (enforced constraints). Both
facts and declarations live in the same document and diff.

```yaml
ontology:
  predicates:
    SHIPPED_FROM: {domain: order, range: warehouse}
    DELIVERED_TO:
      domain: order
      range: region
      requires: SHIPPED_FROM
      by: courier
  nodes: {}
  triples: []
```

```python
db.add("ORD-1", "SHIPPED_FROM", "WH-1")       # accepted if types fit
db.add("ORD-1", "DELIVERED_TO", "Tokyo",       # rejected: no `by`
       at="2026-09-14")
db.act("ORD-1", "DELIVERED_TO", "Tokyo",        # accepted after shipping
       by="Courier-7", at="2026-09-14")
db.add("ORD-1", "DELIVER_TO", "Tokyo")          # rejected: undeclared name
```

Unknown predicates are refused before they land. Known endpoint types make a
reversed or incompatible edge fail (`order -> warehouse` cannot become
`warehouse -> order`). `by` requires an actor and checks its known type;
`requires` requires a time and an earlier fact on either end, including exact
multi-step patterns such as `?order PLACED_BY ?s` joined to
`?order CONTAINS ?o`. Malformed requirements fail when declared, not later as
an impossible rule.

Imports use the same `add()` path. In a `batch()` or bulk import, a prerequisite
whose evidence may arrive later is held and checked again at batch exit; if it
still fails, the whole batch rolls back. `set_node()` rechecks existing edges
when a type is added later. Unknown types are not guessed invalid; `audit()`
reports the unresolved case.

The boundary is deliberate: API `add`, `act`, imports and supported SPARQL
insertions enforce applicable checks. Ordinary load checks shape and syntax
while allowing repair; audit reports undeclared predicates, and strict load
refuses audit errors.

### What the guard actually does in code

The critical path is ordinary Python code. Every supported API write enters
the checks in this order:

```python
self._check_predicate(p)          # is the relationship name declared?
self._check_link(s, p, o)         # do the endpoint types and direction fit?
self._check_action(triple)        # are time, prerequisites and actor valid?
```

The first check is a membership test. The second reads the declared
`domain`/`range` and the types attached to the two endpoints. The third checks
`by`, checks that `requires` has a time, then searches the existing graph for
the required earlier facts. A failed check raises `OntologyError`, before the
new fact is stored.

The search for a prerequisite is not an LLM call. TrikeDB keeps indexes by
predicate and by `(predicate, endpoint)`, compares timestamps, and joins
fixed-length `(subject, predicate, object)` patterns when a requirement has
multiple steps. During a batch, an answer that may change as later input
arrives is held and asked again at the end; an unresolved failure aborts the
batch and restores its previous state.

`rdflib` and `Oxigraph` are not secretly making this decision. They execute
RDF/SPARQL queries and related projections; `rules.py` is the write guard.
