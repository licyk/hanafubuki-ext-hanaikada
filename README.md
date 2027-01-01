# Hanaikada for Hanafubuki

Hanaikada image gallery as a native Hanafubuki extension v2. The home entry
opens a combined image library, and **Images** in instance manager Resources
embeds the scoped image search for Stable Diffusion WebUI, ComfyUI and InvokeAI.
Ready and available instances are tracked via Host Bridge events and a bounded
snapshot fallback, so removal untracks source folders without deleting images.
The built-in application remains independent and uses a separate token-protected
loopback server; the extension embeds it through a Vue page and section.

Settings configure automatic tracking, supported families, watch interval,
thumbnail cache, background previews and trash behavior. Settings and storage
remain keyed by the extension ID. The gallery's embedded application token
only appears in its bootstrap URL fragment, distinct from host credentials.
A separate partitioned, HttpOnly cookie is issued only after a same-origin
bearer-authenticated API request. It authorizes only same-origin read-only
thumbnails, media and raw-chunk downloads; the regular API keeps its original
bearer authentication. Its per-server deployment path also isolates loopback
cookies from unrelated local services.

Requires **Hanafubuki 0.5.4 or newer**. For 0.4.80 use extension release 0.1.2.
The new extension uses extension.json and native ESM; the former v1 WebUI tab
API is not used. The global view registers a persistent WebUI tab (including the host tab
menu); instance resource sections use the host-managed scoped component cache.

## Development

Use the released SDK matching the minimum host and the pinned app dependencies.
Install Python requirements in the project's managed dependency directory, and
install the JavaScript packages from the official npm registry. No backend
dependencies are bundled into the package.

```sh
python -m pip install -r requirements.txt pytest ruff httpx jsonschema playwright
python -m playwright install chromium
cd web
npm ci
npm test
npm run build
npm run test:bundle
cd ..
python -m pytest -q
ruff check .
ruff format --check .
python scripts/package.py --out dist/release
```

The standard update feed is latest.json. Push a stable tag matching the
manifest version to publish the tested archive with the release CI.

## 中文

花筏扩展 v2：主页打开全局图像库，实例管理的「资源 / 图像管理」打开对应
实例的图像搜索。支持 Stable Diffusion WebUI、ComfyUI 和 InvokeAI，自动追踪
可用且安装完成的实例。取消追踪或删除宿主记录不会删除图片。设置中可调整追踪、
检查间隔、缩略图缓存、后台预览与手动删除到回收站选项。
本版本要求 Hanafubuki 0.5.4 或更新版本；0.4.80 请使用扩展 0.1.2。
