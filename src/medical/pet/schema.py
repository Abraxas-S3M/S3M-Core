"""SQLite schema definitions and migrations for the MEDX patient profile store."""

from __future__ import annotations

CURRENT_SCHEMA_VERSION = 6

MIGRATIONS: dict[int, list[str]] = {
    1: [
        """
        CREATE TABLE IF NOT EXISTS schema_meta (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            version INTEGER NOT NULL
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS medx_patients (
            tenant_id TEXT NOT NULL,
            patient_id TEXT NOT NULL,
            created_at TEXT NOT NULL,
            PRIMARY KEY (tenant_id, patient_id)
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS source_bindings (
            binding_id INTEGER PRIMARY KEY AUTOINCREMENT,
            tenant_id TEXT NOT NULL,
            source_namespace TEXT NOT NULL,
            resource_type TEXT NOT NULL,
            upstream_id TEXT NOT NULL,
            patient_id TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE (tenant_id, source_namespace, resource_type, upstream_id),
            FOREIGN KEY (tenant_id, patient_id) REFERENCES medx_patients(tenant_id, patient_id)
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS source_revisions (
            revision_id TEXT PRIMARY KEY,
            binding_id INTEGER NOT NULL,
            tenant_id TEXT NOT NULL,
            patient_id TEXT NOT NULL,
            upstream_version TEXT,
            payload_json TEXT NOT NULL,
            semantic_digest TEXT NOT NULL,
            canonicalization_version INTEGER NOT NULL,
            clinical_effective_time TEXT,
            clinical_time_precision TEXT NOT NULL DEFAULT 'missing',
            clinical_time_inferred INTEGER NOT NULL DEFAULT 0,
            medx_accepted_at TEXT NOT NULL,
            commit_seq INTEGER NOT NULL UNIQUE,
            amended INTEGER NOT NULL DEFAULT 0,
            intake_outcome TEXT NOT NULL,
            FOREIGN KEY (binding_id) REFERENCES source_bindings(binding_id)
        );
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_revisions_binding
        ON source_revisions(binding_id, commit_seq);
        """,
        """
        CREATE TABLE IF NOT EXISTS revision_predecessors (
            revision_id TEXT NOT NULL,
            predecessor_revision_id TEXT NOT NULL,
            PRIMARY KEY (revision_id, predecessor_revision_id),
            FOREIGN KEY (revision_id) REFERENCES source_revisions(revision_id),
            FOREIGN KEY (predecessor_revision_id) REFERENCES source_revisions(revision_id)
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS version_conflicts (
            conflict_id INTEGER PRIMARY KEY AUTOINCREMENT,
            binding_id INTEGER NOT NULL,
            upstream_version TEXT NOT NULL,
            existing_revision_id TEXT NOT NULL,
            attempted_digest TEXT NOT NULL,
            attempted_payload_json TEXT NOT NULL,
            recorded_at TEXT NOT NULL,
            commit_seq INTEGER NOT NULL,
            FOREIGN KEY (binding_id) REFERENCES source_bindings(binding_id),
            FOREIGN KEY (existing_revision_id) REFERENCES source_revisions(revision_id)
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS chain_resolutions (
            binding_id INTEGER NOT NULL,
            revision_id TEXT NOT NULL,
            resolved_at_commit INTEGER NOT NULL,
            PRIMARY KEY (revision_id),
            FOREIGN KEY (binding_id) REFERENCES source_bindings(binding_id)
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS binding_head_history (
            history_id INTEGER PRIMARY KEY AUTOINCREMENT,
            binding_id INTEGER NOT NULL,
            revision_id TEXT NOT NULL,
            commit_seq INTEGER NOT NULL,
            superseded_at_commit INTEGER,
            selection_reason TEXT NOT NULL,
            FOREIGN KEY (binding_id) REFERENCES source_bindings(binding_id),
            FOREIGN KEY (revision_id) REFERENCES source_revisions(revision_id)
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS source_authority (
            tenant_id TEXT NOT NULL,
            source_namespace TEXT NOT NULL,
            resource_type TEXT NOT NULL,
            precedence_rank INTEGER NOT NULL,
            snapshot_commit INTEGER NOT NULL,
            PRIMARY KEY (tenant_id, source_namespace, resource_type)
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS pending_predecessor_links (
            revision_id TEXT NOT NULL,
            missing_predecessor_token TEXT NOT NULL,
            PRIMARY KEY (revision_id, missing_predecessor_token)
        );
        """,
    ],
    2: [
        """
        CREATE TABLE IF NOT EXISTS findings (
            finding_id TEXT NOT NULL,
            tenant_id TEXT NOT NULL,
            patient_id TEXT NOT NULL,
            created_at TEXT NOT NULL,
            finding_kind TEXT NOT NULL DEFAULT 'clinical',
            PRIMARY KEY (tenant_id, finding_id),
            FOREIGN KEY (tenant_id, patient_id) REFERENCES medx_patients(tenant_id, patient_id)
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS finding_revisions (
            revision_id TEXT PRIMARY KEY,
            finding_id TEXT NOT NULL,
            tenant_id TEXT NOT NULL,
            patient_id TEXT NOT NULL,
            revision_number INTEGER NOT NULL,
            claim_type TEXT NOT NULL,
            claim_json TEXT NOT NULL,
            producer_id TEXT NOT NULL,
            producer_version TEXT NOT NULL,
            scope_json TEXT NOT NULL,
            policy_version TEXT NOT NULL,
            lifecycle_state TEXT NOT NULL,
            created_at TEXT NOT NULL,
            commit_seq INTEGER NOT NULL UNIQUE,
            supersedes_revision_id TEXT,
            UNIQUE (tenant_id, finding_id, revision_number),
            FOREIGN KEY (tenant_id, finding_id) REFERENCES findings(tenant_id, finding_id)
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS finding_evidence_edges (
            edge_id TEXT PRIMARY KEY,
            finding_revision_id TEXT NOT NULL,
            tenant_id TEXT NOT NULL,
            evidence_revision_id TEXT NOT NULL,
            relationship TEXT NOT NULL,
            locator_json TEXT NOT NULL,
            verification_fingerprint TEXT NOT NULL,
            citation_valid INTEGER NOT NULL,
            citation_validation_json TEXT NOT NULL,
            FOREIGN KEY (finding_revision_id) REFERENCES finding_revisions(revision_id),
            FOREIGN KEY (evidence_revision_id) REFERENCES source_revisions(revision_id)
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS clinician_reviews (
            review_id TEXT PRIMARY KEY,
            tenant_id TEXT NOT NULL,
            finding_id TEXT NOT NULL,
            finding_revision_id TEXT NOT NULL,
            actor_id TEXT NOT NULL,
            decision TEXT NOT NULL,
            reason TEXT,
            evidence_viewed_json TEXT NOT NULL,
            reviewed_at TEXT NOT NULL,
            commit_seq INTEGER NOT NULL,
            FOREIGN KEY (finding_revision_id) REFERENCES finding_revisions(revision_id)
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS synthetic_imaging_reports (
            report_id TEXT PRIMARY KEY,
            tenant_id TEXT NOT NULL,
            patient_id TEXT NOT NULL,
            binding_id INTEGER NOT NULL,
            headline_revision_id TEXT NOT NULL,
            seeded_finding_id TEXT,
            FOREIGN KEY (binding_id) REFERENCES source_bindings(binding_id)
        );
        """,
    ],
    3: [
        """
        CREATE TABLE IF NOT EXISTS global_commit_seq (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            next_value INTEGER NOT NULL
        );
        """,
        """
        INSERT OR IGNORE INTO global_commit_seq (id, next_value) VALUES (1, 1);
        """,
    ],
    4: [
        """
        CREATE TABLE IF NOT EXISTS synthetic_case_handoff (
            job_id TEXT PRIMARY KEY,
            case_id TEXT NOT NULL,
            intake_key TEXT NOT NULL,
            consumer TEXT NOT NULL,
            idempotency_key TEXT NOT NULL,
            state TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            error_message TEXT,
            created_at TEXT NOT NULL,
            completed_at TEXT,
            UNIQUE (idempotency_key)
        );
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_synthetic_handoff_pending
        ON synthetic_case_handoff(state, created_at);
        """,
        """
        CREATE TABLE IF NOT EXISTS synthetic_case_identifier_map (
            case_id TEXT NOT NULL,
            logical_role TEXT NOT NULL,
            store_name TEXT NOT NULL,
            external_id TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (case_id, logical_role, store_name)
        );
        """,
        """
        INSERT OR IGNORE INTO synthetic_case_identifier_map
            (case_id, logical_role, store_name, external_id, updated_at)
        VALUES
            ('demo06-synthetic-case', 'finding_legacy_seed', 'workflow_findings',
             'finding-followup-nodule-001', '2026-01-01T00:00:00+00:00'),
            ('demo06-synthetic-case', 'finding_legacy_seed', 'workflow_findings_mapped',
             'finding-demo06-pulm-nodule', '2026-01-01T00:00:00+00:00');
        """,
    ],
    5: [
        """
        CREATE TABLE IF NOT EXISTS authorized_evidence_snapshots (
            snapshot_id TEXT PRIMARY KEY,
            tenant_id TEXT NOT NULL,
            patient_id TEXT NOT NULL,
            evidence_checkpoint_commit_seq INTEGER NOT NULL,
            evidence_digest TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_auth_snap_patient
        ON authorized_evidence_snapshots(tenant_id, patient_id, evidence_checkpoint_commit_seq);
        """,
        """
        CREATE TABLE IF NOT EXISTS medx_personal_baselines (
            baseline_id TEXT PRIMARY KEY,
            tenant_id TEXT NOT NULL,
            patient_id TEXT NOT NULL,
            evidence_checkpoint_commit_seq INTEGER NOT NULL,
            baseline_json TEXT NOT NULL,
            computed_at TEXT NOT NULL,
            policy_version TEXT NOT NULL
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS medx_forecast_ledger (
            forecast_id TEXT PRIMARY KEY,
            tenant_id TEXT NOT NULL,
            patient_id TEXT NOT NULL,
            forecast_target TEXT NOT NULL,
            horizon_days INTEGER NOT NULL,
            issued_at TEXT NOT NULL,
            evidence_snapshot_id TEXT NOT NULL,
            evidence_checkpoint_commit_seq INTEGER NOT NULL,
            producer_id TEXT NOT NULL,
            producer_version TEXT NOT NULL,
            policy_version TEXT NOT NULL,
            input_coverage_json TEXT NOT NULL,
            score REAL,
            abstention_reason TEXT,
            synthetic_cohort_id TEXT NOT NULL,
            revision_cause TEXT NOT NULL,
            prior_evidence_checkpoint_commit_seq INTEGER,
            FOREIGN KEY (evidence_snapshot_id) REFERENCES authorized_evidence_snapshots(snapshot_id)
        );
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_forecast_patient
        ON medx_forecast_ledger(tenant_id, patient_id, issued_at);
        """,
        """
        CREATE TABLE IF NOT EXISTS medx_forecast_outcomes (
            outcome_record_id TEXT PRIMARY KEY,
            forecast_id TEXT NOT NULL,
            linkage_state TEXT NOT NULL,
            outcome_definition_id TEXT NOT NULL,
            source_event_revision_id TEXT,
            observed_value_json TEXT,
            evaluated_at TEXT NOT NULL,
            corrects_outcome_record_id TEXT,
            FOREIGN KEY (forecast_id) REFERENCES medx_forecast_ledger(forecast_id)
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS medx_forecast_outcome_evaluations (
            evaluation_id TEXT PRIMARY KEY,
            outcome_record_id TEXT NOT NULL,
            brier_contribution REAL,
            metric_json TEXT NOT NULL,
            recorded_at TEXT NOT NULL,
            FOREIGN KEY (outcome_record_id) REFERENCES medx_forecast_outcomes(outcome_record_id)
        );
        """,
    ],
    6: [
        """
        CREATE TABLE IF NOT EXISTS patient_source_identity_keys (
            identity_key_id INTEGER PRIMARY KEY AUTOINCREMENT,
            tenant_id TEXT NOT NULL,
            assigning_authority TEXT NOT NULL,
            source_namespace TEXT NOT NULL,
            source_identifier TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE (tenant_id, assigning_authority, source_namespace, source_identifier)
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS patient_identity_mapping_versions (
            mapping_version_id TEXT PRIMARY KEY,
            identity_key_id INTEGER NOT NULL,
            tenant_id TEXT NOT NULL,
            assigning_authority TEXT NOT NULL,
            source_namespace TEXT NOT NULL,
            source_identifier TEXT NOT NULL,
            internal_patient_id TEXT NOT NULL,
            evidence_json TEXT NOT NULL,
            effective_time TEXT NOT NULL,
            recorded_time TEXT NOT NULL,
            version INTEGER NOT NULL,
            status TEXT NOT NULL,
            prior_mapping_version_id TEXT,
            UNIQUE (identity_key_id, version),
            FOREIGN KEY (identity_key_id) REFERENCES patient_source_identity_keys(identity_key_id)
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS patient_identity_current (
            identity_key_id INTEGER PRIMARY KEY,
            current_mapping_version_id TEXT,
            display_status TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (identity_key_id) REFERENCES patient_source_identity_keys(identity_key_id),
            FOREIGN KEY (current_mapping_version_id) REFERENCES patient_identity_mapping_versions(mapping_version_id)
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS patient_identity_decisions (
            decision_id TEXT PRIMARY KEY,
            mapping_version_id TEXT NOT NULL,
            tenant_id TEXT NOT NULL,
            action TEXT NOT NULL,
            reviewer_id TEXT NOT NULL,
            reason_code TEXT NOT NULL,
            expected_version INTEGER NOT NULL,
            recorded_at TEXT NOT NULL,
            correction_internal_patient_id TEXT,
            new_mapping_version_id TEXT,
            FOREIGN KEY (mapping_version_id) REFERENCES patient_identity_mapping_versions(mapping_version_id)
        );
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_identity_decisions_mapping
        ON patient_identity_decisions(mapping_version_id, recorded_at);
        """,
        """
        CREATE TABLE IF NOT EXISTS patient_identity_conflicts (
            conflict_id INTEGER PRIMARY KEY AUTOINCREMENT,
            identity_key_id INTEGER NOT NULL,
            existing_mapping_version_id TEXT,
            attempted_internal_patient_id TEXT NOT NULL,
            evidence_intake_id TEXT NOT NULL,
            state TEXT NOT NULL,
            recorded_at TEXT NOT NULL,
            resolved_at TEXT,
            resolution_decision_id TEXT,
            FOREIGN KEY (identity_key_id) REFERENCES patient_source_identity_keys(identity_key_id)
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS identity_intake_evidence (
            evidence_intake_id TEXT PRIMARY KEY,
            tenant_id TEXT NOT NULL,
            identity_key_id INTEGER,
            scope_state TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            intake_key TEXT,
            source_adapter_id TEXT,
            recorded_at TEXT NOT NULL,
            FOREIGN KEY (identity_key_id) REFERENCES patient_source_identity_keys(identity_key_id)
        );
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_identity_intake_scope
        ON identity_intake_evidence(tenant_id, scope_state, recorded_at);
        """,
        """
        CREATE TABLE IF NOT EXISTS identity_correction_reprocess (
            reprocess_id TEXT PRIMARY KEY,
            decision_id TEXT NOT NULL,
            object_type TEXT NOT NULL,
            object_id TEXT NOT NULL,
            patient_id TEXT NOT NULL,
            state TEXT NOT NULL,
            recorded_at TEXT NOT NULL,
            completed_at TEXT,
            summary TEXT NOT NULL,
            FOREIGN KEY (decision_id) REFERENCES patient_identity_decisions(decision_id)
        );
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_identity_reprocess_patient
        ON identity_correction_reprocess(patient_id, state);
        """,
    ],
}