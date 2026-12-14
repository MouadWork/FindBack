"""Photo privacy check and redaction (architecture section 8.4).

Both routes take ``multipart/form-data`` with the original in the file field ``photo``.
``/photos/redact`` also takes the text fields ``checkToken``, ``regions`` (a JSON array)
and ``reviewed``. The image work is CPU-bound: it runs in worker threads, at most
``MAX_IMAGE_JOBS`` at a time per app; further requests wait without holding a thread.
"""

import asyncio
from typing import Annotated, Final

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool

from findback_backend.api.actor import ApiRoute
from findback_backend.api.deps import CurrentActor, ServicesDep
from findback_backend.api.uploads import parse_fields, read_photo_upload
from findback_contracts.photos import (
    PhotoCheckResponse,
    PhotoRedactRequest,
    PhotoRedactResponse,
)

MAX_IMAGE_JOBS: Final = 2

router = APIRouter(tags=["photos"], route_class=ApiRoute)


def _image_jobs(request: Request) -> asyncio.Semaphore:
    jobs: asyncio.Semaphore = request.app.state.image_jobs
    return jobs


ImageJobs = Annotated[asyncio.Semaphore, Depends(_image_jobs)]


@router.post("/photos/check", response_model=PhotoCheckResponse)
async def check_photo(
    request: Request, actor: CurrentActor, services: ServicesDep, jobs: ImageJobs
) -> PhotoCheckResponse:
    upload = await read_photo_upload(request)
    async with jobs:
        return await run_in_threadpool(services.photos.check, actor, upload.photo)


@router.post("/photos/redact", response_model=PhotoRedactResponse)
async def redact_photo(
    request: Request, actor: CurrentActor, services: ServicesDep, jobs: ImageJobs
) -> PhotoRedactResponse:
    upload = await read_photo_upload(request, max_fields=len(PhotoRedactRequest.model_fields))
    body = parse_fields(PhotoRedactRequest, upload.fields)
    async with jobs:
        return await run_in_threadpool(services.photos.redact, actor, upload.photo, body)
