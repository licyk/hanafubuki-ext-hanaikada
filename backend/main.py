"""Own one embedded application and reconcile its roots from public host events."""

from __future__ import annotations

import secrets
import threading
from pathlib import Path
from urllib.parse import quote

from hanafubuki_extension import INVALID_PARAMS, REQUEST_FAILED, Handler, RpcError, run_guest
from hanaikada import HanaikadaServer, ImageRoot
from roots import image_roots, tracked_types

RECONCILE_INTERVAL = 30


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
    # A scoped, unfiltered search shows the actual indexed images across every root
    # of this instance, instead of Browse's combined list of folders.
    return f"/?scope={quote(instance_id, safe='')}#/search?token={quote(token, safe='')}"


class Gallery(Handler):
    def __init__(self) -> None:
        self.server: HanaikadaServer | None = None
        self.service_id: str | None = None
        self.token: str | None = None
        self.roots: tuple[ImageRoot, ...] = ()
        self.overrides: dict = {}
        self.lock = threading.Lock()
        self.pending = threading.Event()
        self.stopping = threading.Event()
        self.ready = threading.Event()
        self.worker: threading.Thread | None = None

    def activate(self, host, state=None):
        host.events_subscribe({"topics": ["instance", "settings"]})
        data_dir = Path(host.storage_path()["path"]) / "gallery"
        self.pending.set()
        self.worker = threading.Thread(
            target=self._run, args=(host, data_dir), name="hanaikada-sync", daemon=True
        )
        self.worker.start()

    def notification(self, host, method, params):
        if method == "event" and params.get("topic") in ("instance", "settings"):
            self.pending.set()

    def _run(self, host, data_dir: Path):
        last_error = None
        while not self.stopping.is_set():
            self.pending.wait(RECONCILE_INTERVAL)
            self.pending.clear()
            if self.stopping.is_set():
                break
            try:
                self.reconcile(host, data_dir)
                last_error = None
            except Exception as error:  # noqa: BLE001 - a later snapshot retries any transient failure
                # The last good roots remain on a transient host or I/O error. Do not log URLs
                # or returned provider data; they may contain the access credential.
                kind = type(error).__name__
                if kind != last_error:
                    host.log("warn", f"Hanaikada synchronization failed ({kind}); retrying")
                    last_error = kind

    def reconcile(self, host, data_dir: Path):
        values = host.settings_get()["values"]
        enabled_types = tracked_types(values)
        desired = (
            image_roots(host.instances_list()["instances"], self.roots, enabled_types)
            if enabled_types
            else ()
        )
        overrides = settings_overrides(values)
        server = self.server
        if server is None or not server.running:
            if server is not None:
                self._close_service(host)
            token = secrets.token_urlsafe(32)
            server = HanaikadaServer(
                data_dir=data_dir,
                image_roots=desired,
                lock_image_roots=True,
                combined_view=True,
                host="127.0.0.1",
                port=0,
                access_token=token,
                settings=overrides,
            )
            try:
                server.start(timeout=15)
                if self.stopping.is_set():
                    server.stop()
                    return
                service_id = host.webview_register_service(server.port)
            except BaseException:
                server.stop()
                raise
            with self.lock:
                stopped = self.stopping.is_set()
                if not stopped:
                    self.server, self.service_id, self.token = server, service_id, token
                    self.roots, self.overrides = desired, overrides
                    self.ready.set()
            if stopped:
                try:
                    host.webview_unregister_service(service_id)
                finally:
                    server.stop()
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

    def frame_call(self, host, frame, method, params, context):
        if frame != "gallery" or method != "open":
            raise RpcError(INVALID_PARAMS, "Unknown Hanaikada frame request")
        self.pending.set()
        self.ready.wait(12)
        with self.lock:
            if (
                self.stopping.is_set()
                or self.server is None
                or not self.server.running
                or self.service_id is None
                or self.token is None
            ):
                raise RpcError(REQUEST_FAILED, "The image library is starting. Retry in a moment.")
            # This context is supplied by the mounted host page, not by a caller argument.
            return {
                "serviceId": self.service_id,
                "relativePath": gallery_path(self.token, context.get("instanceId")),
            }

    def _close_service(self, host):
        with self.lock:
            server, service_id = self.server, self.service_id
            self.server = self.service_id = self.token = None
            self.ready.clear()
        try:
            if service_id is not None:
                host.webview_unregister_service(service_id)
        finally:
            if server is not None:
                server.stop()

    def deactivate(self, host):
        self.shutdown(host)

    def shutdown(self, host):
        self.stopping.set()
        self.pending.set()
        if self.worker is not None:
            self.worker.join(20)
            self.worker = None
        self._close_service(host)


if __name__ == "__main__":
    run_guest(Gallery())
