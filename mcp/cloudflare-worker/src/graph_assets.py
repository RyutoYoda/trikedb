"""Materialize the Worker bundle's reviewed graph and playbook assets."""

from pathlib import Path, PurePosixPath


def materialize_graph(files: dict[str, str], graph_dir: Path | str) -> None:
    """Write embedded assets into Pyodide's in-memory filesystem safely."""
    root = Path(graph_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        relative = PurePosixPath(name)
        if (not name or relative.is_absolute() or ".." in relative.parts
                or "\\" in name or not isinstance(content, str)):
            raise ValueError(f"invalid graph asset path: {name!r}")
        target = (root / Path(*relative.parts)).resolve()
        try:
            target.relative_to(root)
        except ValueError as exc:
            raise ValueError(f"graph asset path escapes graph directory: {name!r}") from exc
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
