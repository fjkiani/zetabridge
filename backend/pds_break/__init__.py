"""PDS -> BreAK external-control integration.

Implements ``docs/PDS_BREAK_INTEGRATION_SPEC.md``. See ``service.py`` for the read-only
API surface consumed by ``backend/routers/signals.py``.
"""
from __future__ import annotations

from .bands import BAND_WIDTH_PP_AT_BOUND, CONTAMINATION_BAND, band_width_pp, wilson_interval
from .spec import (
    GOVERNING_SENTENCE,
    MANDATORY_FLAG_KEYS,
    PRIMARY_STRATUM_ID,
    WITHDRAWN_ETS_STRATUM_ID,
)

__all__ = [
    "BAND_WIDTH_PP_AT_BOUND",
    "CONTAMINATION_BAND",
    "GOVERNING_SENTENCE",
    "MANDATORY_FLAG_KEYS",
    "PRIMARY_STRATUM_ID",
    "WITHDRAWN_ETS_STRATUM_ID",
    "band_width_pp",
    "wilson_interval",
]
