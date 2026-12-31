import { onBeforeUnmount, onMounted, ref, type Component } from "vue";

export const strings = {
  en: {
    title: "Hanaikada", images: "Images", description: "Browse and search images from your instances",
    loading: "Starting image library…", unavailable: "The image library is unavailable. Try again.",
    retry: "Retry", settings: "Hanaikada settings", tracking: "Instance tracking", gallery: "Image library",
    failed: "Could not read or update preferences. Retry.",
    help: "Automatically track output folders of supported instances. Set the image check interval to 0 to disable directory polling; instance registration still follows host events. Turning off tracking never deletes images. The trash option applies only to images manually deleted in Hanaikada.",
  },
  zh: {
    title: "花筏", images: "图像管理", description: "浏览和搜索各实例生成的图片",
    loading: "正在启动图像库…", unavailable: "图像库暂时不可用，请重试。",
    retry: "重试", settings: "花筏设置", tracking: "实例追踪", gallery: "图像库",
    failed: "无法读取或更新设置，请重试。",
    help: "自动追踪受支持实例的输出目录。图片检查间隔设为 0 会关闭目录轮询，实例的登记仍随宿主事件更新。关闭追踪不会删除图片。回收站选项仅用于花筏中的手动删除。",
  },
};
export type Locale = keyof typeof strings;
export function locale(): Locale {
  return (document.documentElement.lang || navigator.language).startsWith("zh") ? "zh" : "en";
}
export function useLocale() {
  const current = ref(locale());
  const observer = new MutationObserver(() => { current.value = locale(); });
  onMounted(() => observer.observe(document.documentElement, { attributes: true, attributeFilter: ["lang"] }));
  onBeforeUnmount(() => observer.disconnect());
  return current;
}
export function hostComponent(group: "ui" | "lucide", name: string): Component | undefined {
  const runtime = globalThis as { __hanafubukiRuntime?: Record<string, Record<string, Component>> };
  return runtime.__hanafubukiRuntime?.[group]?.[name];
}
