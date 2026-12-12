"""Logging filter that scrubs synthetic PHI from every MEDX logger record."""

from __future__ import annotations

import logging

from src.medical.security_events.phi_patterns import scrub_phi_surface

_MEDX_LOGGER_PREFIXES = ("medx", "src.medical")


class MedxPhiScrubFilter(logging.Filter):
    """Mission control: security reviewers must not harvest PHI from operator logs."""

    def filter(self, record: logging.LogRecord) -> bool:
        if record.msg:
            record.msg = scrub_phi_surface(str(record.msg))
        if record.args:
            if isinstance(record.args, dict):
                record.args = {k: scrub_phi_surface(str(v)) for k, v in record.args.items()}
            elif isinstance(record.args, tuple):
                record.args = tuple(scrub_phi_surface(str(a)) for a in record.args)
        return True


def install_medx_phi_scrub_filter() -> None:
    """Attach scrub filter to MEDX loggers and the root logger (idempotent)."""
    flt = MedxPhiScrubFilter()
    for name, logger in logging.Logger.manager.loggerDict.items():
        if not isinstance(logger, logging.Logger):
            continue
        if name.startswith(_MEDX_LOGGER_PREFIXES) or name == "":
            if not any(isinstance(f, MedxPhiScrubFilter) for f in logger.filters):
                logger.addFilter(flt)
    root = logging.getLogger()
    if not any(isinstance(f, MedxPhiScrubFilter) for f in root.filters):
        root.addFilter(flt)
