# FindBack in one container: nginx in front of the API (uvicorn) and the pages (Streamlit).
#
# One public address is required: the session cookie (__Host-findback_session) is set by the
# API and must also reach Streamlit. See docs/deployment.md. No secret is ever built in.
#
#   docker build -t findback .

FROM python:3.13-slim AS build
WORKDIR /app
RUN pip install --no-cache-dir uv==0.9.17
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-cache
# The detection model (YOLOX-S, Apache 2.0) is downloaded once, here, and its size and
# SHA-256 are checked by the script. The running app never downloads anything.
COPY scripts/fetch_detector_model.py scripts/
RUN python scripts/fetch_detector_model.py /models

FROM python:3.13-slim
RUN apt-get update \
    && apt-get install --yes --no-install-recommends nginx-light gettext-base \
    && rm -rf /var/lib/apt/lists/* \
    # Group 1000 may read the host's secret files (Render: /etc/secrets).
    && groupadd --gid 1000 findback \
    && useradd --uid 1000 --gid 1000 --no-create-home --home-dir /tmp findback
WORKDIR /app
COPY --from=build /app/.venv /app/.venv
COPY --from=build /models /models
COPY src src
COPY .streamlit .streamlit
COPY deploy deploy
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONPATH=/app/src \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    HOME=/tmp \
    OPENCV_FOR_THREADS_NUM=1 \
    OMP_NUM_THREADS=1 \
    MALLOC_ARENA_MAX=2 \
    FINDBACK_ENV=prod \
    FINDBACK_DETECTOR_ENABLED=true \
    FINDBACK_DETECTOR_MODEL_PATH=/models/object_detection_yolox_2022nov.onnx \
    FINDBACK_DETECTOR_MODEL_SHA256=c5c2d13e59ae883e6af3b45daea64af4833a4951c92d116ec270d9ddbe998063 \
    FINDBACK_DETECTOR_INPUT_SIZE=640
USER 1000:1000
EXPOSE 10000
CMD ["bash", "deploy/start.sh"]
