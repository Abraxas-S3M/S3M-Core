from fixtures.medical.interactions.r2_knowledge_fixture import R2_KNOWLEDGE
from src.medical.precision.interaction_graph import screen

_KW = {"knowledge": R2_KNOWLEDGE, "source_id": "test_fixture", "source_version": "r2", "evidence_pointer": "fixture"}


def test_strong_inducer_on_sensitive_substrate_is_contraindicated():
    rep = screen(["st_johns_wort", "simvastatin"], **_KW)
    assert rep.max_severity == "contraindicated"


def test_statin_duplication_with_red_yeast_rice():
    rep = screen(["red_yeast_rice", "atorvastatin"], **_KW)
    assert any(f.mechanism == "duplication:statin" for f in rep.findings)
    assert rep.max_severity == "contraindicated"


def test_pgx_reduced_activation_clopidogrel():
    rep = screen(["clopidogrel"], phenotypes={"CYP2C19": "poor_metabolizer"}, **_KW)
    assert rep.max_severity == "major"


def test_slco1b1_affects_simvastatin_more_than_rosuvastatin():
    sim = screen(["simvastatin"], {"SLCO1B1": "decreased_function"}, **_KW).max_severity
    ros = screen(["rosuvastatin"], {"SLCO1B1": "decreased_function"}, **_KW).max_severity
    assert sim == "major" and ros == "caution"


def test_pd_bleeding_and_food_consistency():
    rep = screen(["warfarin", "ginkgo", "leafy_greens_high_vitamin_k"], **_KW)
    mechs = {f.mechanism for f in rep.findings}
    assert "pd:bleeding" in mechs and "food:vitamin_k" in mechs


def test_unknown_item_requires_manual_review():
    rep = screen(["mystery_polyherbal"], **_KW)
    assert rep.max_severity == "caution" and rep.findings[0].mechanism == "unknown_item"
