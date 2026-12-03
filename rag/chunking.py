"""Découpage de documents Markdown en passages pour l'indexation.

Le découpage suit la structure du document (titres), puis les paragraphes, pour
que chaque passage reste cohérent et récupérable seul. Le titre de section est
conservé dans le texte du passage : il aide la recherche sémantique.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_HEADING = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")


@dataclass(frozen=True)
class Chunk:
    id: str
    text: str
    source: str
    heading: str


def _hard_split(text: str, max_chars: int, overlap: int) -> list[str]:
    """Coupe un texte trop long en fenêtres avec recouvrement."""
    step = max(1, max_chars - overlap)
    return [text[i : i + max_chars] for i in range(0, len(text), step)]


def _pack_paragraphs(body: str, max_chars: int, overlap: int) -> list[str]:
    """Regroupe les paragraphes d'une section en blocs de taille maximale."""
    parts: list[str] = []
    current = ""
    for paragraph in re.split(r"\n\s*\n", body):
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        if len(paragraph) > max_chars:
            if current:
                parts.append(current)
                current = ""
            parts.extend(_hard_split(paragraph, max_chars, overlap))
            continue
        candidate = f"{current}\n\n{paragraph}" if current else paragraph
        if len(candidate) <= max_chars:
            current = candidate
        else:
            parts.append(current)
            current = paragraph
    if current:
        parts.append(current)
    return parts


def split_markdown(
    text: str, source: str, *, max_chars: int = 1200, overlap: int = 150
) -> list[Chunk]:
    """Découpe un document Markdown en `Chunk`.

    Args:
        text: contenu du document.
        source: identifiant du document (nom de fichier), utilisé pour la traçabilité.
        max_chars: taille maximale d'un passage.
        overlap: recouvrement utilisé uniquement pour les paragraphes trop longs.
    """
    sections: list[tuple[str, list[str]]] = []  # (titre, lignes)
    title, lines = "", []
    for line in text.splitlines():
        match = _HEADING.match(line)
        if match:
            if "".join(lines).strip():
                sections.append((title, lines))
            title, lines = match.group(2), []
        else:
            lines.append(line)
    if "".join(lines).strip():
        sections.append((title, lines))

    chunks: list[Chunk] = []
    for heading, body_lines in sections:
        body = "\n".join(body_lines).strip()
        for part in _pack_paragraphs(body, max_chars, overlap):
            content = f"{heading}\n{part}" if heading else part
            chunks.append(
                Chunk(id=f"{source}::{len(chunks)}", text=content, source=source, heading=heading)
            )
    return chunks
