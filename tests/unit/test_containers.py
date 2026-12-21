"""Static checks on the container setup (Phase 3 task 5, docs/threat_model.md C20 to C30, C41, C42).

These tests read the files only; they build and start nothing. The running stack is checked by
the ``compose`` GitHub Actions job (``.github/workflows/compose.yml``, decision D3), which asserts
the same header values on a live response.

- ``docker-compose.yml``: every published port is bound to ``127.0.0.1``; every service has
  ``no-new-privileges``, ``cap_drop: [ALL]``, a non-root user, a read-only root and a healthcheck;
  every image is pinned by digest, or built here from a Dockerfile whose ``FROM`` lines are all
  pinned by digest; ``depends_on`` waits for health; the API is not published.
- ``docker/*.Dockerfile``: the last stage runs as a non-root user and has a healthcheck; nothing is
  downloaded with ``ADD``.
- ``docker/nginx.conf``: the security headers (CSP ``default-src 'self'`` with ``frame-ancestors
  'none'``, ``nosniff``, ``no-referrer``) on every response, no ``unsafe-inline``/``unsafe-eval``,
  ``server_tokens off``, no directory listing, and the body size limits.
- ``.dockerignore`` and ``.github/workflows/compose.yml``: allow-list context; pinned actions and a
  read-only token.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
COMPOSE_FILE = REPO / "docker-compose.yml"
NGINX_CONF = REPO / "docker" / "nginx.conf"
DOCKERIGNORE = REPO / ".dockerignore"
COMPOSE_WORKFLOW = REPO / ".github" / "workflows" / "compose.yml"

DIGEST_IMAGE = re.compile(r"^[a-z0-9][a-z0-9._/-]*(:[A-Za-z0-9._-]+)?@sha256:[0-9a-f]{64}$")
FROM_LINE = re.compile(r"^FROM\s+(?:--platform=\S+\s+)?(\S+)(?:\s+AS\s+(\S+))?\s*$", re.IGNORECASE)
PINNED_ACTION = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_./-]+@[0-9a-f]{40}$")
LOOPBACK = "127.0.0.1"

APP_CSP = "default-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
API_CSP = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
COMMON_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
}
# One old and one new zip of at most 20 MB each (CLAUDE.md upload limits) plus 1 MB of framing.
UPLOAD_BODY_LIMIT = "41m"
APP_BODY_LIMIT = "16k"


# ---------------------------------------------------------------- helpers


def _compose() -> dict[str, Any]:
    data = yaml.safe_load(COMPOSE_FILE.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def _services() -> dict[str, dict[str, Any]]:
    services = _compose()["services"]
    assert isinstance(services, dict)
    return services


def _built_services() -> list[tuple[str, dict[str, Any]]]:
    return [(name, svc) for name, svc in _services().items() if "build" in svc]


def _dockerfile(service: dict[str, Any]) -> Path:
    build = service["build"]
    context = REPO / (build if isinstance(build, str) else build.get("context", "."))
    name = "Dockerfile" if isinstance(build, str) else build.get("dockerfile", "Dockerfile")
    return (context / name).resolve()


def _instructions(dockerfile: Path) -> list[str]:
    """Return the Dockerfile's instructions, continuation lines joined, comments dropped."""
    joined: list[str] = []
    current = ""
    for raw in dockerfile.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not current and (not line or line.startswith("#")):
            continue
        if line.endswith("\\"):
            current += line[:-1] + " "
            continue
        joined.append(current + line)
        current = ""
    assert not current, f"{dockerfile.name}: dangling line continuation"
    return joined


def _from_images(dockerfile: Path) -> list[tuple[str, str | None]]:
    """Return ``(image, stage_name)`` for every FROM line."""
    found = []
    for instruction in _instructions(dockerfile):
        if instruction.upper().startswith("FROM "):
            match = FROM_LINE.match(instruction)
            assert match, f"{dockerfile.name}: unexpected FROM line {instruction!r}"
            found.append((match.group(1), match.group(2)))
    return found


def _last_stage(dockerfile: Path) -> list[str]:
    """Return the instructions of the last build stage."""
    instructions = _instructions(dockerfile)
    starts = [i for i, ins in enumerate(instructions) if ins.upper().startswith("FROM ")]
    assert starts, f"{dockerfile.name}: no FROM line"
    return instructions[starts[-1] :]


def _published_ports(service: dict[str, Any]) -> Iterator[tuple[str, str]]:
    """Yield ``(host_ip, text)`` for every published port, in short or long syntax."""
    for port in service.get("ports", []):
        if isinstance(port, dict):
            yield str(port.get("host_ip", "")), str(port)
        else:
            text = str(port)
            parts = text.split(":")
            # "HOST_IP:HOST:CONTAINER" is the only short form that names the address.
            yield (parts[0] if len(parts) == 3 else ""), text  # noqa: PLR2004


def _nginx_directives() -> list[tuple[tuple[str, ...], str]]:
    """Parse nginx.conf into ``(enclosing blocks, directive)`` pairs.

    A small parser for this file's layout: one directive or block opening per line, ``#`` comments.
    """
    stack: list[str] = []
    found: list[tuple[tuple[str, ...], str]] = []
    for raw in NGINX_CONF.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if line.endswith("{"):
            stack.append(" ".join(line[:-1].split()))
        elif line == "}":
            assert stack, "nginx.conf: unbalanced '}'"
            stack.pop()
        else:
            assert line.endswith(";"), f"nginx.conf: directive without ';': {line!r}"
            found.append((tuple(stack), line[:-1].strip()))
    assert not stack, f"nginx.conf: unclosed blocks {stack}"
    return found


def _block(*path: str) -> list[str]:
    """Return the directives directly inside the block at ``path``."""
    return [d for blocks, d in _nginx_directives() if blocks == path]


def _headers(directives: list[str]) -> dict[str, list[str]]:
    """Map header name to the values of its ``add_header`` directives (with ``always`` checked)."""
    headers: dict[str, list[str]] = {}
    for directive in directives:
        if not directive.startswith("add_header "):
            continue
        match = re.fullmatch(r'add_header\s+(\S+)\s+"([^"]*)"\s+always', directive)
        assert match, f"add_header must quote its value and end with 'always': {directive!r}"
        headers.setdefault(match.group(1), []).append(match.group(2))
    return headers


SERVER = ("http", "server")


# ---------------------------------------------------------------- docker-compose.yml


@pytest.mark.parametrize(
    ("port", "host_ip"),
    [
        ("127.0.0.1:5173:8080", "127.0.0.1"),
        ("5173:8080", ""),  # all interfaces: must be rejected
        ("8080", ""),
        ("0.0.0.0:5173:8080", "0.0.0.0"),  # noqa: S104 (a rejected example)
        ({"target": 8080, "published": 5173}, ""),
        ({"target": 8080, "published": 5173, "host_ip": "127.0.0.1"}, "127.0.0.1"),
    ],
)
def test_port_reader_finds_the_bound_address(port: str | dict[str, Any], host_ip: str) -> None:
    assert [ip for ip, _ in _published_ports({"ports": [port]})] == [host_ip]


def test_from_reader_rejects_a_tag_only_base(tmp_path: Path) -> None:
    dockerfile = tmp_path / "x.Dockerfile"
    dockerfile.write_text(
        "FROM python:3.12-slim AS build\nRUN true\nFROM build\nUSER 1:1\n", encoding="utf-8"
    )
    froms = _from_images(dockerfile)
    assert froms == [("python:3.12-slim", "build"), ("build", None)]
    assert not DIGEST_IMAGE.match(froms[0][0])
    assert _last_stage(dockerfile) == ["FROM build", "USER 1:1"]


def test_compose_has_the_three_services() -> None:
    assert set(_services()) == {"batfish", "api", "web"}


@pytest.mark.parametrize("name", ["batfish", "api", "web"])
def test_every_published_port_is_bound_to_loopback(name: str) -> None:
    for host_ip, text in _published_ports(_services()[name]):
        assert host_ip == LOOPBACK, f"{name}: port {text} is not bound to {LOOPBACK}"


def test_only_batfish_and_web_are_published() -> None:
    published = {name: list(svc.get("ports", [])) for name, svc in _services().items()}
    assert published["api"] == []
    assert published["web"] == [f"{LOOPBACK}:5173:8080"]
    assert published["batfish"] == [f"{LOOPBACK}:9996:9996"]


@pytest.mark.parametrize("name", ["batfish", "api", "web"])
def test_every_service_is_hardened(name: str) -> None:
    service = _services()[name]
    assert "no-new-privileges:true" in service.get("security_opt", [])
    assert service.get("cap_drop") == ["ALL"]
    assert "cap_add" not in service
    assert service.get("privileged", False) is False
    assert service.get("read_only") is True
    user = str(service.get("user", ""))
    assert user, f"{name}: no user set"
    assert user.split(":", maxsplit=1)[0] not in {"0", "root"}, f"{name}: runs as root"
    assert "network_mode" not in service
    assert service.get("restart") == "no"


@pytest.mark.parametrize("name", ["batfish", "api", "web"])
def test_every_service_has_a_healthcheck(name: str) -> None:
    check = _services()[name].get("healthcheck")
    assert isinstance(check, dict), f"{name}: no healthcheck"
    assert check.get("disable", False) is False
    test = check["test"]
    assert isinstance(test, list)
    assert test[0] == "CMD"
    assert len(test) > 1


@pytest.mark.parametrize("name", ["batfish", "api", "web"])
def test_every_image_is_pinned_or_built_from_pinned_bases(name: str) -> None:
    service = _services()[name]
    if "image" in service:
        assert "build" not in service, f"{name}: both image and build"
        assert DIGEST_IMAGE.match(str(service["image"])), f"{name}: image not pinned by digest"
        return
    dockerfile = _dockerfile(service)
    assert dockerfile.is_relative_to(REPO / "docker"), f"{name}: Dockerfile outside docker/"
    stages: set[str] = set()
    froms = _from_images(dockerfile)
    assert froms, f"{dockerfile.name}: no FROM line"
    for image, stage in froms:
        if image not in stages:
            assert DIGEST_IMAGE.match(image), f"{dockerfile.name}: FROM {image} is not pinned"
        if stage:
            stages.add(stage)


def test_dependencies_wait_for_health() -> None:
    services = _services()
    assert services["api"]["depends_on"] == {"batfish": {"condition": "service_healthy"}}
    assert services["web"]["depends_on"] == {"api": {"condition": "service_healthy"}}


def test_web_cannot_reach_batfish_directly() -> None:
    services = _services()
    assert services["web"]["networks"] == ["edge"]
    assert set(services["api"]["networks"]) == {"default", "edge"}
    assert "networks" not in services["batfish"]  # the implicit default network only


def test_api_settings_match_the_published_web_origin() -> None:
    env = _services()["api"]["environment"]
    assert env["CHANGETWIN_API_WEB_ORIGIN"] == "http://127.0.0.1:5173"
    assert set(env["CHANGETWIN_API_ALLOWED_HOSTS"].split(",")) == {"127.0.0.1", "api"}


def test_api_runs_against_the_pinned_batfish_service() -> None:
    services = _services()
    env = services["api"]["environment"]
    assert env["CHANGETWIN_API_BATFISH_HOST"] == "batfish"
    assert env["CHANGETWIN_API_BATFISH_PORT"] == "9996"
    pinned = services["batfish"]["image"].split("@", maxsplit=1)[1]
    assert env["CHANGETWIN_API_BATFISH_IMAGE"] == pinned
    assert env["CHANGETWIN_API_GIT_COMMIT"] == "${CHANGETWIN_GIT_COMMIT:-0000000}"
    assert env["CHANGETWIN_API_RUNS_DIR"].startswith("/tmp/")  # noqa: S108 (inside the tmpfs)


def test_api_image_has_the_batfish_client_and_the_lab_networks() -> None:
    instructions = _instructions(_dockerfile(_services()["api"]))
    syncs = [ins for ins in instructions if "uv sync" in ins]
    assert all("--group integration" in ins for ins in syncs)
    assert not any("--group ml" in ins or "--all-groups" in ins for ins in syncs)
    assert "COPY networks/ networks/" in instructions


@pytest.mark.parametrize("name", ["api", "web"])
def test_built_services_have_small_tmpfs_only(name: str) -> None:
    service = _services()[name]
    assert "volumes" not in service
    mounts = service["tmpfs"]
    assert len(mounts) == 1
    assert mounts[0].startswith("/tmp:")  # noqa: S108 (a tmpfs mount, checked as text)
    assert "size=" in mounts[0]


def test_no_secrets_or_env_files_in_compose() -> None:
    for name, service in _services().items():
        assert "env_file" not in service, name
        assert "secrets" not in service, name
    assert "secrets" not in _compose()


# ---------------------------------------------------------------- Dockerfiles


@pytest.mark.parametrize("name", ["api", "web"])
def test_final_stage_runs_as_non_root(name: str) -> None:
    final = _last_stage(_dockerfile(_services()[name]))
    users = [ins.split(None, 1)[1] for ins in final if ins.upper().startswith("USER ")]
    assert users, f"{name}: the final stage sets no USER"
    uid = users[-1].split(":")[0]
    assert uid.isdigit(), f"{name}: USER must be a numeric uid so this test can check it"
    assert int(uid) != 0, f"{name}: the final stage ends as root"
    # Compose runs the same user as the image.
    assert str(_services()[name]["user"]) == users[-1]


@pytest.mark.parametrize("name", ["api", "web"])
def test_final_stage_has_a_healthcheck(name: str) -> None:
    final = _last_stage(_dockerfile(_services()[name]))
    assert any(ins.upper().startswith("HEALTHCHECK ") for ins in final)


@pytest.mark.parametrize("name", ["api", "web"])
def test_dockerfiles_download_nothing_with_add(name: str) -> None:
    for instruction in _instructions(_dockerfile(_services()[name])):
        assert not instruction.upper().startswith("ADD "), instruction


def test_api_image_installs_from_the_lock_without_dev_tools() -> None:
    instructions = _instructions(_dockerfile(_services()["api"]))
    syncs = [ins for ins in instructions if "uv sync" in ins]
    assert syncs
    assert all("--locked" in ins and "--no-dev" in ins for ins in syncs)
    final = _last_stage(_dockerfile(_services()["api"]))
    assert not any("uv" in ins.split() for ins in final if ins.upper().startswith("RUN "))
    assert not any(ins.upper().startswith("COPY --FROM=UV") for ins in final)


def test_web_image_installs_from_the_lock_without_scripts() -> None:
    instructions = _instructions(_dockerfile(_services()["web"]))
    assert any(ins.startswith("RUN npm ci --ignore-scripts") for ins in instructions)
    assert not any(re.match(r"RUN npm (install|i)\b", ins) for ins in instructions)
    final = _last_stage(_dockerfile(_services()["web"]))
    assert "COPY docker/nginx.conf /etc/nginx/nginx.conf" in final


BUSYBOX_FLOOR = "1.37.0-r35"
BUSYBOX_PACKAGES = ("busybox", "busybox-binsh", "ssl_client")


def test_web_image_upgrades_only_the_busybox_packages_with_a_version_floor() -> None:
    # CVE-2026-124747, -140044 and -38754 (compose CI run 50886122308), all fixed by 1.37.0-r35.
    final = _last_stage(_dockerfile(_services()["web"]))
    apk = [ins for ins in final if ins.startswith("RUN apk")]
    assert apk == [
        "RUN apk add --no-cache --upgrade "
        + " ".join(f"'{name}>={BUSYBOX_FLOOR}'" for name in BUSYBOX_PACKAGES)
    ]
    # The upgrade runs as root before the final non-root USER.
    users = [i for i, ins in enumerate(final) if ins.startswith("USER ")]
    assert final.index(apk[0]) < users[-1]


def test_dockerignore_is_an_allow_list() -> None:
    lines = [
        line.strip()
        for line in DOCKERIGNORE.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    assert lines[0] == "*"
    allowed = {line[1:] for line in lines if line.startswith("!")}
    assert allowed == {
        "pyproject.toml",
        "uv.lock",
        "changetwin/",
        "api/",
        "networks/",
        "docker/nginx.conf",
        "web/",
    }
    assert {"**/.env", "**/.env.*", "web/node_modules"} <= set(lines)
    # Of the lab networks only inventory.json and rules.yaml enter the context (Phase 3 task 9).
    assert {"networks/*/configs", "networks/*/README.md", "networks/README.md"} <= set(lines)
    assert lines.index("networks/*/configs") > lines.index("!networks/")


# ---------------------------------------------------------------- nginx.conf


def test_app_responses_carry_the_security_headers() -> None:
    headers = _headers(_block(*SERVER))
    assert headers == {
        "Content-Security-Policy": [APP_CSP],
        **{name: [value] for name, value in COMMON_HEADERS.items()},
    }


def test_app_csp_is_strict() -> None:
    directives = dict(part.strip().split(" ", 1) for part in APP_CSP.split(";"))
    assert directives["default-src"] == "'self'"
    assert directives["frame-ancestors"] == "'none'"
    for value in directives.values():
        assert "unsafe" not in value
        assert "*" not in value
        assert "data:" not in value
        assert "http" not in value


def test_api_responses_carry_the_api_header_set() -> None:
    location = (*SERVER, "location /api/")
    headers = _headers(_block(*location))
    assert headers == {
        "Content-Security-Policy": [API_CSP],
        **{name: [value] for name, value in COMMON_HEADERS.items()},
    }
    hidden = {d.split(None, 1)[1] for d in _block(*location) if d.startswith("proxy_hide_header ")}
    assert hidden == set(headers), "every header nginx adds on /api/ must be hidden from upstream"


def test_api_header_set_matches_the_api_middleware() -> None:
    from api.middleware import SECURITY_HEADERS  # noqa: PLC0415 (keeps the test module light)

    sent = {name.decode().lower(): value.decode() for name, value in SECURITY_HEADERS}
    assert sent["content-security-policy"] == API_CSP
    for name, value in COMMON_HEADERS.items():
        assert sent[name.lower()] == value


def test_no_other_location_overrides_the_inherited_headers() -> None:
    # add_header in a location drops every add_header inherited from the server block.
    for blocks, directive in _nginx_directives():
        if directive.startswith("add_header "):
            assert blocks in {SERVER, (*SERVER, "location /api/")}, (blocks, directive)


def test_no_unsafe_csp_sources_anywhere() -> None:
    for _, directive in _nginx_directives():
        assert "unsafe-inline" not in directive
        assert "unsafe-eval" not in directive


def test_nginx_hides_versions_and_listings() -> None:
    http = _block("http")
    assert "server_tokens off" in http
    assert "autoindex off" in http
    assert not any(d.startswith("autoindex on") for _, d in _nginx_directives())


def test_body_size_limits() -> None:
    assert f"client_max_body_size {APP_BODY_LIMIT}" in _block("http")
    assert f"client_max_body_size {UPLOAD_BODY_LIMIT}" in _block(*SERVER, "location /api/")
    sizes = [d for _, d in _nginx_directives() if d.startswith("client_max_body_size")]
    assert len(sizes) == 2  # noqa: PLR2004 (the app default and the /api/ upload bound)


def test_nginx_listens_unprivileged_and_proxies_to_the_api() -> None:
    server = _block(*SERVER)
    assert "listen 8080 default_server" in server
    api = _block(*SERVER, "location /api/")
    assert "proxy_pass http://api:8000" in api
    assert "proxy_set_header Host api" in api
    assert "pid /tmp/nginx.pid" in _block()
    temp_paths = [d for d in _block("http") if d.split()[0].endswith("_temp_path")]
    assert temp_paths
    assert all(d.split()[1].startswith("/tmp/") for d in temp_paths)  # noqa: S108 (tmpfs)


def test_static_files_accept_only_get_and_dot_files_are_hidden() -> None:
    assert _block(*SERVER, "location /", "limit_except GET") == ["deny all"]
    assert _block(*SERVER, r"location ~ /\.") == ["return 404"]


# ---------------------------------------------------------------- compose workflow


def test_compose_workflow_is_pinned_and_read_only() -> None:
    text = COMPOSE_WORKFLOW.read_text(encoding="utf-8")
    workflow = yaml.safe_load(text)
    assert workflow["permissions"] == {"contents": "read"}
    # PyYAML reads the key `on` as the boolean True (YAML 1.1).
    triggers = workflow.get("on", workflow.get(True))
    assert set(triggers) == {"pull_request", "push", "workflow_dispatch"}
    uses = re.findall(r"^\s*-?\s*uses:\s*(\S+)", text, flags=re.MULTILINE)
    assert uses
    for action in uses:
        assert PINNED_ACTION.match(action), f"action not pinned to a full SHA: {action}"
    for job in workflow["jobs"].values():
        assert "permissions" not in job or job["permissions"] == {"contents": "read"}


def test_compose_workflow_checks_the_same_headers_as_nginx() -> None:
    workflow = yaml.safe_load(COMPOSE_WORKFLOW.read_text(encoding="utf-8"))
    assert workflow["env"]["EXPECTED_CSP"] == APP_CSP
    text = COMPOSE_WORKFLOW.read_text(encoding="utf-8")
    for name, value in COMMON_HEADERS.items():
        assert f'check "{name}" "{value}"' in text
    assert "docker compose up --detach --wait" in text
    assert "docker compose down --volumes" in text
    assert "--ignorefile .trivyignore.yaml" in text
    assert "--severity HIGH,CRITICAL --exit-code 1" in text
