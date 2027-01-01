# Reading the TrikeDB graph

The graph view is a visual rendering of the YAML graph. It does not add facts
or infer relationships.

## Nodes and relationships

- A node is an entity or resource declared in `ontology.nodes`.
- An arrow is a triple. It points from `s` (subject) to `o` (object); the text
  on the line is `p` (predicate).
- Node outline colors distinguish declared node types. The type and all node
  properties are available by selecting a node.
- Circle size reflects the number of relationships touching a node. A larger
  circle therefore marks a more connected node, not a higher confidence or
  importance. The default view uses circles and straight edges.
- The gear menu switches node shape, edge routing, language, and theme. Curved
  edges can make direction and labels easier to follow in dense graphs; straight
  edges make paths easier to compare.

## Dashed edges and events

- A dashed edge is either declared with `deprecated: true`, or is a dated event
  triple. The predicate and its attributes remain available in the node detail
  panel.
- A dated event is a triple with a time attribute such as `at`, `when`, or
  `date`. Its line is drawn in the event color and labeled with its date and
  resulting state when present.
- A red diamond marks event text that is not represented as a regular node.
  It is a visual cue for the event payload, not a missing entity. Selecting the
  event edge opens the related node and its event history.
- The action log at the bottom lists events in time order. The graph shows where
  each event is attached; the log makes their sequence easier to inspect.

For more detail, see the [HTML workbench reference](REFERENCE.md).
