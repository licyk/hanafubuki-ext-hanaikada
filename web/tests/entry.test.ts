import { describe, expect, test } from "bun:test";
import type { ExtensionApi } from "@hanafubuki/extension-sdk";
import { backendJson, entryPath, entryUrl } from "../src/client";

describe("gallery entry", () => {
  test("global versus scoped requests cannot silently fall back", () => {
    expect(entryPath(false, "not-global").scope).toBeNull();
    expect(entryPath(true, "中文 +&").path).toBe("/entry?instanceId=%E4%B8%AD%E6%96%87+%2B%26");
    expect(() => entryPath(true)).toThrow();
    expect(() => entryPath(true, "")).toThrow();
    expect(() => entryPath(true, "\u0000")).toThrow();
  });
  const global = "http://127.0.0.1:1234/embed-abcdefghijklmnopqrstuvwx/#/browse?root=*&token=test";
  const scoped = "http://127.0.0.1:1234/embed-abcdefghijklmnopqrstuvwx/?scope=test#/search?token=test";
  test("validate actual app's fragment bootstrap", () => {
    expect(entryUrl({ ready: false }, null)).toBeNull();
    expect(entryUrl({ ready: true, url: global }, null)).toBe(global);
    expect(entryUrl({ ready: true, url: scoped }, "test")).toBe(scoped);
    for (const url of [
      global.replace("127.0.0.1", "localhost.evil.invalid"),
      global.replace("127.0.0.1", "user:pass@127.0.0.1"),
      global.replace("http:", "https:"),
      global.replace(":1234", ""),
      global.replace("/#", "/redirect#"),
      global.replace("token=", "x="),
      global.replace("root=*", "root=test"),
      global + "&token=two",
      "http://127.0.0.1:1234/embed-abcdefghijklmnopqrstuvwx/?token=test#/browse?root=*",
      scoped,
    ]) expect(() => entryUrl({ ready: true, url }, null)).toThrow();
    expect(() => entryUrl({ ready: true, url: global }, "test")).toThrow();
    expect(() => entryUrl({ ready: true, url: scoped }, "different")).toThrow();
    expect(() => entryUrl({ ready: true, url: scoped.replace("scope=test", "scope=test&scope=test") }, "test")).toThrow();
  });
  test("bearer sent only to supervised loopback with redirect disabled", async () => {
    let calls = 0;
    const api = {
      meta: { host: { bridgeToken: "mock" } },
      backend: {
        url: "http://127.0.0.1:4567",
        fetch: async (path: string, init: RequestInit) => {
          calls++;
          expect(path).toBe("/entry");
          expect(init.headers).toEqual({ Authorization: "Bearer mock" });
          expect(init.redirect).toBe("error");
          return Response.json({ ready: false });
        },
      },
    } as unknown as ExtensionApi;
    expect(await backendJson(api, "/entry", "GET")).toEqual({ ready: false });
    expect(calls).toBe(1);
    const external = { ...api, backend: { ...api.backend, url: "http://127.0.0.1.evil.invalid:4567" } };
    await expect(backendJson(external, "/entry", "GET")).rejects.toThrow();
    await expect(backendJson(api, "/else", "GET")).rejects.toThrow();
    expect(calls).toBe(1);
  });
});
