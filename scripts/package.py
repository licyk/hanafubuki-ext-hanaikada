"""Build the native v2 extension archive and its standard latest.json."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILES = (
    "extension.json",
    "README.md",
    "LICENSE",
    "requirements.txt",
    "dist/index.js",
    "dist/index.js.map",
    "dist/style.css",
)
LATEST_ASSET = "/releases/latest/download/latest.json"


def package_files(root: Path = ROOT) -> list[str]:
    files = set(FILES)
    for path in (root / "backend").rglob("*.py"):
        relative = path.relative_to(root)
        if path.is_file() and not path.is_symlink() and "__pycache__" not in relative.parts:
            files.add(relative.as_posix())
    return sorted(files)


def build(out: Path, root: Path = ROOT) -> Path:
    manifest = json.loads((root / "extension.json").read_text(encoding="utf-8"))
    out.mkdir(parents=True, exist_ok=True)
    archive = out / f"{manifest['id']}-{manifest['version']}.zip"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        for relative in package_files(root):
            bundle.write(root / relative, relative)
    entries = latest(archive, manifest["version"], manifest["update"]["url"])
    (out / "latest.json").write_bytes((json.dumps(entries, indent=2) + "\n").encode())
    return archive


def latest(archive: Path, version: str, update_url: str) -> list[dict[str, str]]:
    if not update_url.endswith(LATEST_ASSET):
        raise ValueError(f"update.url is not GitHub release latest.json: {update_url}")
    releases = update_url.removesuffix(LATEST_ASSET)
    return [
        {
            "version": version,
            "download_url": f"{releases}/releases/download/v{version}/{archive.name}",
            "sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
            "platform": "any",
            "architecture": "any",
        }
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    print(build(parser.parse_args(argv).out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
