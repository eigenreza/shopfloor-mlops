"""Sink that writes files into a Unity Catalog volume through the Databricks Files API.

Data is pushed into the workspace from outside (the free workspace limits outbound internet),
so the consumer, the migration and the publish steps all write through this sink.
Credentials come from DATABRICKS_HOST and DATABRICKS_TOKEN (or an OAuth token) in the
environment and are never logged.
"""

from __future__ import annotations

import os
import urllib.parse

import httpx


class VolumeSink:
    def __init__(self, host: str, token: str, volume_path: str, timeout: float = 60):
        if not volume_path.startswith("/Volumes/"):
            raise ValueError("volume_path must start with /Volumes/")
        self.base = host.rstrip("/")
        self.root = volume_path.rstrip("/")
        self.client = httpx.Client(timeout=timeout, headers={"Authorization": f"Bearer {token}"})

    @classmethod
    def from_env(cls) -> VolumeSink:
        return cls(os.environ["DATABRICKS_HOST"], os.environ["DATABRICKS_TOKEN"],
                   os.environ.get("SFM_VOLUME_PATH", "/Volumes/shopfloor/sfm_dev/raw"))

    def _url(self, path: str) -> str:
        full = f"{self.root}/{path.lstrip('/')}"
        return f"{self.base}/api/2.0/fs/files{urllib.parse.quote(full)}"

    def write(self, path: str, data: bytes) -> None:
        r = self.client.put(self._url(path), params={"overwrite": "true"}, content=data,
                            headers={"Content-Type": "application/octet-stream"})
        if r.status_code >= 300:
            raise OSError(f"volume write failed for {path}: HTTP {r.status_code}")

    def read(self, path: str) -> bytes | None:
        r = self.client.get(self._url(path))
        if r.status_code == 404:
            return None
        if r.status_code >= 300:
            raise OSError(f"volume read failed for {path}: HTTP {r.status_code}")
        return r.content

    def list(self, directory: str) -> list[str]:
        full = f"{self.root}/{directory.strip('/')}"
        url = f"{self.base}/api/2.0/fs/directories{urllib.parse.quote(full)}"
        out, token = [], None
        while True:
            r = self.client.get(url, params={"page_token": token} if token else None)
            if r.status_code == 404:
                return []
            r.raise_for_status()
            body = r.json()
            out += [e["path"][len(self.root) + 1:] for e in body.get("contents", [])]
            token = body.get("next_page_token")
            if not token:
                return out
