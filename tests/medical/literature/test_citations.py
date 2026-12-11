from src.medical.literature.citations import citations_subset_valid, filter_sentences_by_citations


def test_citation_verifier_rejects_invented_pmid() -> None:
    allowed = {"PMID:30000001", "NCT:00001111"}
    invented = "Variant carriers face higher risk (PMID:99999999)."
    assert not citations_subset_valid(invented, allowed)
    filtered, refs = filter_sentences_by_citations(
        f"Valid sentence (PMID:30000001). {invented}",
        allowed,
    )
    assert "PMID:30000001" in filtered
    assert "99999999" not in filtered
    assert refs == ["PMID:30000001"]


def test_uncited_sentences_dropped() -> None:
    allowed = {"PMID:31000001"}
    filtered, refs = filter_sentences_by_citations(
        "General background without citation. Glycemic effect seen (PMID:31000001).",
        allowed,
    )
    assert "background" not in filtered.lower()
    assert refs == ["PMID:31000001"]
