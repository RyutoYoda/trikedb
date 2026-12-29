"""trikedb — the single-file graph database.

A knowledge graph that lives in one YAML file, queried and
updated with default-graph SPARQL 1.1 operations. Built for LLM agents.
"""

from .db import OntologyError, Triple, TrikeDB
from .r2rml import R2RMLVirtualGraph
from .r2rml_yaml import mapping_to_turtle as r2rml_mapping_to_turtle

__version__ = "2.2.10"
__all__ = [
    "TrikeDB", "Triple", "OntologyError", "__version__", "R2RMLVirtualGraph",
    "r2rml_mapping_to_turtle",
    "OntologyDraft", "generate_ontology_yaml",
]


def __getattr__(name: str):
    """Load optional generation API only when a caller asks for it."""
    if name == "OntologyDraft":
        from .generation import OntologyDraft
        return OntologyDraft
    if name == "generate_ontology_yaml":
        from .generation_api import generate_ontology_yaml
        return generate_ontology_yaml
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
