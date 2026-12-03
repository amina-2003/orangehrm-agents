from rag.chunking import split_markdown

DOC = """# Title

Intro paragraph.

## Add Employee

First Name and Last Name are required.

## Buttons

Cancel and Save.
"""


def test_split_by_headings():
    chunks = split_markdown(DOC, "doc.md")
    assert [c.heading for c in chunks] == ["Title", "Add Employee", "Buttons"]
    assert chunks[1].text.startswith("Add Employee\n")
    assert "required" in chunks[1].text


def test_ids_are_unique_and_traceable():
    chunks = split_markdown(DOC, "doc.md")
    assert len({c.id for c in chunks}) == len(chunks)
    assert all(c.source == "doc.md" and c.id.startswith("doc.md::") for c in chunks)


def test_long_section_is_split_under_limit():
    paragraphs = "\n\n".join(f"Paragraph number {i} " + "word " * 40 for i in range(20))
    chunks = split_markdown(f"## Long\n\n{paragraphs}", "long.md", max_chars=500)
    assert len(chunks) > 1
    assert all(len(c.text) <= 500 + len("Long\n") for c in chunks)


def test_very_long_paragraph_is_hard_split():
    chunks = split_markdown("## X\n\n" + "a" * 3000, "x.md", max_chars=1000, overlap=100)
    assert len(chunks) >= 3


def test_empty_document():
    assert split_markdown("", "empty.md") == []
    assert split_markdown("# Only a title", "t.md") == []


def test_real_corpus_is_chunked():
    import config

    files = sorted(config.RAG_DOCS_ORANGEHRM.glob("*.md"))
    assert files, "le corpus OrangeHRM est vide"
    for path in files:
        assert split_markdown(path.read_text(encoding="utf-8"), path.name), path.name
