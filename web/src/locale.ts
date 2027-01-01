import type { ExtensionApi } from "@hanafubuki/extension-sdk";
import { onBeforeUnmount, onMounted, ref, type Component } from "vue";

export const strings = {
  en: {
    title: "Hanaikada",
    images: "Images",
    description: "Browse and search images from your instances",
    loading: "Starting image library…",
    unavailable: "The image library is unavailable. Try again.",
    retry: "Retry",
    settings: "Hanaikada settings",
    tracking: "Instance tracking",
    gallery: "Image library",
    failed: "Could not read or update preferences. Retry.",
    help: "Automatically track output folders of supported instances. Set the image check interval to 0 to disable directory polling; instance registration still follows host events. Turning off tracking never deletes images. The trash option applies only to images manually deleted in Hanaikada.",
    chooseInstanceTitle: "Select target instance",
    chooseInstanceDesc: "Choose which instance should receive this item.",
    running: "Running",
    stopped: "Stopped",
    send: "Send",
    startAndSend: "Start & Send",
    startingInstance: "Starting instance…",
    cancel: "Cancel",
    noCompatibleInstance: "No compatible WebUI instance is installed.",
    instanceNotRunning: "The target instance is not running.",
    startTimeout: "Timed out waiting for the instance WebUI to become ready.",
    noWorkflowData: "This image does not contain an embedded ComfyUI workflow.",
    noInfotextData: "This image does not contain generation parameters.",
    sendCancelled: "Cancelled.",
    sentSuccess: "Sent to WebUI.",
  },
  zh: {
    title: "花筏",
    images: "图像管理",
    description: "浏览和搜索各实例生成的图片",
    loading: "正在启动图像库…",
    unavailable: "图像库暂时不可用，请重试。",
    retry: "重试",
    settings: "花筏设置",
    tracking: "实例追踪",
    gallery: "图像库",
    failed: "无法读取或更新设置，请重试。",
    help: "自动追踪受支持实例的输出目录。图片检查间隔设为 0 会关闭目录轮询，实例的登记仍随宿主事件更新。关闭追踪不会删除图片。回收站选项仅用于花筏中的手动删除。",
    chooseInstanceTitle: "选择目标实例",
    chooseInstanceDesc: "选择要接收该内容的 WebUI 实例。",
    running: "运行中",
    stopped: "未运行",
    send: "发送",
    startAndSend: "启动并发送",
    startingInstance: "正在启动实例…",
    cancel: "取消",
    noCompatibleInstance: "未安装兼容的 WebUI 实例。",
    instanceNotRunning: "目标实例未运行。",
    startTimeout: "等待实例 WebUI 就绪超时。",
    noWorkflowData: "该图片不包含嵌入的 ComfyUI 工作流数据。",
    noInfotextData: "该图片不包含生成参数信息。",
    sendCancelled: "已取消。",
    sentSuccess: "已发送到 WebUI。",
  },
};

export type Locale = keyof typeof strings;

export function normalizeLocale(raw?: string | null): Locale {
  const source = raw || (typeof document !== "undefined" ? document.documentElement.lang : "") || (typeof navigator !== "undefined" ? navigator.language : "");
  return source.toLowerCase().startsWith("zh") ? "zh" : "en";
}

export function locale(api?: ExtensionApi): Locale {
  return normalizeLocale(api?.meta?.locale);
}

export function useLocale(api?: ExtensionApi) {
  const current = ref<Locale>(locale(api));
  let stopEvent: (() => void) | null = null;
  let observer: MutationObserver | null = null;
  onMounted(() => {
    if (api?.events?.on) {
      const sub = api.events.on("host:locale-changed", (payload) => {
        const next = typeof payload === "string"
          ? payload
          : (payload && typeof payload === "object" && "locale" in payload && typeof (payload as { locale?: unknown }).locale === "string"
              ? (payload as { locale: string }).locale
              : undefined);
        current.value = normalizeLocale(next ?? api.meta?.locale);
      });
      stopEvent = () => sub.dispose();
    }
    if (typeof MutationObserver !== "undefined" && typeof document !== "undefined") {
      observer = new MutationObserver(() => {
        current.value = locale(api);
      });
      observer.observe(document.documentElement, { attributes: true, attributeFilter: ["lang"] });
    }
  });
  onBeforeUnmount(() => {
    stopEvent?.();
    observer?.disconnect();
  });
  return current;
}

export function hostComponent(group: "ui" | "lucide", name: string): Component | undefined {
  const runtime = globalThis as { __hanafubukiRuntime?: Record<string, Record<string, Component>> };
  return runtime.__hanafubukiRuntime?.[group]?.[name];
}
