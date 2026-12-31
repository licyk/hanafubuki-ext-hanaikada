# Hanaikada for Hanafubuki

Hanaikada image gallery as a Hanafubuki extension. The home entry displays the
combined library as a persistent global WebUI tab (also available in the WebUI
tab chooser, not the title-bar extension menu). The Images section in Resources
embeds a focused image grid in the instance manager, ready
for browsing and preview without choosing a folder. Switching management sections
can resume the same view within the host's cache limits, without separate
service action controls. Stable Diffusion WebUI, ComfyUI and InvokeAI built-in instances
are supported; other types are ignored. The extension tracks ready, available
records using their resolved core component paths and follows instance events
and a periodic reconciliation. Deleting a record removes tracking only,
never photographs, videos, or other instance files.

A single token-protected loopback Hanaikada server is started by the backend and
registered with the host's native service WebView API. Its index and settings
are stored in extension data, not in an instance. Automatic tracking, per-family tracking switches, watch interval, thumbnail
cache, background previews and trash behavior are adjustable in Settings.
Hanaikada itself stays independent of Hanafubuki. This release requires
Hanafubuki 0.4.80 or newer (below 0.5); upgrade the host before upgrading
the extension. The previous 0.1.1 package remains available for hosts on 0.4.79.

## Development

Use the released SDK matching the minimum host and the Hanaikada version from
requirements.txt. Tests can also use their local checkouts before publication.

```sh
python -m pip install -r requirements.txt hanafubuki-extension==0.4.80 pytest ruff httpx
python -m pytest -q
ruff check .
ruff format --check .
node --test tests/*.test.js
python scripts/package.py
```

The standard update feed is latest.json. Push a stable tag matching the
manifest version to publish the tested archive with the release CI.
