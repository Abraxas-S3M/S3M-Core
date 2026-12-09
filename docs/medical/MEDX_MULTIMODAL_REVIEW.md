# MEDX multimodal synthetic imaging review

SYNTHETIC workflow only — not for clinical use.

## Purpose

The multimodal review panel lets radiology workflow reviewers open **prior and current** local fixture studies, read the **exact cited report passage**, inspect **report amendments** when pixels are unchanged, and see **annotation version history** with the **evidence checkpoint** and **report revision** visible in the UI.

Imaging ML (MONAI) and external viewers (OHIF) remain **disabled** (`auto_execute: false`, `live_connection: false`).

## Local integration

| Layer | Location |
| --- | --- |
| Integration catalog (OHIF / MONAI staging) | `src/medical/integrations/catalog.py` |
| Viewer connector contract | `src/medical/imaging/connector.py` |
| Source-scoped identities | `src/medical/imaging/identity.py` |
| FHIR bindings (ImagingStudy, DiagnosticReport) | `src/medical/imaging/fhir_bindings.py` + `medx_imaging_fhir_binding` table |
| Evidence checkpoint / citations | `src/medical/imaging/evidence_citation.py` + `medx_imaging_evidence_checkpoint` |
| Local fixture media | `src/medical/imaging/fixtures/synthetic_studies/*.svg` |
| Scoped media retrieval | `src/medical/imaging/media.py` |
| Access / patient binding | `src/medical/imaging/access.py` |
| Demo seed (prior + current + wrong-patient test study) | `src/medical/imaging/seed.py` (called from `seed_demo_workflow`) |
| API | `/api/medx/workflow/demo/multimodal-review`, `/imaging/media/{instance_key}` |
| Browser UI | `/medx-demo/` → **Multimodal Review** tab |

### Demo case

- **Prior CT** (`ct-chest-prior-demo`) with labeled fixture slice and superseded annotation v1 → v2.
- **Current CT** (`ct-chest-current-demo`) stable nodule slice.
- **Index report** on `rec-imaging-ct-chest-demo` with evidence checkpoint on the RUL nodule phrase.
- **Material amendment** (via existing demo control) appends report revision v2 while study `version` stays `1`; UI shows interpretation-changed banner.
- **Clinical review pin** records report revision v1 + annotation v1 the clinician reviewed before correction.

## Approved future adapter interface

`ImagingViewerConnector.build_authorized_study_reference(...)` returns an `AuthorizedStudyReference` stub:

- Populated only after `verify_imaging_entity_access` passes (patient binding + source grant).
- `viewer_url` is `null` until operators admit OHIF in an isolated imaging lab.
- `authorization_token_stub` is opaque and non-actionable in Phase 2.

MONAI uses the same access gate but never enables inference from the review panel.

## Verification results

Automated coverage: `tests/medical/test_multimodal_review.py`

| Scenario | Expected |
| --- | --- |
| Wrong-patient study binding | `patient_binding_unverified` on access probe |
| Access revocation (`care-team-revoked-imaging`) | HTTP 403 on media fetch |
| Missing media instance | HTTP 404 + `reviewable_unavailable` JSON |
| Report amendment, unchanged imagery | `amendment_explanation` mentions unchanged imaging |
| Corrected annotation | Two annotation versions; review pin on v1 |
| Historical replay | Replay does not spawn duplicate report revisions |
| Browser / cited passage | Static shell includes multimodal tab; API cited passage matches `CITED_TEXT`; both fixture media URLs return 200 |

Run:

```bash
pytest tests/medical/test_multimodal_review.py -q
```

Serve demo:

```bash
uvicorn src.medical.workflow.demo_app:create_medx_demo_app --factory --reload
```

Open `/medx-demo/`, select **Multimodal Review**, use fixture actor `care-team-radiologist`.