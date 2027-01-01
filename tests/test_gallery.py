"""Exercise the official embedded gallery over authenticated v2 SDK HTTP."""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from bridge import project_instances, watch_events
from hanafubuki_sdk import HostClient
from main import Gallery, gallery_path
from PIL import Image
from roots import LAYOUTS, image_roots, root_id, tracked_types
from websockets.sync.server import serve


def instance(key, path, kind="builtin:comfyui", *, ready=True, available=True):
    return {
        "instance": {"id": key, "name": f"Instance {key}", "componentPaths": {"core": {"path": str(path)}}},
        "install": {
            "type": kind,
            "instanceId": key,
            "instanceIdentity": f"identity-{key}",
            "lifecycle": {"state": "ready" if ready else "installing"},
        },
        "availability": {"state": "available" if available else "unavailable"},
    }


def test_projection(tmp_path):
    root = tmp_path / "core"
    root.mkdir()
    snapshots = [
        instance("a", root, "builtin:sd-webui"),
        instance("b", root, "builtin:comfyui"),
        instance("c", root, "builtin:invokeai"),
        instance("unsupported", root, "builtin:fooocus"),
        instance("working", root, ready=False),
        instance("disabled", root, available=False),
    ]
    snapshots[0]["instance"]["envVars"] = {"TOKEN": "not part of projection"}
    rows = project_instances(snapshots)
    assert "envVars" not in rows[0]
    values = image_roots(rows)
    assert {r.group for r in values} == {"a", "b", "c"}
    assert {r.layout for r in values} == set(LAYOUTS.values())
    assert len({r.id for r in values}) == 3
    assert image_roots([rows[0]])[0].id == root_id("a")
    missing = {**rows[0], "components": {}}
    assert image_roots([missing], values)[0].id == root_id("a")
    assert image_roots([], values) == ()
    assert tracked_types({}) == frozenset(LAYOUTS)
    assert tracked_types({"autoTrack": False}) == frozenset()
    assert {r.group for r in image_roots(rows, values, tracked_types({"trackComfyui": False}))} == {"a", "c"}
    with pytest.raises((KeyError, ValueError)):
        project_instances([{"instance": {}}])


def test_external_webui_outputs_have_stable_group_and_do_not_override_core(tmp_path):
    core, outside = tmp_path / "core", tmp_path / "external"
    core.mkdir()
    outside.mkdir()
    config = core / "config.json"
    config.write_text(
        json.dumps({"outdir_samples": str(outside), "outdir_save": str(outside)}), encoding="utf-8"
    )
    row = project_instances([instance("a", core, "builtin:sd-webui")])[0]
    roots = image_roots([row])
    assert len(roots) == 2
    assert {r.group for r in roots} == {"a"}
    assert {Path(r.path) for r in roots} == {core, outside}
    config.write_text("{temporarily", encoding="utf-8")
    assert image_roots([row], roots) == roots
    config.write_text(json.dumps({"outdir_samples": "outputs"}), encoding="utf-8")
    assert len(image_roots([row], roots)) == 1


class MockBridge:
    def __init__(self, path):
        self.rows = []
        self.values = {}
        self.fail_list = False
        self.token = "local-test-token"
        self.path = path
        bridge = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                assert self.path == "/v1/call"
                assert self.headers["Authorization"] == f"Bearer {bridge.token}"
                assert request["extensionId"] == "io.github.licyk.hanaikada"
                if request["method"] == "extensions.settings.get":
                    result = bridge.values
                elif request["method"] == "instances.list" and not bridge.fail_list:
                    result = bridge.rows
                else:
                    self.send_error(503)
                    return
                raw = json.dumps({"result": result}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *_):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.host = HostClient(
            "io.github.licyk.hanaikada",
            0,
            str(path),
            f"http://127.0.0.1:{self.server.server_port}",
            self.token,
        )

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(3)


def eventually(fn, timeout=12):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if fn():
            return
        time.sleep(0.03)
    assert fn()


def test_backend_reconciles_instances_and_opens_real_gallery(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    for core in (a, b):
        (core / "output").mkdir(parents=True)
        Image.new("RGB", (4, 4)).save(core / "output" / "sample.png")
    mock = MockBridge(tmp_path / "data")
    mock.rows = [instance("a", a), instance("b", b)]
    guest = Gallery(mock.host)
    server = guest.create_server()
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    guest.start_worker()
    try:
        with httpx.Client(base_url=f"http://127.0.0.1:{server.server_port}", trust_env=False) as bridge:
            assert bridge.get("/health").status_code == 200
            assert bridge.get("/entry").status_code == 403
            assert bridge.post("/reconcile").status_code == 403
            bridge.headers["Authorization"] = f"Bearer {mock.token}"
            assert bridge.get("/entry?instanceId=").status_code == 400
            assert bridge.get("/entry?instanceId=a&instanceId=b").status_code == 400
            assert bridge.get("/entry?unexpected=a").status_code == 400
            eventually(lambda: bridge.get("/entry").json()["ready"])
            response = bridge.get("/entry", params={"instanceId": "a"})
            assert response.headers["Cache-Control"] == "no-store"
            parsed = urlsplit(response.json()["url"])
            assert parsed.hostname == "127.0.0.1"
            assert parse_qs(parsed.query) == {"scope": ["a"]}
            assert parsed.fragment.split("?", 1)[0] == "/search"
            token = parse_qs(parsed.fragment.split("?", 1)[1])["token"][0]
            assert token != mock.token
            assert parsed.path.startswith("/embed-")
            base = f"http://127.0.0.1:{parsed.port}{parsed.path}"
            with httpx.Client(base_url=base, trust_env=False) as client:
                assert client.get("/api/v1/library/roots").status_code == 401
                client.headers["Authorization"] = f"Bearer {token}"
                assert len(client.get("/api/v1/library/roots").json()) == 2
                # Cross-site iframe JSON remains bearer authenticated; the
                # dedicated media cookie is only created for that same-origin
                # request. Simulate Chromium's subsequent cookie-only image
                # requests here (httpx doesn't send Secure cookies on HTTP).
                media_path = f"/api/v1/library/roots/{root_id('a')}/thumbnail"
                media_params = {"path": "output/sample.png", "size": 64}
                cross = client.get("/api/v1/library/roots", headers={"Sec-Fetch-Site": "cross-site"})
                assert "set-cookie" not in cross.headers
                authorized = client.get("/api/v1/library/roots", headers={"Sec-Fetch-Site": "same-origin"})
                cookie = authorized.headers["Set-Cookie"]
                assert all(flag in cookie for flag in ("HttpOnly", "Secure", "SameSite=None", "Partitioned"))
                assert f"Path={parsed.path}api/v1/" in cookie
                cookie_pair = cookie.split(";", 1)[0]
                assert token not in cookie_pair and mock.token not in cookie_pair
                with httpx.Client(base_url=base, trust_env=False) as media:
                    assert media.get(media_path, params=media_params).status_code == 401
                    assert (
                        media.get(
                            media_path,
                            params=media_params,
                            headers={
                                "Cookie": cookie_pair,
                                "Sec-Fetch-Site": "cross-site",
                            },
                        ).status_code
                        == 401
                    )
                    same = {"Cookie": cookie_pair, "Sec-Fetch-Site": "same-origin"}
                    response = media.get(media_path, params=media_params, headers=same)
                    assert response.status_code == 200 and response.headers["Content-Type"].startswith(
                        "image/"
                    )
                    assert response.headers["Cache-Control"] == "private, no-store"
                    file_path = f"/api/v1/library/roots/{root_id('a')}/file"
                    original = media.get(file_path, params={"path": "output/sample.png"}, headers=same)
                    assert (
                        original.status_code == 200
                        and original.content == (a / "output" / "sample.png").read_bytes()
                    )
                    assert media.get("/api/v1/library/roots", headers=same).status_code == 401
                    assert media.post("/api/v1/library/thumbnails/clear", headers=same).status_code == 401
                    assert (
                        media.get(
                            media_path, params=media_params, headers={**same, "Authorization": "Bearer wrong"}
                        ).status_code
                        == 401
                    )
                    assert (
                        media.get(
                            media_path,
                            params=media_params,
                            headers={**same, "Origin": "http://localhost:1234"},
                        ).status_code
                        == 401
                    )
                    malformed = {
                        "Cookie": cookie_pair.split("=", 1)[0] + "=wrong",
                        "Sec-Fetch-Site": "same-origin",
                    }
                    assert media.get(media_path, params=media_params, headers=malformed).status_code == 401
                assert client.get("/api/v1/library/roots", params={"group": "a"}).json()[0]["group"] == "a"
                meta = client.get("/api/v1/app/meta").json()
                assert "http://tauri.localhost" in meta["host_origins"]
                assert "tauri://localhost" in meta["host_origins"]
                img_resp = bridge.post(
                    "/image-data",
                    json={"rootId": root_id("a"), "path": "output/sample.png"},
                )
                assert img_resp.status_code == 200
                img_body = img_resp.json()
                assert img_body["name"] == "sample.png"
                assert img_body["mime"] == "image/png"
                import base64

                assert base64.b64decode(img_body["base64"]) == (a / "output" / "sample.png").read_bytes()
                assert bridge.post(
                    "/image-data",
                    json={"rootId": root_id("a"), "path": "../../outside.png"},
                ).status_code in (400, 404)
                assert (
                    bridge.post(
                        "/image-data",
                        json={"rootId": root_id("a"), "path": "output/missing.png"},
                    ).status_code
                    == 404
                )
                assert bridge.post("/image-data", json={"rootId": root_id("a")}).status_code == 400
                home = urlsplit(bridge.get("/entry").json()["url"])
                assert not home.query and home.fragment.startswith("/browse?root=*")
                assert home.port == parsed.port
                assert guest.server.services.index.wait_idle(10)
                assert client.post("/api/v1/search", params={"group": "a"}, json={}).json()["total"] == 1

                # Recovery from a temporary failed snapshot never removes roots.
                mock.fail_list = True
                mock.rows = [instance("b", b)]
                assert bridge.post("/reconcile").json() == {"ok": True}
                time.sleep(0.2)
                assert len(client.get("/api/v1/library/roots").json()) == 2
                mock.fail_list = False
                # A native host mutation without a Bridge event still reconciles.
                eventually(lambda: len(client.get("/api/v1/library/roots").json()) == 1)
                assert client.get("/api/v1/library/roots", params={"group": "a"}).json() == []
                assert client.post("/api/v1/search", params={"group": "a"}, json={}).json()["total"] == 0
                assert (a / "output" / "sample.png").exists()
                mock.values = {"watchInterval": 5, "deleteToTrash": False}
                bridge.post("/reconcile")
                eventually(lambda: client.get("/api/v1/settings").json()["index"]["watch_interval"] == 5)
                assert client.get("/api/v1/settings").json()["library"]["delete_to_trash"] is False
                mock.values["trackComfyui"] = False
                bridge.post("/reconcile")
                eventually(lambda: client.get("/api/v1/library/roots").json() == [])
                assert (b / "output" / "sample.png").exists()
                mock.values["trackComfyui"] = True
                bridge.post("/reconcile")
                eventually(lambda: len(client.get("/api/v1/library/roots").json()) == 1)
                mock.values["autoTrack"] = False
                mock.fail_list = True
                bridge.post("/reconcile")
                eventually(lambda: client.get("/api/v1/library/roots").json() == [])
                scoped = urlsplit(bridge.get("/entry", params={"instanceId": "b"}).json()["url"])
                assert parse_qs(scoped.query) == {"scope": ["b"]}
                assert client.get("/api/v1/library/roots", params={"group": "b"}).json() == []
                assert (b / "output" / "sample.png").exists()
    finally:
        server.shutdown()
        server.server_close()
        worker.join(3)
        guest.shutdown()
        guest.shutdown()
        mock.close()
    assert guest.server is None


def test_bridge_websocket_events_wake_tracking_without_token_in_url(tmp_path):
    pending, stopping, connected, emit = (threading.Event() for _ in range(4))

    def event_handler(socket):
        assert socket.request.path == "/v1/events"
        assert socket.request.headers["Authorization"] == "Bearer test"
        connected.set()
        if emit.wait(5):
            socket.send(json.dumps({"topic": "settings", "source": "other", "payload": {}}))
            time.sleep(0.1)
            assert not pending.is_set()
            socket.send(json.dumps({"topic": "instance", "source": "host", "payload": {}}))
            time.sleep(0.1)

    with serve(event_handler, "127.0.0.1", 0) as server:
        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()
        port = server.socket.getsockname()[1]
        host = HostClient("test", 0, str(tmp_path), f"http://127.0.0.1:{port}", "test")
        worker = threading.Thread(target=watch_events, args=(host, pending, stopping), daemon=True)
        worker.start()
        try:
            assert connected.wait(5)
            assert pending.wait(5)
            pending.clear()
            emit.set()
            assert pending.wait(5)
        finally:
            stopping.set()
            worker.join(5)
            server.shutdown()
            server_thread.join(3)


def test_fragment_encoding():
    assert gallery_path("a+b", "instance:1") == "/?scope=instance%3A1#/search?token=a%2Bb"
    special = "中文 +&#%"
    parsed = urlsplit(gallery_path(special, special))
    assert parse_qs(parsed.query) == {"scope": [special]}
    assert parse_qs(parsed.fragment.split("?", 1)[1]) == {"token": [special]}
    assert gallery_path("abc", None) == "/#/browse?root=*&token=abc"
