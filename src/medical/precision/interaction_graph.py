"""R2 — Unified drug / herb / supplement / food / gene interaction screen (reference).

Mechanism-based, so one engine covers every domain:
  * pharmacokinetic: CYP / transporter inducers and inhibitors acting on substrates
  * pharmacogenomic: patient phenotype modifies a substrate's exposure or activation
  * pharmacodynamic: additive effect classes (bleeding, hypoglycaemia, serotonergic,
    QT, hepatotoxicity, sedation)
  * therapeutic duplication: two products delivering the same active class
Production loads licensed, versioned interaction knowledge via ``interaction_sources``;
the algorithm stays the same.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from itertools import combinations
from typing import Dict, List, Mapping, Sequence

SEVERITY_ORDER = {"info": 0, "caution": 1, "major": 2, "contraindicated": 3}

# Phenotype effects: (gene, phenotype) -> effect on substrates/prodrugs of that gene.
PGX_EFFECTS = {
    ("SLCO1B1", "decreased_function"): "increased_exposure",
    ("SLCO1B1", "poor_function"): "increased_exposure",
    ("CYP2C19", "poor_metabolizer"): "reduced_activation",
    ("CYP2C19", "intermediate_metabolizer"): "reduced_activation",
    ("CYP2C9", "poor_metabolizer"): "increased_exposure",
}


@dataclass(frozen=True)
class Finding:
    severity: str
    mechanism: str
    items: tuple
    message: str
    source_id: str = ""
    source_version: str = ""
    evidence_pointer: str = ""

    def with_provenance(self, *, source_id: str, source_version: str, evidence_pointer: str) -> "Finding":
        return Finding(
            severity=self.severity,
            mechanism=self.mechanism,
            items=self.items,
            message=self.message,
            source_id=source_id,
            source_version=source_version,
            evidence_pointer=evidence_pointer,
        )


@dataclass
class InteractionReport:
    findings: List[Finding] = field(default_factory=list)

    @property
    def max_severity(self) -> str:
        if not self.findings:
            return "info"
        return max(self.findings, key=lambda f: SEVERITY_ORDER[f.severity]).severity

    def for_item(self, name: str) -> List[Finding]:
        return [f for f in self.findings if name in f.items]


def _pk_severity(perpetrator_strength: str, substrate_sensitivity: str) -> str:
    if perpetrator_strength == "strong" and substrate_sensitivity == "sensitive":
        return "contraindicated"
    if perpetrator_strength == "strong" or substrate_sensitivity == "sensitive":
        return "major"
    return "caution"


def screen(
    items: Sequence[str],
    phenotypes: Mapping[str, str] | None = None,
    knowledge: Mapping[str, Dict] | None = None,
    *,
    source_id: str = "",
    source_version: str = "",
    evidence_pointer: str = "",
) -> InteractionReport:
    """Screen item pairs and phenotypes; unknown items always yield manual-review findings."""
    phenotypes = phenotypes or {}
    kbase: Mapping[str, Dict] = knowledge if knowledge is not None else {}
    rep = InteractionReport()
    unknown = [i for i in items if i not in kbase]
    for u in unknown:
        rep.findings.append(
            Finding(
                "caution",
                "unknown_item",
                (u,),
                f"{u}: not in interaction knowledge base — manual review required",
                source_id=source_id or "interaction_engine",
                source_version=source_version or "0",
                evidence_pointer=evidence_pointer or "manual_review:unknown_item",
            )
        )
    known = [i for i in items if i in kbase]

    def _add(severity: str, mechanism: str, pair: tuple, message: str) -> None:
        rep.findings.append(
            Finding(
                severity,
                mechanism,
                pair,
                message,
                source_id=source_id or "interaction_engine",
                source_version=source_version or "0",
                evidence_pointer=evidence_pointer or f"mechanism:{mechanism}",
            )
        )

    for a, b in combinations(known, 2):
        ka, kb = kbase[a], kbase[b]
        for perp, sub, kp, ks in ((a, b, ka, kb), (b, a, kb, ka)):
            for verb, effect in (("inhibits", "raises"), ("induces", "lowers")):
                for enzyme, strength in kp.get(verb, {}).items():
                    sens = ks.get("substrate", {}).get(enzyme)
                    if sens:
                        _add(
                            _pk_severity(strength, sens),
                            f"pk:{verb}:{enzyme}",
                            (perp, sub),
                            f"{perp} {verb} {enzyme} and {effect} exposure to {sub}",
                        )
                    if verb == "inhibits" and enzyme in ks.get("prodrug_activated_by", set()):
                        _add(
                            "major",
                            f"pk:inhibits_activation:{enzyme}",
                            (perp, sub),
                            f"{perp} inhibits {enzyme}, reducing activation of {sub}",
                        )
        shared_pd = ka.get("pd", set()) & kb.get("pd", set())
        for pd in sorted(shared_pd):
            sev = "major" if pd in {"bleeding", "serotonergic"} else "caution"
            _add(sev, f"pd:{pd}", (a, b), f"{a} + {b}: additive {pd.replace('_', ' ')} risk")
        dup = ka.get("classes", set()) & kb.get("classes", set())
        for cls in sorted(dup):
            _add(
                "contraindicated",
                f"duplication:{cls}",
                (a, b),
                f"{a} + {b}: therapeutic duplication ({cls}) — do not combine",
            )
        for nutrient in ka.get("food_sensitive", set()) & kb.get("provides", set()):
            _add(
                "caution",
                f"food:{nutrient}",
                (a, b),
                f"{b} supplies {nutrient}; keep intake consistent with {a}",
            )
        for nutrient in kb.get("food_sensitive", set()) & ka.get("provides", set()):
            _add(
                "caution",
                f"food:{nutrient}",
                (b, a),
                f"{a} supplies {nutrient}; keep intake consistent with {b}",
            )

    for item in known:
        k = kbase[item]
        for (gene, pheno), effect in PGX_EFFECTS.items():
            if phenotypes.get(gene) != pheno:
                continue
            if effect == "increased_exposure" and k.get("substrate", {}).get(gene) == "sensitive":
                _add(
                    "major",
                    f"pgx:{gene}",
                    (item,),
                    f"{gene} {pheno}: increased {item} exposure — consider alternative or dose per CPIC",
                )
            elif effect == "increased_exposure" and k.get("substrate", {}).get(gene):
                _add(
                    "caution",
                    f"pgx:{gene}",
                    (item,),
                    f"{gene} {pheno}: modestly increased {item} exposure",
                )
            if effect == "reduced_activation" and gene in k.get("prodrug_activated_by", set()):
                _add(
                    "major",
                    f"pgx:{gene}",
                    (item,),
                    f"{gene} {pheno}: reduced activation of {item} — consider alternative per CPIC",
                )
    return rep
