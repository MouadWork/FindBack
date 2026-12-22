"""The deployed ``firestore.rules`` refuse every client request (decision D3).

The emulator applies ``firestore.rules`` to requests that are not made as the admin
service. A plain REST request, like a browser client would send, must be refused for
reading and for writing, whatever the collection.
"""

import httpx
import pytest

from tests.backend.integration._flows import found_item
from tests.backend.integration.conftest import DOCUMENTS, Services

pytestmark = pytest.mark.integration

COLLECTIONS = ("items", "itemSecrets", "claims", "chats", "reports", "idempotencyRecords")


@pytest.mark.parametrize("collection", COLLECTIONS)
def test_client_reads_and_writes_are_denied(
    svc: Services, emulator_http: httpx.Client, collection: str
) -> None:
    item_id = found_item(svc)
    read = emulator_http.get(f"{DOCUMENTS}/{collection}/{item_id}")
    assert read.status_code == 403
    listed = emulator_http.get(f"{DOCUMENTS}/{collection}")
    assert listed.status_code == 403
    write = emulator_http.post(
        f"{DOCUMENTS}/{collection}", json={"fields": {"title": {"stringValue": "x"}}}
    )
    assert write.status_code == 403
