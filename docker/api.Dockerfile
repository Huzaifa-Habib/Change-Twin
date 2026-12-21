# syntax=docker/dockerfile:1
# ChangeTwin API image (Phase 3 task 5). Build from the repository root:
#   docker compose build api
#
# Security notes (CLAUDE.md "Security rules", docs/threat_model.md C22, C23, C25, C26, C31):
# - Every base image is pinned by digest. The tag in front of the digest is for people and Dependabot;
#   Docker uses only the digest. Digests read with `docker buildx imagetools inspect` on 22 Dec 2026.
# - Two stages. The build stage has uv and builds the virtual environment from uv.lock (`--locked`, so a
#   lock that does not match pyproject.toml stops the build). The final stage gets only that virtual
#   environment and the two Python packages (changetwin/, api/): no uv, no tests, no docs, no compiler.
# - The final stage runs as an unprivileged user (uid 10001) that owns nothing in the image, so even
#   without compose's `read_only: true` the process could not change the application files.
# - No secret is needed or copied. .dockerignore keeps .env, .git and local caches out of the context.

# ---------------------------------------------------------------- build stage
FROM ghcr.io/astral-sh/uv:0.13.10@sha256:a3ea1357342c1a4bf9a0c53a3deb1b55379aefa037338d8113d5771efa01774f AS uv

FROM python:3.12.16-slim-trixie@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14 AS build

COPY --from=uv /uv /usr/local/bin/uv

# Compile bytecode at build time (the final file system is read-only); copy instead of hard-linking
# from uv's cache; use the image's Python only and never download one.
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv

WORKDIR /src

# The runtime dependencies from uv.lock plus the `integration` group (pybatfish), because the API runs
# uploaded cases against the Batfish service from Phase 3 task 9; no dev or ml group. The project itself
# is not installed as a package (that would download the build backend, which uv.lock does not pin); its
# two packages are copied as source to /app and found through PYTHONPATH.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --group integration --no-install-project

WORKDIR /app
COPY changetwin/ changetwin/
COPY api/ api/
# The lab networks' inventory and rules: every upload is checked against one of them (api/runner.py).
COPY networks/ networks/
RUN python -m compileall -q changetwin api

# ---------------------------------------------------------------- final stage
FROM python:3.12.16-slim-trixie@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14 AS final

# pip of the base image is not needed at run time (the virtual environment has no pip either);
# removing it also removes its findings from the image scan.
RUN python -m pip uninstall --yes --quiet pip \
    && groupadd --system --gid 10001 changetwin \
    && useradd --system --uid 10001 --gid 10001 --no-create-home --home-dir /nonexistent \
       --shell /usr/sbin/nologin changetwin

COPY --from=build /opt/venv /opt/venv
COPY --from=build /app /app

ENV PATH="/opt/venv/bin:${PATH}" \
    PYTHONPATH=/app \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

USER 10001:10001
WORKDIR /app

EXPOSE 8000

# Healthy when GET /api/health answers 200 with status "ok". The Host header is 127.0.0.1, one of the
# API's allowed hosts (C62). Python is used because the slim image has no curl or wget.
HEALTHCHECK --interval=10s --timeout=5s --start-period=20s --retries=5 \
    CMD ["python", "-c", "import json, urllib.request; r = urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4); assert r.status == 200 and json.load(r).get('status') == 'ok'"]

# Inside the container the API listens on the container's own interfaces so nginx (the web service)
# can reach it over the compose network. Compose publishes no port for it: from the host it is reached
# only through the web service on 127.0.0.1:5173 (C20).
CMD ["uvicorn", "--factory", "api.app:create_app", "--host", "0.0.0.0", "--port", "8000", "--no-server-header"]
