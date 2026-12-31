"""Map the host's public instance projection to Hanaikada's independent roots."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from hanaikada import ImageRoot

LAYOUTS = {
    "builtin:sd-webui": "sd-webui",
    "builtin:comfyui": "comfyui",
    "builtin:invokeai": "invokeai",
}


TYPE_SWITCHES = {
    "builtin:sd-webui": "trackSdWebui",
    "builtin:comfyui": "trackComfyui",
    "builtin:invokeai": "trackInvokeai",
}


def tracked_types(values: dict) -> frozenset[str]:
    if not values.get("autoTrack", True):
        return frozenset()
    return frozenset(key for key, switch in TYPE_SWITCHES.items() if values.get(switch, True))


def root_id(instance_id: str, key: str = "core") -> str:
    return "instance-" + hashlib.sha256(f"{instance_id}\0{key}".encode()).hexdigest()[:32]


def image_roots(
    instances: list[dict[str, Any]],
    previous: tuple[ImageRoot, ...] = (),
    enabled_types: frozenset[str] | None = None,
) -> tuple[ImageRoot, ...]:
    roots = []
    for instance in instances:
        layout = LAYOUTS.get(instance.get("type"))
        if (
            layout is None
            or (enabled_types is not None and instance.get("type") not in enabled_types)
            or instance.get("availability", {}).get("state") != "available"
            or instance.get("lifecycle", {}).get("state") != "ready"
        ):
            continue
        instance_id = instance["id"]
        core = instance.get("components", {}).get("core", {}).get("path")
        # A ready record may temporarily lack a resolved path. The current snapshot is not a
        # deletion of that instance; retain its last good roots until the host resolves it again.
        if not isinstance(core, str) or not Path(core).is_absolute():
            roots.extend(r for r in previous if r.group == instance_id)
            continue
        path = Path(core)
        roots.append(
            ImageRoot(path, layout=layout, name=instance["name"], id=root_id(instance_id), group=instance_id)
        )
        if layout == "sd-webui":
            roots.extend(external_webui_roots(instance_id, instance["name"], path, previous))
    return tuple(sorted(roots, key=lambda r: r.id or ""))


def external_webui_roots(
    instance_id: str, name: str, core: Path, previous: tuple[ImageRoot, ...]
) -> list[ImageRoot]:
    """The application's WebUI layout follows in-tree output settings. Outside folders must
    be registered separately, rather than silently losing generated images in locked mode."""
    config = core / "config.json"
    try:
        if not config.is_file():
            return []
        values = json.loads(config.read_text(encoding="utf-8"))
        if not isinstance(values, dict):
            raise TypeError("config is not an object")
    except (OSError, ValueError, TypeError):
        return [r for r in previous if r.group == instance_id and r.id != root_id(instance_id)]
    keys = (
        "outdir_txt2img_samples",
        "outdir_img2img_samples",
        "outdir_extras_samples",
        "outdir_txt2img_grids",
        "outdir_img2img_grids",
        "outdir_save",
        "outdir_init_images",
        "outdir_videos",
        "outdir_samples",
        "outdir_grids",
    )
    added: set[Path] = set()
    roots = []
    core = core.resolve()
    for key in keys:
        raw = values.get(key)
        common = values.get("outdir_samples")
        if (
            isinstance(common, str)
            and common
            and key not in ("outdir_save", "outdir_init_images", "outdir_videos", "outdir_grids")
        ):
            raw = common
        if not isinstance(raw, str) or not raw.strip():
            continue
        candidate = Path(raw).expanduser()
        path = (candidate if candidate.is_absolute() else core / candidate).resolve()
        if path == core or core in path.parents or path in added:
            continue
        added.add(path)
        roots.append(
            ImageRoot(
                path, layout="custom", name=f"{name} · {key}", id=root_id(instance_id, key), group=instance_id
            )
        )
    return roots
