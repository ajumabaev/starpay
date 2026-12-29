"""Minimal Docker bot control via unix socket (MVP)."""

from __future__ import annotations

import http.client
import json
import os
import socket
from dataclasses import dataclass

from django.conf import settings
from django.utils.translation import gettext as _


class BotDockerError(RuntimeError):
    pass


@dataclass(frozen=True)
class BotContainerStatus:
    available: bool
    running: bool
    exists: bool
    container: str
    detail: str = ""


class _UnixHTTPConnection(http.client.HTTPConnection):
    def __init__(self, sock_path: str, timeout: float = 10.0) -> None:
        super().__init__("localhost", timeout=timeout)
        self._sock_path = sock_path

    def connect(self) -> None:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(self.timeout)
        sock.connect(self._sock_path)
        self.sock = sock


def docker_control_enabled() -> bool:
    return bool(getattr(settings, "BOT_DOCKER_CONTROL", False))


def bot_container_name() -> str:
    return str(getattr(settings, "BOT_DOCKER_CONTAINER", "starpay-bot-1") or "starpay-bot-1")


def docker_socket_path() -> str:
    return str(getattr(settings, "BOT_DOCKER_SOCK", "/var/run/docker.sock") or "/var/run/docker.sock")


def bot_image() -> str:
    """Resolve bot image: env → existing local tag → any pulled starpay-bot on the host."""
    configured = str(
        os.environ.get("STARPAY_BOT_IMAGE")
        or getattr(settings, "BOT_DOCKER_IMAGE", "")
        or ""
    ).strip()

    if configured and configured != "starpay-bot:local":
        if _image_exists(configured):
            return configured
        discovered = _discover_bot_image()
        return discovered or configured

    for candidate in ("starpay-bot:local", "bitz-bot:local"):
        if _image_exists(candidate):
            return candidate

    discovered = _discover_bot_image()
    return discovered or configured or "starpay-bot:local"


def bot_network() -> str:
    """Compose network shared with backend so DNS name ``backend`` resolves."""
    configured = str(
        os.environ.get("BOT_DOCKER_NETWORK")
        or getattr(settings, "BOT_DOCKER_NETWORK", "")
        or ""
    ).strip()
    # Legacy hard-coded defaults from older project names — never prefer over discovery.
    if configured in {"bitz_default", "bitz", "pay-star_default", "pay-star", "starpay_default", "starpay"}:
        configured = ""
    discovered = _discover_app_network()
    if discovered:
        return discovered
    return configured or "starpay_default"


def _self_container_id() -> str:
    """Short/full container id of this process when running inside Docker."""
    host = (os.environ.get("HOSTNAME") or "").strip()
    if host:
        return host
    try:
        with open("/etc/hostname", encoding="utf-8") as fh:
            return fh.read().strip()
    except OSError:
        return ""


# Shared ops network: hostname ``backend`` here is storebox, not StarPay.
_SKIP_BOT_NETWORKS = frozenset({"web-proxy", "admin_net"})


def _network_aliases(meta: object) -> list[str]:
    if not isinstance(meta, dict):
        return []
    return [
        str(item)
        for item in list(meta.get("Aliases") or []) + list(meta.get("DNSNames") or [])
        if item
    ]


def _networks_have_dns_names(networks: dict) -> bool:
    """Docker list API leaves Aliases/DNSNames null; inspect fills them in."""
    for meta in (networks or {}).values():
        if _network_aliases(meta):
            return True
    return False


def _inspect_container_networks(cid: str) -> dict:
    if not cid:
        return {}
    try:
        code, data = _request("GET", f"/containers/{cid}/json")
    except Exception:  # noqa: BLE001
        return {}
    if code != 200 or not isinstance(data, dict):
        return {}
    networks = ((data.get("NetworkSettings") or {}).get("Networks")) or {}
    return networks if isinstance(networks, dict) else {}


def _bot_network_candidates(networks: dict) -> list[str]:
    """Prefer the compose network where StarPay backend answers as ``backend``."""
    aliased: list[str] = []
    defaults: list[str] = []
    rest: list[str] = []
    for raw_name, meta in (networks or {}).items():
        name = str(raw_name or "")
        if not name or name in _SKIP_BOT_NETWORKS:
            continue
        if "backend" in _network_aliases(meta):
            aliased.append(name)
        elif name.endswith("_default"):
            defaults.append(name)
        else:
            rest.append(name)
    return aliased + defaults + rest


def _discover_app_network() -> str | None:
    """Network of the running backend (so bot can resolve ``backend``).

    Prefer this container's own network when we are the backend; otherwise any
    compose ``backend`` service (starpay, legacy pay-star, …).
    Skip ``admin_net``: that bridge is shared with storebox, whose ``backend``
    alias would steal bot-config requests and return 404.
    """
    try:
        code, data = _request("GET", "/containers/json")
    except Exception:  # noqa: BLE001
        return None
    if code != 200 or not isinstance(data, list):
        return None

    self_id = _self_container_id()
    self_networks: list[str] = []
    backend_networks: list[str] = []

    for c in data:
        if not isinstance(c, dict):
            continue
        names = " ".join(c.get("Names") or [])
        labels = c.get("Labels") or {}
        cid = str(c.get("Id") or "")
        networks = ((c.get("NetworkSettings") or {}).get("Networks")) or {}
        if not isinstance(networks, dict):
            networks = {}

        is_self = bool(self_id) and (
            cid.startswith(self_id) or self_id.startswith(cid[:12]) or self_id in names
        )
        compose_project = str(labels.get("com.docker.compose.project") or "")
        starpay_stack = (
            "starpay" in names
            or "pay-star" in names
            or "bitz" in names
            or compose_project in {"starpay", "pay-star", "bitz"}
        )
        is_backend = starpay_stack and (
            labels.get("com.docker.compose.service") == "backend" or "backend" in names
        )
        if not (is_self or is_backend):
            continue

        # /containers/json omits aliases, so the ``backend`` preference never fired.
        if not _networks_have_dns_names(networks):
            inspected = _inspect_container_networks(cid)
            if inspected:
                networks = inspected
        net_names = _bot_network_candidates(networks)

        if is_self:
            self_networks.extend(net_names)
        if is_backend:
            backend_networks.extend(net_names)

    # Prefer this backend's network, then any discovered backend network.
    for net_name in self_networks + backend_networks:
        if net_name:
            return net_name
    return None


def _container_network_names(name: str) -> set[str]:
    code, data = _request("GET", f"/containers/{name}/json")
    if code != 200 or not isinstance(data, dict):
        return set()
    networks = ((data.get("NetworkSettings") or {}).get("Networks")) or {}
    return {str(n) for n in networks if n}


def _request(
    method: str,
    path: str,
    body: dict | None = None,
    *,
    timeout: float = 10.0,
) -> tuple[int, dict | list | str]:
    if not docker_control_enabled():
        raise BotDockerError(_("Bot docker control is disabled"))
    # Keep status/dashboard probes short so a hung docker.sock cannot pin gunicorn threads
    # (admin + Mini App API share the same workers).
    conn = _UnixHTTPConnection(docker_socket_path(), timeout=max(0.2, float(timeout)))
    payload = None
    headers = {"Content-Type": "application/json"}
    if body is not None:
        payload = json.dumps(body).encode()
    try:
        conn.request(method, path, body=payload, headers=headers)
        resp = conn.getresponse()
        raw = resp.read().decode() or "{}"
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            data = raw
        return resp.status, data
    finally:
        conn.close()


def _image_exists(ref: str) -> bool:
    from urllib.parse import quote

    if not ref:
        return False
    try:
        code, _ = _request("GET", f"/images/{quote(ref, safe='')}/json")
    except Exception:  # noqa: BLE001
        return False
    return code == 200


def _discover_bot_image() -> str | None:
    """Pick the newest local image whose tag contains starpay-bot (or legacy bitz-bot)."""
    try:
        code, data = _request("GET", "/images/json")
    except Exception:  # noqa: BLE001
        return None
    if code != 200 or not isinstance(data, list):
        return None
    candidates: list[tuple[int, int, str]] = []
    for img in data:
        if not isinstance(img, dict):
            continue
        created = int(img.get("Created") or 0)
        for tag in img.get("RepoTags") or []:
            if not isinstance(tag, str):
                continue
            if "starpay-bot" in tag:
                family = "starpay"
            elif "bitz-bot" in tag:
                family = "legacy"
            else:
                continue
            if tag.endswith(":main"):
                score = 3
            elif tag.startswith("ghcr.io/"):
                score = 2
            elif tag in {"starpay-bot:local", "bitz-bot:local"}:
                score = 1
            else:
                score = 2
            # Prefer renamed starpay tags over legacy bitz tags.
            family_bonus = 10 if family == "starpay" else 0
            candidates.append((family_bonus + score, created, tag))
    if not candidates:
        return None
    candidates.sort(key=lambda row: (row[0], row[1]), reverse=True)
    return candidates[0][2]


def _compose_project_label() -> str:
    net = bot_network()
    if net.endswith("_default"):
        return net[: -len("_default")]
    return net or "starpay"


def status() -> BotContainerStatus:
    name = bot_container_name()
    try:
        code, data = _request("GET", f"/containers/{name}/json", timeout=1.5)
    except Exception as exc:  # noqa: BLE001
        return BotContainerStatus(False, False, False, name, detail=str(exc))
    if code == 404:
        return BotContainerStatus(True, False, False, name, detail="not found")
    if code >= 400:
        return BotContainerStatus(True, False, False, name, detail=str(data))
    state = (data or {}).get("State", {}) if isinstance(data, dict) else {}
    running = bool(state.get("Running"))
    return BotContainerStatus(True, running, True, name, detail=state.get("Status", ""))


def status_label(st: BotContainerStatus | None = None) -> str:
    """Human-readable bot container status for admin UI."""
    st = st or status()
    if not st.available:
        return _("Docker unavailable")
    if st.running:
        return _("Running")
    if st.exists:
        return _("Stopped")
    return _("Not created")


def _create_bot_container() -> None:
    """Create the bot container from STARPAY_BOT_IMAGE when it does not exist yet."""
    name = bot_container_name()
    image = bot_image()
    env = [
        f"ENVIRONMENT={os.environ.get('ENVIRONMENT', 'development')}",
        f"PUBLIC_ORIGIN={getattr(settings, 'PUBLIC_ORIGIN', '')}",
        f"INTERNAL_SERVICE_TOKEN={getattr(settings, 'INTERNAL_SERVICE_TOKEN', '') or ''}",
        "API_INTERNAL_URL=http://backend:8000/api",
    ]
    body = {
        "Image": image,
        "Env": env,
        "HostConfig": {
            "RestartPolicy": {"Name": "on-failure"},
            "Dns": ["8.8.8.8", "1.1.1.1"],
            "NetworkMode": bot_network(),
        },
        "Labels": {
            "com.docker.compose.project": _compose_project_label(),
            "com.docker.compose.service": "bot",
            "starpay.managed": "true",
        },
    }
    code, data = _request("POST", f"/containers/create?name={name}", body)
    if code in {201, 204}:
        return
    if code == 409:
        return
    detail = data
    if isinstance(data, dict) and "No such image" in str(data):
        env_name = (os.environ.get("ENVIRONMENT") or "").strip().lower()
        if env_name in {"development", "dev", "local"}:
            detail = (
                f"{data} — resolved image={image!r}. "
                "Dev: bot is profiled and was not built. Run `npm run build:bot` "
                "(or `npm run up:dev`, which builds the bot image without starting it), "
                "then Start bot again."
            )
        else:
            detail = (
                f"{data} — resolved image={image!r}. "
                "On VPS: source deploy/images.env && docker pull \"$STARPAY_BOT_IMAGE\" "
                "&& docker tag \"$STARPAY_BOT_IMAGE\" starpay-bot:local "
                "then recreate backend with STARPAY_BOT_IMAGE from images.env"
            )
    raise BotDockerError(_("Failed to create bot: %(details)s") % {"details": detail})


def _container_env_map(name: str) -> dict[str, str]:
    code, data = _request("GET", f"/containers/{name}/json")
    if code != 200 or not isinstance(data, dict):
        return {}
    env_list = (data.get("Config") or {}).get("Env") or []
    out: dict[str, str] = {}
    for item in env_list:
        if not isinstance(item, str) or "=" not in item:
            continue
        key, value = item.split("=", 1)
        out[key] = value
    return out


def bot_env_stale() -> bool:
    """True if running container was created with an outdated PUBLIC_ORIGIN / token."""
    name = bot_container_name()
    st = status()
    if not st.exists:
        return False
    env = _container_env_map(name)
    expected_origin = str(getattr(settings, "PUBLIC_ORIGIN", "") or "").rstrip("/")
    expected_token = str(getattr(settings, "INTERNAL_SERVICE_TOKEN", "") or "")
    actual_origin = str(env.get("PUBLIC_ORIGIN", "") or "").rstrip("/")
    actual_token = str(env.get("INTERNAL_SERVICE_TOKEN", "") or "")
    return actual_origin != expected_origin or actual_token != expected_token


def bot_network_stale() -> bool:
    """True when bot is not on the same compose network as backend."""
    name = bot_container_name()
    st = status()
    if not st.exists:
        return False
    expected = bot_network()
    actual = _container_network_names(name)
    return expected not in actual


def ensure_bot_container() -> BotContainerStatus:
    st = status()
    if st.exists:
        return st
    _create_bot_container()
    return status()


def start_bot() -> BotContainerStatus:
    name = bot_container_name()
    if bot_env_stale() or bot_network_stale():
        # Recreate so env / network match the current stack.
        remove_bot()
    ensure_bot_container()
    code, data = _request("POST", f"/containers/{name}/start")
    if code not in {204, 304} and code >= 400:
        raise BotDockerError(_("Failed to start bot: %(details)s") % {"details": data})
    return status()


def stop_bot() -> BotContainerStatus:
    name = bot_container_name()
    st = status()
    if not st.exists:
        return st
    code, data = _request("POST", f"/containers/{name}/stop?t=10")
    if code not in {204, 304} and code >= 400:
        raise BotDockerError(_("Failed to stop bot: %(details)s") % {"details": data})
    return status()


def remove_bot() -> BotContainerStatus:
    """Stop and delete the bot container so it is not left around when disabled."""
    name = bot_container_name()
    st = status()
    if not st.exists:
        return st
    if st.running:
        code, data = _request("POST", f"/containers/{name}/stop?t=10")
        if code not in {204, 304} and code >= 400:
            raise BotDockerError(_("Failed to stop bot: %(details)s") % {"details": data})
    code, data = _request("DELETE", f"/containers/{name}?force=true")
    if code not in {204, 404} and code >= 400:
        raise BotDockerError(_("Failed to remove bot: %(details)s") % {"details": data})
    return status()


def restart_bot() -> BotContainerStatus:
    """Always recreate: Docker restart keeps stale env (old PUBLIC_ORIGIN)."""
    remove_bot()
    return start_bot()
