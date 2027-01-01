from __future__ import annotations

import json
import zipfile

import jsonschema
import pytest
from package import ROOT, build, package_files
from release import ensure_newer, verify_assets


def test_package_and_official_manifest_schema(tmp_path):
    manifest = json.loads((ROOT / "extension.json").read_text(encoding="utf-8"))
    schema = json.loads(
        (ROOT / "web/node_modules/@hanafubuki/extension-sdk/schemas/extension.schema.json").read_text(
            encoding="utf-8"
        )
    )
    jsonschema.Draft202012Validator(schema).validate(manifest)
    assert manifest["engines"]["hanafubuki"] == ">=0.5.4"
    assert manifest["version"] == "0.3.1"
    assert manifest["backend"]["runtime"] == "python"
    archive = build(tmp_path)
    assert archive.name == f"io.github.licyk.hanaikada-{manifest['version']}.zip"
    assert verify_assets(tmp_path, f"v{manifest['version']}") == f"v{manifest['version']}"
    with zipfile.ZipFile(archive) as bundle:
        assert set(bundle.namelist()) == set(package_files())
        assert "backend/roots.py" in bundle.namelist()
        assert "dist/index.js" in bundle.namelist()
        assert not any(name.startswith(("ui/", "schemas/", "web/")) for name in bundle.namelist())
    ensure_newer("v0.3.1", "v0.3.0")
    with pytest.raises(ValueError):
        ensure_newer("v0.3.1", "v0.3.1")
