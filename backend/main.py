"""Own the independent gallery and reconcile its roots from the v2 Host Bridge."""

from __future__ import annotations

import base64
import logging
import mimetypes
import secrets
import signal
import threading
from pathlib import Path
from urllib.parse import quote

from bridge import RECONCILE_INTERVAL, ProtectedApp, project_instances, watch_events
from hanafubuki_sdk import HostClient
from hanaikada import ImageRoot
from media_cookie import EmbeddedGalleryServer
from roots import image_roots, tracked_types

# Trusted Hanafubuki Tauri shell origins allowed to speak the Hanaikada
# postMessage host bridge protocol across the loopback iframe boundary.
HOST_ORIGINS = (
    "http://tauri.localhost",
    "https://tauri.localhost",
    "tauri://localhost",
    "http://localhost:1420",
    "http://127.0.0.1:1420",
)
MAX_IMAGE_TRANSFER_BYTES = 32 * 1024 * 1024


def settings_overrides(values: dict) -> dict:
    return {
        "index": {"watch_interval": int(values.get("watchInterval", 30))},
        "thumbnails": {
            "cache_max_mb": int(values.get("thumbnailCacheMb", 2048)),
            "pregenerate": bool(values.get("pregenerateThumbnails", True)),
        },
        "library": {"delete_to_trash": bool(values.get("deleteToTrash", True))},
    }


def gallery_path(token: str, instance_id: str | None) -> str:
    if instance_id is None:
        return f"/#/browse?root=*&token={quote(token, safe='')}"
    return f"/?scope={quote(instance_id, safe='')}#/search?token={quote(token, safe='')}"


class Gallery(ProtectedApp):
    def __init__(self, host: HostClient | None = None) -> None:
        super().__init__(host)
        self.server: EmbeddedGalleryServer | None = None
        self.token: str | None = None
        self.roots: tuple[ImageRoot, ...] = ()
        self.overrides: dict = {}
        self.lock = threading.Lock()
        self.pending = threading.Event()
        self.stopping = threading.Event()
        self.worker: threading.Thread | None = None
        self.events: threading.Thread | None = None

        @self.route("/entry", "GET")
        def entry(query: dict, _host: HostClient) -> dict:
            scope = query.get("instanceId")
            if set(query) - {"instanceId"} or (
                scope is not None
                and (
                    not scope or len(scope) > 512 or any(ord(char) < 32 or ord(char) == 127 for char in scope)
                )
            ):
                raise ValueError("invalid scope")
            return self.entry(scope)

        @self.route("/reconcile")
        def reconcile(_payload: dict, _host: HostClient) -> dict:
            self.pending.set()
            return {"ok": True}

        @self.route("/image-data")
        def image_data(payload: dict, _host: HostClient) -> dict:
            root_id = payload.get("rootId")
            rel_path = payload.get("path")
            if (
                set(payload) - {"rootId", "path"}
                or not isinstance(root_id, str)
                or not root_id
                or not isinstance(rel_path, str)
                or not rel_path
            ):
                raise ValueError("invalid image request")
            return self.read_image_data(root_id, rel_path)

    def start_worker(self):
        data_dir = Path(self.host.data_dir) / "gallery"
        self.pending.set()
        self.worker = threading.Thread(target=self._run, args=(data_dir,), name="hanaikada-sync", daemon=True)
        self.events = threading.Thread(
            target=watch_events,
            args=(self.host, self.pending, self.stopping),
            name="hanaikada-events",
            daemon=True,
        )
        self.worker.start()
        self.events.start()

    def _run(self, data_dir: Path):
        last_error = None
        try:
            while not self.stopping.is_set():
                self.pending.wait(RECONCILE_INTERVAL)
                self.pending.clear()
                if self.stopping.is_set():
                    break
                try:
                    self.reconcile(data_dir)
                    last_error = None
                except Exception as error:  # noqa: BLE001 - retain last good snapshot and retry
                    kind = type(error).__name__
                    if kind != last_error:
                        logging.getLogger(__name__).warning(
                            "Hanaikada synchronization failed (%s); retrying", kind
                        )
                        last_error = kind
        finally:
            self._close_service()

    def reconcile(self, data_dir: Path):
        values = self.host.get_settings()
        if not isinstance(values, dict):
            raise TypeError("invalid settings")
        enabled_types = tracked_types(values)
        desired = (
            image_roots(project_instances(self.host.instances_list()), self.roots, enabled_types)
            if enabled_types
            else ()
        )
        overrides = settings_overrides(values)
        server = self.server
        if server is None or not server.running:
            if server is not None:
                self._close_service()
            token = secrets.token_urlsafe(32)
            server = EmbeddedGalleryServer(
                data_dir=data_dir,
                image_roots=desired,
                lock_image_roots=True,
                combined_view=True,
                host="127.0.0.1",
                port=0,
                access_token=token,
                settings=overrides,
                host_origins=HOST_ORIGINS,
            )
            try:
                server.start(timeout=15)
                with self.lock:
                    if not self.stopping.is_set():
                        self.server, self.token = server, token
                        self.roots, self.overrides = desired, overrides
                        return
                server.stop()
            except BaseException:
                server.stop()
                raise
            return
        if desired != self.roots:
            server.replace_image_roots(desired)
            self.roots = desired
        if overrides != self.overrides and server.services is not None:
            server.services.settings.update_overrides(overrides)
            if overrides["thumbnails"]["cache_max_mb"] != self.overrides["thumbnails"]["cache_max_mb"]:
                server.services.library.thumbnails.sweep(
                    overrides["thumbnails"]["cache_max_mb"] * 1024 * 1024
                )
            self.overrides = overrides

    def read_image_data(self, root_id: str, rel_path: str) -> dict:
        with self.lock:
            server = self.server
            if self.stopping.is_set() or server is None or not server.running or server.services is None:
                raise RuntimeError("gallery unavailable")
            library = server.services.library
        try:
            target = library.file_path(root_id, rel_path)
        except Exception as exc:
            status = getattr(exc, "http_status", None)
            if status == 404:
                raise FileNotFoundError("image not found") from exc
            if status == 400:
                raise ValueError("invalid image path") from exc
            raise
        size = target.stat().st_size
        if size > MAX_IMAGE_TRANSFER_BYTES:
            raise ValueError("image exceeds transfer limit")
        mime, _ = mimetypes.guess_type(target.name)
        return {
            "name": target.name,
            "mime": mime or "application/octet-stream",
            "base64": base64.b64encode(target.read_bytes()).decode("ascii"),
        }

    def entry(self, scope: str | None) -> dict:
        if not self.stopping.is_set():
            self.pending.set()
        with self.lock:
            if self.stopping.is_set() or self.server is None or not self.server.running or self.token is None:
                return {"ready": False}
            # Unknown or untracked scopes stay scoped (empty), never global.
            return {
                "ready": True,
                "url": self.server.url + gallery_path(self.token, scope),
            }

    def _close_service(self):
        with self.lock:
            server = self.server
            self.server = self.token = None
        if server is not None:
            server.stop()

    def shutdown(self):
        self.stopping.set()
        self.pending.set()
        if self.events is not None:
            self.events.join(5)
            self.events = None
        if self.worker is not None:
            self.worker.join(35)
            if not self.worker.is_alive():
                self.worker = None
        else:
            self._close_service()

    def run(self, port: int | None = None) -> None:
        self.start_worker()
        try:
            super().run(port)
        finally:
            self.shutdown()


def terminate(_signum, _frame):
    raise KeyboardInterrupt


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, terminate)
    try:
        Gallery().run()
    except KeyboardInterrupt:
        pass
