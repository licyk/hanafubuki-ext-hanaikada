"""Test the real embedded server through the extension's public host contract."""

from __future__ import annotations

import json
import time
import tomllib
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from main import Gallery, gallery_path
from package import ROOT, build
from PIL import Image
from release import ensure_newer, verify_assets
from roots import LAYOUTS, image_roots, root_id, tracked_types


def instance(key, path, kind="builtin:comfyui", *, ready=True, available=True):
    return {
        "id": key,
        "type": kind,
        "name": f"Instance {key}",
        "components": {"core": {"path": str(path)}},
        "lifecycle": {"state": "ready" if ready else "installing"},
        "availability": {"state": "available" if available else "unavailable"},
    }


def test_projection_and_manifest_match(tmp_path):

    root = tmp_path / "core"
    root.mkdir()
    manifest = tomllib.loads((ROOT / "hanafubuki-extension.toml").read_text(encoding="utf-8"))
    pages = next(x for x in manifest["contributes"]["ui"] if x["slot"] == "pages")
    panel = next(x for x in manifest["contributes"]["ui"] if x["slot"] == "management.sections")
    assert set(pages["types"]) == set(panel["types"]) == set(LAYOUTS)
    assert pages["home"]
    assert pages["homeDescription"]["en"] and pages["homeDescription"]["zh"]
    assert pages["serviceBack"] == "origin"
    assert pages["titleBar"] is False
    assert pages["webuiTab"] is True
    assert panel["group"] == "resources"
    assert panel["management"] == {
        "serviceAction": "open",
        "serviceControls": "none",
        "serviceCache": "section",
    }
    help_text = manifest["contributes"]["settingsOverview"]["help"]
    assert help_text.keys() == {"en", "zh"}
    assert "0" in help_text["en"] and "0" in help_text["zh"]
    schema = json.loads((ROOT / panel["source"]).read_text(encoding="utf-8"))
    assert schema["blocks"][0]["actions"][0]["open"]["instancePage"] == pages["id"]
    assert schema["title"]["text"] == {"en": "Images", "zh": "图像管理"}
    instances = [
        instance("a", root, "builtin:sd-webui"),
        instance("b", root, "builtin:comfyui"),
        instance("c", root, "builtin:invokeai"),
        instance("unsupported", root, "builtin:fooocus"),
        instance("working", root, ready=False),
        instance("disabled", root, available=False),
    ]
    values = image_roots(instances)
    assert {r.group for r in values} == {"a", "b", "c"}
    assert {r.layout for r in values} == set(LAYOUTS.values())
    assert len({r.id for r in values}) == 3
    assert image_roots([instances[0]])[0].id == root_id("a")
    missing = {**instances[0], "components": {}}
    assert image_roots([missing], values)[0].id == root_id("a")
    assert image_roots([], values) == ()
    assert tracked_types({}) == frozenset(LAYOUTS)
    assert tracked_types({"autoTrack": False}) == frozenset()
    selected = image_roots(instances, values, tracked_types({"trackComfyui": False}))
    assert {root.group for root in selected} == {"a", "c"}


def test_external_webui_outputs_have_stable_group_and_do_not_override_core(tmp_path):
    core, outside = tmp_path / "core", tmp_path / "external"
    core.mkdir()
    outside.mkdir()
    config = core / "config.json"
    config.write_text(
        json.dumps({"outdir_samples": str(outside), "outdir_save": str(outside)}), encoding="utf-8"
    )
    row = instance("a", core, "builtin:sd-webui")
    roots = image_roots([row])
    assert len(roots) == 2
    assert {r.group for r in roots} == {"a"}
    assert {Path(r.path) for r in roots} == {core, outside}
    config.write_text("{temporarily", encoding="utf-8")
    assert image_roots([row], roots) == roots
    config.write_text(json.dumps({"outdir_samples": "outputs"}), encoding="utf-8")
    assert len(image_roots([row], roots)) == 1


class Host:
    def __init__(self, path):
        self.path = path
        self.rows = []
        self.values = {}
        self.topics = []
        self.services = {}
        self.fail_list = False
        self.logs = []

    def events_subscribe(self, params):
        self.topics = params["topics"]

    def storage_path(self):
        return {"path": str(self.path)}

    def instances_list(self):
        if self.fail_list:
            raise OSError("Temporary host failure")
        return {"instances": self.rows}

    def settings_get(self):
        return {"values": self.values}

    def webview_register_service(self, port):
        self.services["service"] = port
        return "service"

    def webview_unregister_service(self, service_id):
        del self.services[service_id]

    def log(self, level, text):
        self.logs.append((level, text))


def eventually(fn, timeout=8):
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
    host = Host(tmp_path / "data")
    host.rows = [instance("a", a), instance("b", b)]
    guest = Gallery()
    guest.activate(host)
    try:
        assert host.topics == ["instance", "settings"]
        entry = guest.frame_call(host, "gallery", "open", {"instanceId": "b"}, {"instanceId": "a"})
        assert entry["serviceId"] in host.services
        parsed = urlsplit(entry["relativePath"])
        assert parse_qs(parsed.query) == {"scope": ["a"]}
        assert parsed.fragment.split("?", 1)[0] == "/search"
        token = parse_qs(parsed.fragment.split("?", 1)[1])["token"][0]
        port = host.services[entry["serviceId"]]
        base = f"http://127.0.0.1:{port}"
        with httpx.Client(base_url=base, trust_env=False) as client:
            assert client.get("/api/v1/library/roots").status_code == 401
            client.headers["Authorization"] = f"Bearer {token}"
            assert len(client.get("/api/v1/library/roots").json()) == 2
            assert client.get("/api/v1/library/roots", params={"group": "a"}).json()[0]["group"] == "a"
            home = guest.frame_call(host, "gallery", "open", {}, {})
            assert urlsplit(home["relativePath"]).query == ""
            assert urlsplit(home["relativePath"]).fragment.startswith("/browse?root=*")
            assert home["serviceId"] == entry["serviceId"]
            assert guest.server.services.index.wait_idle(10)
            assert client.post("/api/v1/search", params={"group": "a"}, json={}).json()["total"] == 1

            host.fail_list = True
            host.rows = [instance("b", b)]
            guest.notification(host, "event", {"topic": "instance"})
            eventually(lambda: bool(host.logs))
            assert len(client.get("/api/v1/library/roots").json()) == 2
            host.fail_list = False
            guest.notification(host, "event", {"topic": "instance"})
            eventually(lambda: len(client.get("/api/v1/library/roots").json()) == 1)
            assert client.get("/api/v1/library/roots", params={"group": "a"}).json() == []
            assert client.post("/api/v1/search", params={"group": "a"}, json={}).json()["total"] == 0
            assert (a / "output" / "sample.png").exists()
            host.values = {"watchInterval": 5, "deleteToTrash": False}
            guest.notification(host, "event", {"topic": "settings"})
            eventually(lambda: client.get("/api/v1/settings").json()["index"]["watch_interval"] == 5)
            assert client.get("/api/v1/settings").json()["library"]["delete_to_trash"] is False
            host.values["trackComfyui"] = False
            guest.notification(host, "event", {"topic": "settings"})
            eventually(lambda: client.get("/api/v1/library/roots").json() == [])
            assert (b / "output" / "sample.png").exists()
            host.values["trackComfyui"] = True
            guest.notification(host, "event", {"topic": "settings"})
            eventually(lambda: len(client.get("/api/v1/library/roots").json()) == 1)
            host.values["autoTrack"] = False
            # Explicit disabling does not wait on a successful instance snapshot.
            host.fail_list = True
            guest.notification(host, "event", {"topic": "settings"})
            eventually(lambda: client.get("/api/v1/library/roots").json() == [])
            scoped = guest.frame_call(host, "gallery", "open", {}, {"instanceId": "b"})
            assert parse_qs(urlsplit(scoped["relativePath"]).query) == {"scope": ["b"]}
            assert client.get("/api/v1/library/roots", params={"group": "b"}).json() == []
            assert (b / "output" / "sample.png").exists()
    finally:
        guest.shutdown(host)
        guest.shutdown(host)
    assert not host.services and guest.server is None


def test_package_update_feed_and_fragment_encoding(tmp_path):
    assert gallery_path("a+b", "instance:1") == "/?scope=instance%3A1#/search?token=a%2Bb"
    special = "中文 +&#%"
    parsed = urlsplit(gallery_path(special, special))
    assert parse_qs(parsed.query) == {"scope": [special]}
    assert parse_qs(parsed.fragment.split("?", 1)[1]) == {"token": [special]}
    assert gallery_path("abc", None) == "/#/browse?root=*&token=abc"
    import tomllib

    version = tomllib.loads((ROOT / "hanafubuki-extension.toml").read_text(encoding="utf-8"))["version"]
    archive = build(tmp_path)
    assert archive.name == f"io.github.licyk.hanaikada-{version}.zip"
    assert verify_assets(tmp_path, f"v{version}") == f"v{version}"
    ensure_newer("v0.1.0", "")
    with pytest.raises(ValueError):
        ensure_newer("v0.1.0", "v0.1.0")
