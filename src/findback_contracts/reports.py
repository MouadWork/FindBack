"""Report contracts (``POST /reports``, create only; reports are never readable)."""

from typing import Annotated

from pydantic import StringConstraints

from findback_contracts import limits
from findback_contracts.common import WriteModel
from findback_contracts.enums import ReportTargetType


class ReportCreateRequest(WriteModel):
    target_type: ReportTargetType
    target_id: Annotated[
        str,
        StringConstraints(
            min_length=limits.REPORT_TARGET_ID_MIN, max_length=limits.REPORT_TARGET_ID_MAX
        ),
    ]
    reason: Annotated[
        str,
        StringConstraints(min_length=limits.REPORT_REASON_MIN, max_length=limits.REPORT_REASON_MAX),
    ]
