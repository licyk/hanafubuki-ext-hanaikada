import { call, ready, onBackend, onLocale, openServiceWebview } from "../__hanafubuki/frame.js";
import { createLauncher } from "./launch.js";

const messages = {
  en: { title: "Hanaikada", idle: "Preparing your image library…", opening: "Opening your image library…", opened: "The image library is open.", failed: "Unable to open the image library. Try again.", unavailable: "The extension backend is not ready.", button: "Open image library", retry: "Retry" },
  zh: { title: "花筏", idle: "正在准备图像库…", opening: "正在打开图像库…", opened: "图像库已打开。", failed: "无法打开图像库，请重试。", unavailable: "扩展后端尚未就绪。", button: "打开图像库", retry: "重试" },
};
let language = "en";
let phase = "idle";
let active = false;
const title = document.getElementById("title");
const status = document.getElementById("status");
const button = document.getElementById("open");

function render() {
  const words = messages[language];
  title.textContent = words.title;
  status.textContent = words[phase];
  button.textContent = phase === "failed" ? words.retry : words.button;
  button.disabled = !active || phase === "opening";
}

const launcher = createLauncher(
  () => call("open"),
  (serviceId, relativePath) => openServiceWebview(serviceId, relativePath),
  (state) => { phase = state; render(); },
);
button.onclick = () => launcher.launch();
onLocale((locale) => { language = locale.startsWith("zh") ? "zh" : "en"; render(); });
onBackend(({ state }) => {
  active = state === "active";
  void launcher.setActive(active);
  if (!active) phase = state === "failed" || state === "stopped" ? "unavailable" : "idle";
  render();
});
window.addEventListener("pagehide", () => { launcher.setActive(false); }, { once: true });
render();
ready();
