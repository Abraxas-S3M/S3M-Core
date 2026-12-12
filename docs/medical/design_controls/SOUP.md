# MEDX software of unknown provenance (SOUP)

Generated offline from CycloneDX SBOM and `configs/medical/medx_sources.yaml`.
DRAFT — quality and regulatory review required.

## Python/runtime components (SBOM)

| Name | Version | Licence | Purpose | Safety relevance | Anomaly list |
| --- | --- | --- | --- | --- | --- |
| PharmCAT | PIN_ON_ACQUISITION | MPL-2.0 | PGx calling for pharmacogenomics pipeline (MX-17) | Clinical interoperability or decision-support dependency — version drift may change outputs. | https://github.com/advisories |
| hgvs | PIN_ON_ACQUISITION | Apache-2.0 | Variant parse and normalization (MX-18) | Engineering support component — monitor for supply-chain and licence anomalies. | https://github.com/advisories |
| vrs-python | PIN_ON_ACQUISITION | Apache-2.0 | GA4GH VRS identifiers for variants (MX-18) | Engineering support component — monitor for supply-chain and licence anomalies. | https://github.com/advisories |
| presidio | PIN_ON_ACQUISITION | MIT | Text de-identification for synthetic and staging pipelines (MX-06) | Engineering support component — monitor for supply-chain and licence anomalies. | https://github.com/advisories |
| FHIR-Tools-for-Anonymization | PIN_ON_ACQUISITION | MIT | FHIR Safe Harbor anonymization CLI/service (MX-06) | Clinical interoperability or decision-support dependency — version drift may change outputs. | https://github.com/advisories |
| livekit | PIN_ON_ACQUISITION | Apache-2.0 | Telehealth real-time media server (MX-11) | Clinical interoperability or decision-support dependency — version drift may change outputs. | https://github.com/advisories |
| python-sdks | PIN_ON_ACQUISITION | Apache-2.0 | Python SDK for LiveKit telehealth sessions (MX-11) | Engineering support component — monitor for supply-chain and licence anomalies. | https://github.com/advisories |
| faster-whisper | PIN_ON_ACQUISITION | MIT | Local speech transcription without cloud egress (MX-30) | Engineering support component — monitor for supply-chain and licence anomalies. | https://github.com/advisories |
| schemas | PIN_ON_ACQUISITION | Apache-2.0 | Wearable and patient-generated health data schemas (MX-09/MX-10) | Clinical interoperability or decision-support dependency — version drift may change outputs. | https://github.com/advisories |
| client-py | PIN_ON_ACQUISITION | Apache-2.0 | SMART on FHIR launch and OAuth client (MX-23) | Clinical interoperability or decision-support dependency — version drift may change outputs. | https://github.com/advisories |
| liboqs-python | PIN_ON_ACQUISITION | MIT | ML-KEM and post-quantum crypto bindings for sovereign deployments (MX-28) | Security-critical SOUP — vulnerability monitoring required. | https://github.com/advisories |

## Pinned upstream source repos (medx_sources.yaml)

- **medgemma_examples** @ `311b0458271d` — medical model notebook reference (licence review: catalog_audited_phase2)
- **synthea** @ `0857400eacbb` — synthetic FHIR patients (licence review: catalog_audited_phase2)
- **hapi_fhir** @ `af37885feef4` — FHIR interoperability reference (licence review: catalog_audited_phase2)
- **medplum** @ `cbd3db1e9785` — FHIR backend alternative (licence review: catalog_audited_phase2)
- **ohif** @ `57804a90ae6e` — DICOM web viewer; later imaging lab (licence review: pending)
- **monai** @ `b20a4798c6e8` — medical imaging ML framework; later imaging lab (licence review: catalog_audited_phase2)
- **atlas3** @ `394e6821e13d` — cohort research prototype; evaluate maturity (licence review: catalog_audited_phase2)
- **cbioportal** @ `40e3581eccf1` — cancer genomics, research adapter (licence review: catalog_audited_phase2)
- **civic_v2** @ `51292dcbc336` — variant-evidence research adapter (licence review: catalog_audited_phase2)
- **pyhealth** @ `0908f8073b50` — healthcare ML research and benchmarks (licence review: catalog_audited_phase2)
- **scgpt** @ `cebd6fae655b` — single-cell research; no clinical decisions (licence review: catalog_audited_phase2)
- **boltz** @ `b1ebfc46ecf5` — molecular interaction research; no clinical decisions (licence review: catalog_audited_phase2)

## Model acquisition catalog entries

- **medgemma_2_e4b** — synthetic Patient 360 and radiology-report research (licence: health-ai-developer-foundations, inference_enabled: False)
- **medgemma_2_26b** — hospital-server clinical language evaluation (licence: health-ai-developer-foundations, inference_enabled: False)
- **cellgemma_e4b** — preclinical research — never patient-specific treatment orders (licence: Apache-2.0, inference_enabled: False)
- **lechonk_fp8_existing** — None (licence: separate review required, inference_enabled: False)
