# Predetermined Change Control Plan (PCCP) — MEDX AI (template)

> DRAFT — clinician review required. Engineering template for FDA PCCP alignment and EU AI Act change logging.

## 1. Description of modifications

Document each planned change class:

| Change class | Examples | Preconditions |
| --- | --- | --- |
| Model version | New manifest hash, weights SHA-256, cosign signature | Admission evidence + eval scorecard |
| Prompt template | New `configs/medical/prompt_templates/*` version | Hash recorded; eval on synthetic set |
| Monitoring threshold | `configs/medical/model_monitoring.yaml` metrics | Impact assessment + policy admin approval |

## 2. Modification protocol

1. Open a change request (`POST /api/medical/model_monitoring/change-requests`).
2. Run evaluation with the existing harness (`POST .../evaluate`) — external providers remain blocked for non-synthetic data.
3. Record human approval (`POST .../approve`) with approver identity and timestamp.
4. Apply to registry locks or template pins (`POST .../apply`) — prior lock versions are superseded, not edited in place.
5. Append hash-chained audit via `append_audit("ai_change_control", ...)`.

## 3. Impact assessment

For each change, capture:

- **Benefit:** intended clinical/engineering improvement (synthetic rehearsal scope).
- **Risk:** failure modes, subgroup impact, drift sensitivity.
- **Mitigations:** monitoring thresholds, auto-suspend, human re-enable requirement.
- **Rollback:** re-activate previous locked `version_id` via a new change record (never in-place edits).

## 4. Human oversight logging

Every AI-assisted output must remain retrievable with:

- Model version ID and manifest hash
- Prompt-template content hash
- Inputs reference
- Citations
- Clinician accept/edit/reject action

See `medx_ai_oversight_log` and `/api/medical/model_monitoring/oversight/*`.