# FindBack with demo posts, to try it out: no account, no key, nothing to configure.
#
#   GitHub Codespaces   .devcontainer/devcontainer.json builds and starts it
#   Docker              docker build -f demo/Dockerfile -t findback-demo .
#                       docker run --rm -p 8600:8600 findback-demo   then http://localhost:8600
#
# Accounts and posts live in the Firebase emulators inside this container and are gone when it
# stops. The public site is another image, ../Dockerfile, which never contains an emulator.

FROM python:3.13-slim AS app
WORKDIR /app
RUN pip install --no-cache-dir uv==0.9.17
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-cache
COPY scripts/fetch_detector_model.py scripts/
RUN python scripts/fetch_detector_model.py /models

FROM node:22-slim AS firebase
RUN npm install --global --no-fund --no-audit --no-update-notifier firebase-tools@14.4.0 \
    && firebase setup:emulators:firestore

FROM python:3.13-slim
# git, curl and procps are what a code editor (Codespaces) expects to find.
RUN apt-get update \
    && apt-get install --yes --no-install-recommends \
        nginx-light gettext-base openjdk-21-jre-headless git curl procps \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --uid 1000 --create-home --shell /bin/bash findback
COPY --from=firebase /usr/local/bin/node /usr/local/bin/node
COPY --from=firebase /usr/local/lib/node_modules/firebase-tools /opt/firebase-tools
COPY --from=firebase --chown=1000:1000 /root/.cache/firebase /home/findback/.cache/firebase
WORKDIR /app
COPY --from=app /app/.venv /app/.venv
COPY --from=app /models /models
COPY src src
COPY .streamlit .streamlit
COPY deploy deploy
COPY demo demo
COPY scripts/seed_demo_data.py scripts/
COPY firebase.json firestore.rules firestore.indexes.json ./
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1
USER findback
EXPOSE 8600
CMD ["bash", "/app/demo/start.sh"]
