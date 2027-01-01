import type { ExtensionApi, InstanceRuntimeInfo } from "@hanafubuki/extension-sdk";
import { fetchImageData, type ImageDataPayload } from "./client";
import { strings, type Locale } from "./locale";

export const HANAIKADA_NS = "hanaikada";
export const HANAIKADA_PROTOCOL = 1;

export type HanaikadaItemKind = "image" | "video" | "audio" | "file";

export interface HanaikadaHostTarget {
  id: string;
  label?: string;
  kinds?: HanaikadaItemKind[];
  platforms?: string[];
  needs?: ("infotext" | "file" | "workflow")[];
}

export interface HanaikadaWorkflowPayload {
  format: "workflow" | "prompt";
  raw: string;
  filename: string;
}

export interface HanaikadaSendPayload {
  item: {
    root_id: string;
    path: string;
    name: string;
    kind: HanaikadaItemKind;
    url: string;
    version: string;
    size: number;
  };
  infotext: string | null;
  platform: string | null;
  workflow?: HanaikadaWorkflowPayload | null;
  record_id?: number;
  chunks?: string[];
}

export interface HostInstanceSummary {
  id: string;
  name: string;
  type: string;
  ready: boolean;
}

export interface TargetInstanceOption extends HostInstanceSummary {
  running: boolean;
  primaryUrl: string | null;
}

const COMFY_TARGETS: HanaikadaHostTarget[] = [
  { id: "workflow", kinds: ["image"], platforms: ["comfyui"], needs: ["workflow"] },
  { id: "loadImage", kinds: ["image"], needs: ["file"] },
];

const SD_WEBUI_TARGETS: HanaikadaHostTarget[] = [
  { id: "txt2img", kinds: ["image"], needs: ["infotext"] },
  { id: "img2img", kinds: ["image"], needs: ["infotext", "file"] },
  { id: "inpaint", kinds: ["image"], needs: ["infotext", "file"] },
  { id: "extras", kinds: ["image"], needs: ["file"] },
];

export function extractInstanceSummaries(raw: unknown[]): HostInstanceSummary[] {
  const result: HostInstanceSummary[] = [];
  for (const row of raw) {
    if (!row || typeof row !== "object") continue;
    const obj = row as Record<string, unknown>;
    const instance = obj.instance as Record<string, unknown> | undefined;
    const install = obj.install as Record<string, unknown> | undefined;
    const availability = obj.availability as Record<string, unknown> | undefined;
    if (!instance || !install) continue;
    const id = typeof instance.id === "string" ? instance.id : "";
    const name = typeof instance.name === "string" ? instance.name : id;
    const type = typeof install.type === "string" ? install.type : "";
    const lifecycle = install.lifecycle as Record<string, unknown> | undefined;
    const ready = lifecycle?.state === "ready" && availability?.state === "available";
    if (id && type) {
      result.push({ id, name, type, ready });
    }
  }
  return result;
}

export function requiredTypeForTarget(targetId: string): string | null {
  if (targetId === "workflow" || targetId === "loadImage") return "builtin:comfyui";
  if (targetId === "txt2img" || targetId === "img2img" || targetId === "inpaint" || targetId === "extras") {
    return "builtin:sd-webui";
  }
  return null;
}

export function computeHostTargets(
  instances: HostInstanceSummary[],
  scopedInstanceId: string | null,
): HanaikadaHostTarget[] {
  const relevant = scopedInstanceId
    ? instances.filter((item) => item.id === scopedInstanceId && item.ready)
    : instances.filter((item) => item.ready);
  const types = new Set(relevant.map((item) => item.type));
  const targets: HanaikadaHostTarget[] = [];
  if (types.has("builtin:comfyui")) targets.push(...COMFY_TARGETS);
  if (types.has("builtin:sd-webui")) targets.push(...SD_WEBUI_TARGETS);
  return targets;
}

export function compatibleInstancesForTarget(
  targetId: string,
  instances: HostInstanceSummary[],
  runtimes: InstanceRuntimeInfo[],
  scopedInstanceId: string | null,
): TargetInstanceOption[] {
  const needed = requiredTypeForTarget(targetId);
  if (!needed) return [];
  const runtimeMap = new Map(runtimes.map((rt) => [rt.instanceId, rt]));
  return instances
    .filter((item) => item.ready && item.type === needed && (!scopedInstanceId || item.id === scopedInstanceId))
    .map((item) => {
      const rt = runtimeMap.get(item.id);
      return {
        ...item,
        running: Boolean(rt?.running),
        primaryUrl: rt?.primaryUrl ?? null,
      };
    })
    .sort((a, b) => Number(b.running) - Number(a.running) || a.name.localeCompare(b.name));
}

export function buildComfyWorkflowScript(): string {
  return `(async () => {
    try {
      const deadline = Date.now() + Math.max(500, Number(args.waitBudgetMs || 15000));
      const hasRegisteredNodes = () => {
        const reg = window.LiteGraph && window.LiteGraph.registered_node_types;
        if (!reg || typeof reg !== 'object') return true;
        return 'KSampler' in reg || Object.keys(reg).length > 10;
      };
      const isReady = (app) => Boolean(
        app &&
        typeof app === 'object' &&
        typeof app.loadGraphData === 'function' &&
        (app.rootGraph || app.graph) &&
        app.canvas &&
        (!('vueAppReady' in app) || app.vueAppReady === true) &&
        hasRegisteredNodes()
      );
      while (!isReady(window.app)) {
        if (Date.now() >= deadline) {
          return {
            ok: false,
            error: window.app
              ? 'ComfyUI frontend is still initializing its graph canvas; please retry.'
              : 'ComfyUI graph instance was not detected in the current WebUI page.'
          };
        }
        await new Promise((r) => setTimeout(r, 120));
      }
      const app = window.app;
      const payload = args.workflow;
      const format = args.format === 'prompt' ? 'prompt' : 'workflow';
      const stem = String(args.stem || 'workflow');
      const fileName = String(args.fileName || (stem + '.json'));
      if (format === 'prompt') {
        if (typeof app.loadApiJson === 'function') {
          const outcome = await app.loadApiJson(payload, stem);
          if (outcome === false) return { ok: false, error: 'ComfyUI rejected the API-format workflow.' };
        } else if (typeof app.handleFile === 'function') {
          await app.handleFile(new File([JSON.stringify(payload)], fileName, { type: 'application/json' }));
        } else {
          return { ok: false, error: 'This ComfyUI version cannot import API-format workflows directly.' };
        }
      } else {
        const outcome = await app.loadGraphData(payload, true, true, stem);
        if (outcome === false) return { ok: false, error: 'ComfyUI failed to load the workflow.' };
      }
      return { ok: true };
    } catch (err) {
      return { ok: false, error: err instanceof Error ? err.message : String(err) };
    }
  })()`;
}

export function buildComfyLoadImageScript(): string {
  return `(async () => {
    try {
      const deadline = Date.now() + Math.max(500, Number(args.waitBudgetMs || 15000));
      const isReady = (app) => Boolean(
        app &&
        typeof app === 'object' &&
        (app.rootGraph || app.graph) &&
        app.canvas &&
        window.LiteGraph &&
        (!('vueAppReady' in app) || app.vueAppReady === true)
      );
      while (!isReady(window.app)) {
        if (Date.now() >= deadline) {
          return { ok: false, error: 'ComfyUI canvas is not ready yet; please retry.' };
        }
        await new Promise((r) => setTimeout(r, 120));
      }
      const binary = atob(String(args.base64 || ''));
      const bytes = new Uint8Array(binary.length);
      for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
      const mime = String(args.mime || 'image/png');
      const name = String(args.name || 'image.png');
      const file = new File([bytes], name, { type: mime });
      const form = new FormData();
      form.append('image', file);
      form.append('type', 'input');
      form.append('overwrite', 'false');
      const resp = await fetch('/upload/image', { method: 'POST', body: form });
      if (!resp.ok) {
        return { ok: false, error: 'ComfyUI image upload failed (HTTP ' + resp.status + ')' };
      }
      const uploaded = await resp.json();
      const refName = uploaded.subfolder ? (uploaded.subfolder + '/' + uploaded.name) : uploaded.name;
      const app = window.app;
      const graph = app.graph || app.rootGraph;
      const node = window.LiteGraph.createNode('LoadImage');
      if (!node) return { ok: false, error: 'LoadImage node type is unavailable in ComfyUI.' };
      const ds = app.canvas && app.canvas.ds;
      if (ds && Array.isArray(ds.offset) && ds.scale) {
        const area = app.canvas.canvas;
        const cx = ((area ? area.width : 800) / 2) / ds.scale - ds.offset[0];
        const cy = ((area ? area.height : 600) / 2) / ds.scale - ds.offset[1];
        node.pos = [Math.round(cx - 120), Math.round(cy - 120)];
      } else {
        node.pos = [200, 200];
      }
      graph.add(node);
      const widget = Array.isArray(node.widgets) ? node.widgets.find((w) => w.name === 'image') : null;
      if (widget) {
        widget.value = refName;
        if (typeof widget.callback === 'function') widget.callback(refName);
      }
      if (typeof app.canvas.selectNode === 'function') app.canvas.selectNode(node, false);
      if (typeof graph.setDirtyCanvas === 'function') graph.setDirtyCanvas(true, true);
      return { ok: true, name: refName };
    } catch (err) {
      return { ok: false, error: err instanceof Error ? err.message : String(err) };
    }
  })()`;
}

export function buildSdWebuiSendScript(): string {
  return `(async () => {
    try {
      const deadline = Date.now() + Math.max(500, Number(args.waitBudgetMs || 15000));
      const rootOf = () => {
        if (typeof window.gradioApp === 'function') return window.gradioApp();
        const el = document.querySelector('gradio-app');
        return (el && el.shadowRoot) || document;
      };
      let root = null;
      while (Date.now() < deadline) {
        const candidate = rootOf();
        if (candidate && candidate.querySelector('#tabs')) {
          root = candidate;
          break;
        }
        await new Promise((r) => setTimeout(r, 150));
      }
      if (!root) {
        return { ok: false, error: 'Stable Diffusion WebUI is not ready yet; please retry.' };
      }
      const target = String(args.target || 'txt2img');
      const clickTab = (tabIndex, selector) => {
        const btn = selector ? root.querySelector(selector) : null;
        if (btn && typeof btn.click === 'function') {
          btn.click();
          return;
        }
        const buttons = root.querySelectorAll('#tabs > .tab-nav > button');
        if (buttons[tabIndex] && typeof buttons[tabIndex].click === 'function') {
          buttons[tabIndex].click();
        }
      };
      if (target === 'txt2img') clickTab(0, null);
      else if (target === 'img2img' || target === 'inpaint') clickTab(1, null);
      else if (target === 'extras') clickTab(2, null);
      await new Promise((r) => setTimeout(r, 150));

      if (target === 'inpaint') {
        const inpaintBtn = Array.from(root.querySelectorAll('#mode_img2img > .tab-nav > button'))
          .find((b) => /inpaint/i.test(b.textContent || ''));
        if (inpaintBtn) {
          inpaintBtn.click();
          await new Promise((r) => setTimeout(r, 150));
        }
      }

      if (args.image && args.image.base64) {
        const binary = atob(String(args.image.base64));
        const bytes = new Uint8Array(binary.length);
        for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
        const file = new File([bytes], String(args.image.name || 'image.png'), {
          type: String(args.image.mime || 'image/png')
        });
        const dt = new DataTransfer();
        dt.items.add(file);
        const selector =
          target === 'inpaint'
            ? '#img2maskimg input[type="file"], #img2img_inpaint_tab input[type="file"]'
            : target === 'extras'
              ? '#extras_image input[type="file"]'
              : '#img2img_image input[type="file"]';
        const input = root.querySelector(selector);
        if (!input) return { ok: false, error: 'Could not locate image upload input in SD WebUI.' };
        input.files = dt.files;
        input.dispatchEvent(new Event('change', { bubbles: true }));
        await new Promise((r) => setTimeout(r, 150));
      }

      if (typeof args.infotext === 'string' && args.infotext.trim() && target !== 'extras') {
        const promptSelector = target === 'txt2img' ? '#txt2img_prompt textarea' : '#img2img_prompt textarea';
        const textarea = root.querySelector(promptSelector);
        if (textarea) {
          const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')?.set;
          if (setter) setter.call(textarea, args.infotext);
          else textarea.value = args.infotext;
          textarea.dispatchEvent(new Event('input', { bubbles: true }));
          const pasteBtn = root.querySelector('#paste');
          if (pasteBtn && typeof pasteBtn.click === 'function') pasteBtn.click();
        }
      }
      return { ok: true };
    } catch (err) {
      return { ok: false, error: err instanceof Error ? err.message : String(err) };
    }
  })()`;
}

export async function waitForInstanceReady(
  api: ExtensionApi,
  instanceId: string,
  timeoutMs = 120_000,
): Promise<InstanceRuntimeInfo> {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    const rt = await api.instances.getRuntime(instanceId);
    if (rt.running && rt.primaryUrl) return rt;
    await new Promise((resolve) => setTimeout(resolve, 600));
  }
  throw Error("start-timeout");
}

export async function dispatchToInstance(
  api: ExtensionApi,
  instanceId: string,
  targetId: string,
  payload: HanaikadaSendPayload,
  options: { startIfStopped?: boolean; locale?: Locale } = {},
): Promise<{ ok: boolean; message?: string }> {
  const lang = options.locale ?? "en";
  const t = strings[lang];

  let runtime = await api.instances.getRuntime(instanceId);
  if (!runtime.running || !runtime.primaryUrl) {
    if (!options.startIfStopped) {
      return { ok: false, message: t.instanceNotRunning };
    }
    api.ui?.toast?.(t.startingInstance, "info");
    await api.instances.start(instanceId);
    try {
      runtime = await waitForInstanceReady(api, instanceId);
    } catch {
      return { ok: false, message: t.startTimeout };
    }
  }

  if (targetId === "workflow") {
    if (!payload.workflow?.raw) {
      return { ok: false, message: t.noWorkflowData };
    }
    let parsed: unknown;
    try {
      parsed = JSON.parse(payload.workflow.raw);
    } catch {
      return { ok: false, message: t.noWorkflowData };
    }
    const stem = payload.workflow.filename.replace(/\.json$/i, "") || "workflow";
    const result = await api.instances.executeWebviewScript<{ ok?: boolean; error?: string } | null>(
      instanceId,
      buildComfyWorkflowScript(),
      {
        openTab: true,
        waitForLoad: true,
        timeoutMs: 30_000,
        args: {
          workflow: parsed,
          format: payload.workflow.format,
          stem,
          fileName: payload.workflow.filename,
          waitBudgetMs: 18_000,
        },
      },
    );
    if (!result || result.ok !== true) {
      return { ok: false, message: result?.error || "Failed to load workflow in ComfyUI." };
    }
    return { ok: true, message: t.sentSuccess };
  }

  if (targetId === "loadImage") {
    const image = await fetchImageData(api, payload.item.root_id, payload.item.path);
    const result = await api.instances.executeWebviewScript<{ ok?: boolean; error?: string } | null>(
      instanceId,
      buildComfyLoadImageScript(),
      {
        openTab: true,
        waitForLoad: true,
        timeoutMs: 30_000,
        args: {
          name: image.name,
          mime: image.mime,
          base64: image.base64,
          waitBudgetMs: 18_000,
        },
      },
    );
    if (!result || result.ok !== true) {
      return { ok: false, message: result?.error || "Failed to load image in ComfyUI." };
    }
    return { ok: true, message: t.sentSuccess };
  }

  if (targetId === "txt2img" || targetId === "img2img" || targetId === "inpaint" || targetId === "extras") {
    let image: ImageDataPayload | null = null;
    if (targetId !== "txt2img") {
      image = await fetchImageData(api, payload.item.root_id, payload.item.path);
    } else if (!payload.infotext?.trim()) {
      return { ok: false, message: t.noInfotextData };
    }
    const result = await api.instances.executeWebviewScript<{ ok?: boolean; error?: string } | null>(
      instanceId,
      buildSdWebuiSendScript(),
      {
        openTab: true,
        waitForLoad: true,
        timeoutMs: 30_000,
        args: {
          target: targetId,
          infotext: payload.infotext ?? null,
          image,
          waitBudgetMs: 18_000,
        },
      },
    );
    if (!result || result.ok !== true) {
      return { ok: false, message: result?.error || "Failed to send item to SD WebUI." };
    }
    return { ok: true, message: t.sentSuccess };
  }

  return { ok: false, message: `Unsupported target: ${targetId}` };
}
