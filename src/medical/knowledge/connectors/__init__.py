"""Auto-import connector plug-ins (pkgutil) so ``@register_connector`` runs at startup."""

from __future__ import annotations

import importlib
import pkgutil


def _discover_connectors() -> None:
    package_name = __name__
    prefix = f"{package_name}."
    for module_info in pkgutil.iter_modules(__path__, prefix):
        if module_info.name.endswith(".__init__"):
            continue
        importlib.import_module(module_info.name)


_discover_connectors()
