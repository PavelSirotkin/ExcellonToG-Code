"""Версия приложения. Формат: major.minor."""

from __future__ import annotations

import importlib

__all__ = ["LABEL", "VERSION"]

VERSION = "6.0"


def _flavor() -> str:
    """Метка пробной сборки; пусто для релизной сборки или запуска из исходников."""
    try:
        module = importlib.import_module("_build_flavor")
    except ImportError:
        return ""
    return str(getattr(module, "FLAVOR", ""))


#: Версия для показа пользователю (заголовок окна).
LABEL = f"{VERSION}-{_flavor()}" if _flavor() else VERSION

