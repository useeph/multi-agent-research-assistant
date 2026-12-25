from research_assistant.citations import Source, SourceRegistry, finalize_report, format_reference


def _sources():
    return [
        Source("S1", "Alpha", "https://a.example/1"),
        Source("S2", "Beta", "corpus/notes.md"),
        Source("S3", "Gamma", "https://c.example/3"),
    ]


def test_renumbers_in_order_of_first_appearance():
    draft = "Gamma fact [S3]. Alpha fact [S1]. Gamma again [S3]."
    report, cited = finalize_report(draft, _sources())
    assert "Gamma fact [1]. Alpha fact [2]. Gamma again [1]." in report
    assert [s.id for s in cited] == ["S3", "S1"]
    assert "[1] [Gamma](https://c.example/3)" in report
    assert "[2] [Alpha](https://a.example/1)" in report
    assert "Beta" not in report  # uncited source is not listed


def test_multi_citation_and_unknown_ids_dropped():
    draft = "Both [S2, S1]. Fake [S9]. Mixed [S9, S1]."
    report, cited = finalize_report(draft, _sources())
    assert "Both [1][2]." in report
    assert "Fake." in report
    assert "Mixed [2]." in report
    assert "S9" not in report


def test_local_file_reference_format():
    assert format_reference(4, Source("S2", "Beta", "corpus/notes.md")) == \
        "[4] Beta (local file: `corpus/notes.md`)"


def test_model_written_references_section_is_replaced():
    draft = "Claim [S1].\n\n## References\n\n1. made up"
    report, _ = finalize_report(draft, _sources())
    assert "made up" not in report
    assert report.count("## References") == 1


def test_no_citations_no_references_section():
    report, cited = finalize_report("Nothing cited.", _sources())
    assert cited == [] and "References" not in report


def test_registry_dedupes_by_location():
    reg = SourceRegistry()
    a = reg.add("A", "https://x")
    b = reg.add("A again", "https://x")
    c = reg.add("", "https://y")
    assert a.id == b.id == "S1" and c.id == "S2" and c.title == "https://y"
    reg2 = SourceRegistry.from_dicts([s.to_dict() for s in reg.all()])
    assert reg2.get("S2").location == "https://y"
