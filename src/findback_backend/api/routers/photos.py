"""Photo privacy check and redaction (architecture section 8.4).

Both routes take ``multipart/form-data`` with the original in the file field ``photo``.
``/photos/redact`` also takes the text fields ``checkToken``, ``regions`` (a JSON array)
and ``reviewed``. The image work is CPU-bound: it runs in worker threads, at most
``MAX_IMAGE_JOBS`` at a time per app; further requests wait without holding a thread.
The AI part of a check runs after its image job has ended.
"""

import asyncio
from typing import Annotated, Final

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool

from findback_backend.api.actor import ApiRoute
from findback_backend.api.deps import CurrentActor, ServicesDep
from findback_backend.api.rate_limit import WRITE_LIMITED, AiRateLimit
from findback_backend.api.uploads import parse_fields, read_photo_upload
from findback_contracts.ai import DescribePhotoRequest, DescribePhotoResponse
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
    request: Request,
    actor: CurrentActor,
    services: ServicesDep,
    jobs: ImageJobs,
    _limit: AiRateLimit,
) -> PhotoCheckResponse:
    upload = await read_photo_upload(request)
    async with jobs:
        prepared = await run_in_threadpool(services.photos.prepare, upload.photo)
    return await run_in_threadpool(services.photos.check, actor, upload.photo, prepared)


@router.post("/photos/describe", response_model=DescribePhotoResponse)
def describe_photo(
    request: DescribePhotoRequest,
    actor: CurrentActor,
    services: ServicesDep,
    _limit: AiRateLimit,
) -> DescribePhotoResponse:
    """Only a thumbnail approved by ``/photos/redact`` is accepted, never an original."""
    return services.photos.describe(actor, request)


@router.post("/photos/redact", response_model=PhotoRedactResponse, dependencies=WRITE_LIMITED)
async def redact_photo(
    request: Request, actor: CurrentActor, services: ServicesDep, jobs: ImageJobs
) -> PhotoRedactResponse:
    upload = await read_photo_upload(request, max_fields=len(PhotoRedactRequest.model_fields))
    body = parse_fields(PhotoRedactRequest, upload.fields)
    async with jobs:
        return await run_in_threadpool(services.photos.redact, actor, upload.photo, body)
