"""Item secret contracts (``GET``/``PUT /items/{id}/secret``, owner only).

The secret is the finder's private proof notes. It is never part of a public model.
"""

from findback_contracts.common import ReadModel, WriteModel
from findback_contracts.items import SecretText


class ItemSecretUpdateRequest(WriteModel):
    expected_details: SecretText


class ItemSecretView(ReadModel):
    item_id: str
    expected_details: str = ""
    updated_at: int = 0
