"""Document input adapters for ontology generation."""

from __future__ import annotations

import io
from pathlib import Path


def read_generation_document(document: str | bytes | Path, filename: str | None = None) -> tuple[str, str]:
    """Return (source name, text) for text, DOCX, or XLSX input."""
    if isinstance(document, Path):
        filename = filename or document.name
        data = document.read_bytes()
    elif isinstance(document, bytes):
        if not filename:
            raise ValueError("filename is required when document is bytes")
        data = document
    elif isinstance(document, str):
        candidate = Path(document)
        try:
            is_path = "\n" not in document and candidate.is_file()
        except OSError:
            is_path = False
        if is_path:
            filename = filename or candidate.name
            data = candidate.read_bytes()
        else:
            return filename or "uploaded-document.txt", document
    else:
        raise TypeError("document must be text, bytes, or a pathlib.Path")

    name = Path(filename or "uploaded-document.txt").name
    suffix = Path(name).suffix.lower()
    if suffix in {".md", ".txt", ".csv"}:
        return name, data.decode("utf-8-sig")
    if suffix == ".docx":
        from .importers import docx_text
        return name, docx_text(data)
    if suffix == ".xlsx":
        try:
            import openpyxl
        except ImportError as exc:
            raise ImportError("XLSX generation needs openpyxl; install trikedb[generation]") from exc
        book = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        lines = []
        for sheet in book.worksheets:
            lines.append(f"# Sheet: {sheet.title}")
            lines.extend(" | ".join("" if value is None else str(value) for value in row)
                         for row in sheet.iter_rows(values_only=True))
        return name, "\n".join(lines)
    raise ValueError(f"unsupported document format {suffix!r}; use .md, .txt, .csv, .docx, or .xlsx")
