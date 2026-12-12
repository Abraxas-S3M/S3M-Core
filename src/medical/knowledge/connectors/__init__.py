"""Import plugin connectors so @register_connector side effects run before build_connectors."""

from __future__ import annotations

import src.medical.knowledge.connectors.genomics_mx49 as genomics_mx49

__all__ = ["genomics_mx49"]
