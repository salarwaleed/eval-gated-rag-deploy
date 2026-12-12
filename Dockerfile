# Multi-stage, non-root image for the ragapi service.
#
# Architecture-neutral (ADR-13): no --platform anywhere, every FROM is a
# multi-arch index digest, and uv comes from its multi-arch image. The same
# file builds amd64 in CI and arm64 on an Apple Silicon Mac.
# Digests are recorded in docs/pins.md; the pin test checks they match.

ARG PYTHON_IMAGE=python:3.14-slim-trixie@sha256:38252129834048ebaf378a26f982717f92dc6328708291e8638eb3d9c5940e58

FROM ghcr.io/astral-sh/uv:0.13.10@sha256:a3ea1357342c1a4bf9a0c53a3deb1b55379aefa037338d8113d5771efa01774f AS uv

# ---- builder: resolve the locked runtime dependencies into a virtualenv ----
FROM ${PYTHON_IMAGE} AS builder

COPY --from=uv /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv

WORKDIR /app

# Dependencies first, so a source change does not re-download them.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY src/ ./src/
RUN uv sync --frozen --no-dev --no-editable

# ---- runtime: the same pinned base, no uv, no build tools ----
FROM ${PYTHON_IMAGE} AS runtime

ARG GIT_SHA=unknown

LABEL org.opencontainers.image.title="ragapi" \
      org.opencontainers.image.description="RAG API with an offline mode and a retrieval eval gate" \
      org.opencontainers.image.source="https://github.com/salarwaleed/eval-gated-rag-deploy" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.revision="${GIT_SHA}"

RUN groupadd --system --gid 10001 app \
 && useradd --system --uid 10001 --gid 10001 --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin app

WORKDIR /app

# Owned by root and not writable by the app user: the code cannot be changed
# at run time even if the root filesystem were writable.
COPY --from=builder /app/.venv /app/.venv
COPY data/invoices.json data/invoices.json
# The in-cluster parity check runs the golden set from inside the image.
COPY eval/golden.jsonl eval/golden.jsonl

ENV PATH="/app/.venv/bin:${PATH}" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    RAG_CORPUS_PATH=/app/data/invoices.json \
    RAG_CHAT_DB=/data/chat.db \
    RAG_GIT_SHA=${GIT_SHA}

# The app never uses pip, and the base image's pip carries an SBOM naming an
# old setuptools that the image scan reports (docs/security.md, Supply chain).
# The base image's own python, because PATH now finds the venv's first.
RUN /usr/local/bin/python -m pip uninstall --yes pip

USER 10001:10001

EXPOSE 8000

ENTRYPOINT ["uvicorn", "ragapi.app:app", "--host", "0.0.0.0", "--port", "8000"]
