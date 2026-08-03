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
    return str(getattr(settings, "BOT_DOCKER_CONTAINER", "bitz-bot-1") or "bitz-bot-1")


def docker_socket_path() -> str:
    return str(getattr(settings, "BOT_DOCKER_SOCK", "/var/run/docker.sock") or "/var/run/docker.sock")


def bot_image() -> str:
    return str(getattr(settings, "BOT_DOCKER_IMAGE", "bitz-bot:local") or "bitz-bot:local")


def bot_network() -> str:
    return str(getattr(settings, "BOT_DOCKER_NETWORK", "bitz_default") or "bitz_default")


def _request(method: str, path: str, body: dict | None = None) -> tuple[int, dict | list | str]:
    if not docker_control_enabled():
        raise BotDockerError(_("Bot docker control is disabled"))
    conn = _UnixHTTPConnection(docker_socket_path())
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


def status() -> BotContainerStatus:
    name = bot_container_name()
    try:
        code, data = _request("GET", f"/containers/{name}/json")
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
    """Create the bot container from BITZ_BOT_IMAGE when it does not exist yet."""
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
            "com.docker.compose.project": "bitz",
            "com.docker.compose.service": "bot",
            "bitz.managed": "true",
        },
    }
    code, data = _request("POST", f"/containers/create?name={name}", body)
    if code in {201, 204}:
        return
    if code == 409:
        return
    detail = data
    if isinstance(data, dict) and "No such image" in str(data):
        detail = (
            f"{data} — set BITZ_BOT_IMAGE on the backend (deploy/images.env) "
            f"and recreate backend, or: docker pull {image}"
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


def ensure_bot_container() -> BotContainerStatus:
    st = status()
    if st.exists:
        return st
    _create_bot_container()
    return status()


def start_bot() -> BotContainerStatus:
    name = bot_container_name()
    if bot_env_stale():
        # Recreate so .env PUBLIC_ORIGIN / INTERNAL_SERVICE_TOKEN actually apply.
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
