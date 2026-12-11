"""Illustrative interaction knowledge for R2 tests only — not a clinical knowledge base."""

from __future__ import annotations

from typing import Dict

R2_KNOWLEDGE: Dict[str, Dict] = {
    "simvastatin": {
        "kind": "drug",
        "substrate": {"CYP3A4": "sensitive", "SLCO1B1": "sensitive"},
        "classes": {"statin"},
    },
    "atorvastatin": {
        "kind": "drug",
        "substrate": {"CYP3A4": "moderate"},
        "classes": {"statin"},
    },
    "rosuvastatin": {
        "kind": "drug",
        "substrate": {"SLCO1B1": "moderate"},
        "classes": {"statin"},
    },
    "clarithromycin": {
        "kind": "drug",
        "inhibits": {"CYP3A4": "strong"},
    },
    "warfarin": {
        "kind": "drug",
        "substrate": {"CYP2C9": "sensitive"},
        "pd": {"bleeding"},
        "food_sensitive": {"vitamin_k"},
    },
    "clopidogrel": {
        "kind": "drug",
        "prodrug_activated_by": {"CYP2C19"},
        "pd": {"bleeding"},
    },
    "metformin": {"kind": "drug", "pd": {"hypoglycaemia_low"}},
    "st_johns_wort": {
        "kind": "botanical",
        "induces": {"CYP3A4": "strong"},
        "pd": {"serotonergic"},
    },
    "ginkgo": {"kind": "botanical", "pd": {"bleeding"}},
    "berberine": {
        "kind": "nutraceutical",
        "inhibits": {"CYP3A4": "moderate", "CYP2D6": "moderate"},
        "pd": {"hypoglycaemia_low"},
    },
    "red_yeast_rice": {
        "kind": "nutraceutical",
        "classes": {"statin"},
        "substrate": {"CYP3A4": "moderate"},
    },
    "grapefruit": {"kind": "food", "inhibits": {"CYP3A4": "moderate"}},
    "leafy_greens_high_vitamin_k": {"kind": "food", "provides": {"vitamin_k"}},
    "sertraline": {"kind": "drug", "pd": {"serotonergic"}},
}
