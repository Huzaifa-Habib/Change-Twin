# syntax=docker/dockerfile:1
# ChangeTwin web image (Phase 3 task 5): the built React app served by nginx, which also forwards /api/ to
# the api service. Build from the repository root:
#   docker compose build web
#
# Security notes (CLAUDE.md "Security rules", docs/threat_model.md C22, C23, C25 to C30, C36):
# - Both base images are pinned by digest (read with `docker buildx imagetools inspect` on 22 Dec 2026).
# - The Node stage installs exactly web/package-lock.json (`npm ci`, no install scripts) and builds the app.
#   Only the built files (web/dist) reach the final image: no Node, no node_modules, no source.
# - The final stage is nginx-unprivileged: nginx runs as uid 101 and listens on 8080, so no root and no
#   capability is needed. docker/nginx.conf sends the security headers on every response.

# ---------------------------------------------------------------- build stage
FROM node:26.15.1-alpine3.25@sha256:5f34ae846dc28d3666d2929d94301a3cf79ca946c36f467525ee869dfb171e33 AS build

WORKDIR /web

# Dependencies first, from the lockfile only. --ignore-scripts: no package's install script runs.
COPY web/package.json web/package-lock.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund

COPY web/ ./
RUN npm run build

# ---------------------------------------------------------------- final stage
FROM nginxinc/nginx-unprivileged:1.31.7-alpine3.24@sha256:b5047b9b76845eac124358373c6852377c52e4b05834a47647e955dd91cb8f1e AS final

# The base image's user is 101; the next two steps change root-owned files, so they run as root.
USER 0:0

# Replace the whole nginx configuration (not only a conf.d file), so no default server, default page or
# setting from the base image is left behind. The base image's entrypoint scripts (which rewrite files
# in /etc/nginx at start) are removed too: the container starts nginx directly, on a read-only root.
COPY docker/nginx.conf /etc/nginx/nginx.conf
RUN rm -rf /etc/nginx/conf.d /etc/nginx/templates /usr/share/nginx/html /docker-entrypoint.d \
    /docker-entrypoint.sh

COPY --from=build --chown=0:0 /web/dist /usr/share/nginx/html

# The files are owned by root and only readable by nginx's user (uid 101).
USER 101:101

EXPOSE 8080

# Healthy when nginx serves the app's index page. busybox wget is part of the alpine base image.
HEALTHCHECK --interval=10s --timeout=5s --start-period=10s --retries=5 \
    CMD ["wget", "--quiet", "--spider", "http://127.0.0.1:8080/"]

# `daemon off;` is set in nginx.conf, so nginx stays in the foreground as the container's process.
ENTRYPOINT ["nginx"]
CMD []
