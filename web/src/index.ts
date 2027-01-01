import { defineExtension, type Disposable } from "@hanafubuki/extension-sdk";
import { defineComponent, h } from "vue";
import HanaikadaEmbed from "./HanaikadaEmbed.vue";
import HanaikadaSettings from "./HanaikadaSettings.vue";
import { hostComponent, locale, strings } from "./locale";

export const TYPES = ["builtin:sd-webui", "builtin:comfyui", "builtin:invokeai"];

export default defineExtension({
  activate(api) {
    const Home = defineComponent({ inheritAttrs: false, setup: () => () => h(HanaikadaEmbed, { api, scoped: false }) });
    const Instance = defineComponent({
      inheritAttrs: false,
      props: { instanceId: String },
      setup: (props) => () => h(HanaikadaEmbed, { api, scoped: true, instanceId: props.instanceId }),
    });
    const Settings = defineComponent({ inheritAttrs: false, setup: () => () => h(HanaikadaSettings, { api }) });
    const icon = hostComponent("lucide", "Images");
    let contributions: Disposable[] = [];
    let last = "";
    function register() {
      const lang = locale(api);
      if (lang === last) return;
      last = lang;
      const t = strings[lang];
      contributions.forEach((item) => item.dispose());
      contributions = [
        api.contribute.page({
          id: "gallery",
          title: t.title,
          description: t.description,
          home: true,
          webuiTab: true,
          titleBar: false,
          icon,
          component: Home,
        }),
        api.contribute.slot({
          id: "gallery-section",
          slot: "management:sections",
          title: t.images,
          group: "resources",
          types: TYPES,
          icon,
          component: Instance,
        }),
        api.contribute.slot({
          id: "settings",
          slot: "settings:sections",
          title: t.title,
          order: 10,
          icon,
          component: Settings,
        }),
      ];
    }
    register();
    const disposers: (() => void)[] = [];
    if (api.events?.on) {
      const sub = api.events.on("host:locale-changed", register);
      disposers.push(() => sub.dispose());
    }
    if (typeof MutationObserver !== "undefined" && typeof document !== "undefined") {
      const observer = new MutationObserver(register);
      observer.observe(document.documentElement, { attributes: true, attributeFilter: ["lang"] });
      disposers.push(() => observer.disconnect());
    }
    api.onDispose(() => {
      disposers.forEach((fn) => fn());
      contributions.forEach((item) => item.dispose());
    });
  },
});
