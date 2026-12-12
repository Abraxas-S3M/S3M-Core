# MEDX API hardened runtime image (MX-42) — assessor-oriented build choices.
# Build: docker build -f docker/medx/Dockerfile -t medx-api:hardened .
# Base digest: replace @sha256:__MEDX_RUNTIME_DIGEST__ before production promotion.

# --- builder: dependencies and app payload ---
FROM python:3.11-slim-bookworm@sha256:__MEDX_BUILDER_DIGEST__ AS builder

ENV PIP_NO_CACHE_DIR=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /build

COPY configs/medical/medx_staging_release_deps.txt /build/requirements-medx.runtime.txt
RUN pip install --prefix=/install -r /build/requirements-medx.runtime.txt

COPY src/ /build/src/
COPY configs/ /build/configs/
COPY scripts/start_api.py /build/scripts/start_api.py

# --- runtime: distroless, non-root, read-only root ---
FROM gcr.io/distroless/python3-debian12:nonroot@sha256:__MEDX_RUNTIME_DIGEST__ AS runtime

ENV PYTHONPATH=/app \
    PYTHONUNBUFFERED=1 \
    S3M_MEDX_DEPLOYMENT_PROFILE=synthetic_demo

WORKDIR /app

COPY --from=builder /install /install
COPY --from=builder /build/src /app/src
COPY --from=builder /build/configs /app/configs
COPY --from=builder /build/scripts/start_api.py /app/scripts/start_api.py

ENV PATH=/install/bin:$PATH

USER nonroot:nonroot
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["/install/bin/python3", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health')"]

LABEL org.opencontainers.image.title="Abraxas MEDX API" \
      org.opencontainers.image.description="Hardened MEDX API tier — synthetic health engineering only" \
      org.opencontainers.image.vendor="Abraxas S3M" \
      org.opencontainers.image.source="https://github.com/Abraxas-S3M/S3M-Core" \
      io.abraxas.medx.deployment_profile="${S3M_MEDX_DEPLOYMENT_PROFILE}" \
      io.abraxas.medx.hardening="distroless-nonroot-readonly-root"

ENTRYPOINT ["/install/bin/python3", "/app/scripts/start_api.py"]