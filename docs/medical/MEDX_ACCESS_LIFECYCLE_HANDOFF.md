# MEDX access lifecycle (synthetic)

Versioned grants unify clinician care, patient contribution, optional sharing, restricted genomic review, and research-purpose approvals. Authorization decisions are recorded at `MedxAccessLifecycleService.evaluate()` and reused for checkpoint replay, snapshot reuse, export release, worker resume, notifications, and aggregate views.

## Fixture site

- Policy: `configs/medical/medx_access_lifecycle_policy_v1.yaml`
- Site: `synthetic-site-riverdale` / tenant `synthetic-tenant-a`
- Seed: `POST /api/medx/workflow/demo/access-lifecycle/seed` (fixture auth)
- Admin UI: `/medx-demo/access_admin.html` backed by `GET /api/medx/workflow/demo/access-lifecycle/admin`
- Withdraw optional sharing: `POST /api/medx/workflow/demo/access-lifecycle/withdraw-sharing`

## Exact authorization checks (service boundary)

1. `principal.allows_patient` / `principal.allows_source` (legacy scope file + fixture principal)
2. `grant.is_effective_at` (effective window; expired/revoked fail closed)
3. `grant.allows_patient` / `grant.allows_source_category` / `permitted_actions` / `allowed_purpose`
4. Bound `access_grant_ids` resolved to latest revision (narrow/revoke bumps revision)
5. `bound_grant_revision` for in-flight jobs, cached replay, and resumed workers
6. `revalidate_before_visible` before releasing projections or cached replay payloads
7. Research workspace retains `ResearchPurposeGrant.require_active()` plus lifecycle export/resume fence when grants are seeded

## Remaining policy dependencies (real institution)

- Hospital IAM → `MedxWorkflowPrincipal` mapping (`configs/medical/medx_workflow_scope.yaml`)
- Legal/IRB study approvals → `medx_research_purpose_grant` (+ lifecycle research grant linkage)
- Patient consent artifacts → sharing grants and companion policy (`patient_companion_policy_v1.yaml`)
- Genomic release committees → restricted source categories on genomic grants
- Central audit log sink (operational logs redact restricted fields; full basis in `medx_access_decision` for authorized reviewers only)