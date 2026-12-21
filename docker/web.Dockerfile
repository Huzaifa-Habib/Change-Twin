# syntax=docker/dockerfile:1
# ChangeTwin web image (Phase 3 task 5): the built React app served by nginx, which also forwards /api/ to
# the api service. Build from the repository root:
#   docker compose build web
#
# Security notes (CLAUDE.md "Security rules", docs/threat_model.md C22, C23, C25 to C30, C36):
# - Both base images are pinned by digest (read with `docker buildx imagetools inspect` on 22 Dec 2026).
# - The Node stage installs exactly web/package-lock.json (`npm ci`, no install scripts) and builds the app.
#   Only the built files (web/dist) reach the final image: no Node, no node_modules, no source.
# - The final stage is the official nginx alpine image, run as its `nginx` user (uid 101). Our nginx.conf
#   listens on 8080 and keeps the pid file and temporary files in /tmp, so no root and no capability is
#   needed. It sends the security headers on every response.
#   (nginxinc/nginx-unprivileged 1.31.7-alpine3.24 was tried first: its newest build, 19 Oct 2026, had 33
#   fixable HIGH/CRITICAL findings in alpine packages in the first compose CI run, 22 Dec 2026, so the newer
#   official build of 14 Dec 2026 is used instead; ADR 0010, "bump the image first".)

# ---------------------------------------------------------------- build stage
FROM node:26.15.1-alpine3.25@sha256:5f34ae846dc28d3666d2929d94301a3cf79ca946c36f467525ee869dfb171e33 AS build

WORKDIR /web

# Dependencies first, from the lockfile only. --ignore-scripts: no package's install script runs.
COPY web/package.json web/package-lock.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund

COPY web/ ./
RUN npm run build

# ---------------------------------------------------------------- final stage
FROM nginx:1.31.11-alpine3.24@sha256:25a0ee122bb000ec1286aa01f6dd34c8e01fb1a2c730e723398c513093cdc2c8 AS final

# The next steps change root-owned files, so they run as root (the base image's default user).
USER 0:0

# Security fix with a version floor. The newest official nginx alpine build (14 Dec 2026, alpine 3.24.4)
# still ships busybox, busybox-binsh and ssl_client 1.37.0-r31, which fail the Trivy gate on 9 fixable
# HIGH findings (CVE-2026-124747, fixed in -r35; CVE-2026-140044, -r32; CVE-2026-38754, -r33; compose CI
# run 50886122308, 22 Dec 2026). No newer nginx alpine digest existed on 22 Dec 2026, and Alpine v3.24/main
# has 1.37.0-r35 (pkgs.alpinelinux.org). Only these three packages are upgraded, and the `>=` floor makes
# the build fail if the repository cannot supply a fixed version. Remove this step once the base image
# ships -r35 or later (tests/unit/test_containers.py checks the floor while it is here).
RUN apk add --no-cache --upgrade 'busybox>=1.37.0-r35' 'busybox-binsh>=1.37.0-r35' 'ssl_client>=1.37.0-r35'

# Replace the whole nginx configuration (not only a conf.d file), so no default server, default page or
# setting from the base image is left behind. The base image's entrypoint scripts (which rewrite files
# in /etc/nginx at start) are removed too: the container starts nginx directly, on a read-only root.
COPY docker/nginx.conf /etc/nginx/nginx.conf
RUN rm -rf /etc/nginx/conf.d /etc/nginx/templates /usr/share/nginx/html /docker-entrypoint.d \
    /docker-entrypoint.sh

COPY --from=build --chown=0:0 /web/dist /usr/share/nginx/html

# The files are owned by root and only readable by nginx's user (uid 101, created by the base image).
USER 101:101

EXPOSE 8080

# Healthy when nginx serves the app's index page. busybox wget is part of the alpine base image.
HEALTHCHECK --interval=10s --timeout=5s --start-period=10s --retries=5 \
    CMD ["wget", "--quiet", "--spider", "http://127.0.0.1:8080/"]

# `daemon off;` is set in nginx.conf, so nginx stays in the foreground as the container's process.
ENTRYPOINT ["nginx"]
CMD []
