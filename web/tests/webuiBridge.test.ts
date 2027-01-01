import { describe, expect, test } from "bun:test";
import type { ExtensionApi, InstanceRuntimeInfo } from "@hanafubuki/extension-sdk";
import {
  buildComfyLoadImageScript,
  buildComfyWorkflowScript,
  buildSdWebuiSendScript,
  compatibleInstancesForTarget,
  computeHostTargets,
  dispatchToInstance,
  extractInstanceSummaries,
  type HanaikadaSendPayload,
} from "../src/webuiBridge";

function sampleInstance(id: string, name: string, type: string, ready = true) {
  return {
    instance: { id, name },
    install: { type, lifecycle: { state: ready ? "ready" : "installing" } },
    availability: { state: ready ? "available" : "unavailable" },
  };
}

function samplePayload(overrides: Partial<HanaikadaSendPayload> = {}): HanaikadaSendPayload {
  return {
    item: {
      root_id: "root-a",
      path: "output/gen.png",
      name: "gen.png",
      kind: "image",
      url: "http://127.0.0.1:9999/embed/api/v1/library/roots/root-a/file?path=output/gen.png",
      version: "1",
      size: 128,
    },
    infotext: "masterpiece, best quality\nSteps: 20, Sampler: Euler",
    platform: "comfyui",
    workflow: {
      format: "workflow",
      raw: JSON.stringify({ last_node_id: 2, nodes: [] }),
      filename: "gen.json",
    },
    ...overrides,
  };
}

describe("webuiBridge targets and dispatch", () => {
  const summaries = extractInstanceSummaries([
    sampleInstance("comfy-1", "ComfyUI Main", "builtin:comfyui"),
    sampleInstance("sd-1", "SD Forge", "builtin:sd-webui"),
    sampleInstance("inv-1", "Invoke", "builtin:invokeai"),
    sampleInstance("comfy-installing", "Comfy Installing", "builtin:comfyui", false),
  ]);

  test("advertises targets scoped to instance type or across all ready instances", () => {
    expect(computeHostTargets(summaries, "comfy-1").map((t) => t.id)).toEqual(["workflow", "loadImage"]);
    expect(computeHostTargets(summaries, "sd-1").map((t) => t.id)).toEqual(["txt2img", "img2img", "inpaint", "extras"]);
    expect(computeHostTargets(summaries, "inv-1")).toEqual([]);
    expect(computeHostTargets(summaries, "comfy-installing")).toEqual([]);
    expect(computeHostTargets(summaries, null).map((t) => t.id)).toEqual([
      "workflow",
      "loadImage",
      "txt2img",
      "img2img",
      "inpaint",
      "extras",
    ]);
  });

  test("sorts compatible instances with running ones first", () => {
    const multi = extractInstanceSummaries([
      sampleInstance("c1", "Comfy A", "builtin:comfyui"),
      sampleInstance("c2", "Comfy B", "builtin:comfyui"),
    ]);
    const runtimes: InstanceRuntimeInfo[] = [
      { instanceId: "c1", running: false, webUrls: [], primaryUrl: null },
      { instanceId: "c2", running: true, webUrls: [], primaryUrl: "http://127.0.0.1:8188" },
    ];
    const opts = compatibleInstancesForTarget("workflow", multi, runtimes, null);
    expect(opts.map((o) => [o.id, o.running])).toEqual([
      ["c2", true],
      ["c1", false],
    ]);
  });

  test("dispatches ComfyUI workflow through generic executeWebviewScript", async () => {
    const calls: Array<{ id: string; script: string; options: unknown }> = [];
    const api = {
      instances: {
        getRuntime: async () => ({
          instanceId: "comfy-1",
          running: true,
          webUrls: [],
          primaryUrl: "http://127.0.0.1:8188",
        }),
        executeWebviewScript: async (id: string, script: string, options: unknown) => {
          calls.push({ id, script, options });
          return { ok: true };
        },
      },
    } as unknown as ExtensionApi;

    const result = await dispatchToInstance(api, "comfy-1", "workflow", samplePayload());
    expect(result.ok).toBe(true);
    expect(calls.length).toBe(1);
    expect(calls[0].id).toBe("comfy-1");
    expect(calls[0].script).toBe(buildComfyWorkflowScript());
    expect(calls[0].options).toMatchObject({
      openTab: true,
      waitForLoad: true,
      args: {
        format: "workflow",
        stem: "gen",
        fileName: "gen.json",
        workflow: { last_node_id: 2, nodes: [] },
      },
    });
  });

  test("starts stopped instance when startIfStopped is requested before dispatching loadImage", async () => {
    let started = false;
    let execArgs: Record<string, unknown> | null = null;
    const api = {
      meta: { host: { bridgeToken: "tok" } },
      ui: { toast: () => {} },
      backend: {
        url: "http://127.0.0.1:4567",
        fetch: async (path: string, init: RequestInit) => {
          expect(path).toBe("/image-data");
          expect(init.method).toBe("POST");
          expect(JSON.parse(String(init.body))).toEqual({ rootId: "root-a", path: "output/gen.png" });
          return Response.json({ name: "gen.png", mime: "image/png", base64: "AQID" });
        },
      },
      instances: {
        getRuntime: async () => ({
          instanceId: "comfy-1",
          running: started,
          webUrls: [],
          primaryUrl: started ? "http://127.0.0.1:8188" : null,
        }),
        start: async () => {
          started = true;
          return { operationId: "op-1" };
        },
        executeWebviewScript: async (_id: string, script: string, options: { args?: Record<string, unknown> }) => {
          expect(script).toBe(buildComfyLoadImageScript());
          execArgs = options.args ?? null;
          return { ok: true, name: "gen.png" };
        },
      },
    } as unknown as ExtensionApi;

    const refused = await dispatchToInstance(api, "comfy-1", "loadImage", samplePayload(), { startIfStopped: false });
    expect(refused.ok).toBe(false);

    const ok = await dispatchToInstance(api, "comfy-1", "loadImage", samplePayload(), { startIfStopped: true });
    expect(ok.ok).toBe(true);
    expect(started).toBe(true);
    expect(execArgs).toMatchObject({ name: "gen.png", mime: "image/png", base64: "AQID" });
  });

  test("dispatches SD WebUI txt2img infotext without fetching image bytes", async () => {
    let executedScript = "";
    let executedArgs: Record<string, unknown> | null = null;
    const api = {
      instances: {
        getRuntime: async () => ({
          instanceId: "sd-1",
          running: true,
          webUrls: [],
          primaryUrl: "http://127.0.0.1:7860",
        }),
        executeWebviewScript: async (_id: string, script: string, options: { args?: Record<string, unknown> }) => {
          executedScript = script;
          executedArgs = options.args ?? null;
          return { ok: true };
        },
      },
    } as unknown as ExtensionApi;

    const res = await dispatchToInstance(api, "sd-1", "txt2img", samplePayload());
    expect(res.ok).toBe(true);
    expect(executedScript).toBe(buildSdWebuiSendScript());
    expect(executedArgs).toMatchObject({
      target: "txt2img",
      infotext: "masterpiece, best quality\nSteps: 20, Sampler: Euler",
      image: null,
    });
  });
});
