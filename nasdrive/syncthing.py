"""Minimal Syncthing REST client: the local instance over HTTP, the NAS one over SSH + curl."""
from __future__ import annotations

import json
import subprocess
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

DEFAULT_CONFIG_XML = Path.home() / ".local/state/syncthing/config.xml"


class SyncthingError(Exception):
    pass


def _url(base: str, path: str, params: dict | None) -> str:
    query = urllib.parse.urlencode({k: v for k, v in (params or {}).items() if v is not None})
    return f"{base.rstrip('/')}{path}" + (f"?{query}" if query else "")


def _decode(raw: bytes):
    raw = raw.strip()
    if not raw:
        return None
    try:
        return json.loads(raw)
    except ValueError:
        return raw.decode(errors="replace")


class HttpTransport:
    def __init__(self, base: str, api_key: str, timeout: float = 15):
        self.base, self.api_key, self.timeout = base, api_key, timeout

    def request(self, method, path, params=None, body=None, timeout=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(_url(self.base, path, params), data=data, method=method,
                                     headers={"X-API-Key": self.api_key, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout) as resp:
                return _decode(resp.read())
        except urllib.error.HTTPError as e:
            raise SyncthingError(f"{method} {path}: HTTP {e.code} {e.read().decode(errors='replace').strip()}") from e
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            raise SyncthingError(f"Syncthing no responde en {self.base}: {e}") from e


def _curl_quote(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


class SshTransport:
    """Runs curl on the NAS against its loopback-only Syncthing GUI port.

    The API key and body go through curl's config on stdin, so they never show up
    in the NAS process list.
    """

    def __init__(self, host: str, base: str, api_key: str, timeout: float = 30, runner=subprocess.run):
        self.host, self.base, self.api_key, self.timeout, self.run = host, base, api_key, timeout, runner

    def request(self, method, path, params=None, body=None, timeout=None):
        lines = [f"url = {_curl_quote(_url(self.base, path, params))}",
                 f"request = {_curl_quote(method)}",
                 f"header = {_curl_quote('X-API-Key: ' + self.api_key)}",
                 'header = "Content-Type: application/json"',
                 "silent", "show-error", "fail-with-body"]
        if body is not None:
            lines.append(f"data-binary = {_curl_quote(json.dumps(body))}")
        proc = self.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", self.host, "curl", "--config", "-"],
                        input="\n".join(lines) + "\n", capture_output=True, text=True,
                        timeout=timeout or self.timeout)
        if proc.returncode != 0:
            raise SyncthingError(f"NAS {method} {path}: {(proc.stdout + proc.stderr).strip()[-300:]}")
        return _decode(proc.stdout.encode())


class Api:
    def __init__(self, transport):
        self.t = transport

    def get(self, path, _timeout=None, **params):
        return self.t.request("GET", path, params, None, _timeout)

    def post(self, path, body=None, **params):
        return self.t.request("POST", path, params, body)

    def put(self, path, body):
        return self.t.request("PUT", path, None, body)

    def patch(self, path, body):
        return self.t.request("PATCH", path, None, body)

    def my_id(self) -> str:
        return self.get("/rest/system/status")["myID"]


def read_gui(config_xml: Path | str = DEFAULT_CONFIG_XML) -> tuple[str, str]:
    """(base URL, API key) of a Syncthing GUI from its config.xml."""
    gui = ET.parse(config_xml).getroot().find("gui")
    if gui is None or not gui.findtext("apikey"):
        raise SyncthingError(f"No encuentro la clave de la API en {config_xml}")
    scheme = "https" if gui.get("tls") == "true" else "http"
    address = gui.findtext("address") or "127.0.0.1:8384"
    if address.startswith("0.0.0.0"):
        address = "127.0.0.1" + address[len("0.0.0.0"):]
    return f"{scheme}://{address}", gui.findtext("apikey")


def local_api(config_xml: Path | str = DEFAULT_CONFIG_XML) -> Api:
    base, key = read_gui(config_xml)
    return Api(HttpTransport(base, key))
