<script setup lang="ts">
import type { ExtensionApi } from "@hanafubuki/extension-sdk";
import { InfoBar } from "@hanafubuki/extension-sdk/ui";
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { backendJson, entryPath, entryUrl } from "./client";
import { hostComponent, strings, useLocale } from "./locale";
import TargetInstanceDialog from "./TargetInstanceDialog.vue";
import {
  compatibleInstancesForTarget,
  computeHostTargets,
  dispatchToInstance,
  extractInstanceSummaries,
  HANAIKADA_NS,
  HANAIKADA_PROTOCOL,
  type HanaikadaSendPayload,
  type TargetInstanceOption,
} from "./webuiBridge";

const props = defineProps<{ api: ExtensionApi; scoped: boolean; instanceId?: string }>();
const current = useLocale(props.api);
const t = computed(() => strings[current.value]);
const LoadingState = hostComponent("ui", "LoadingState");
const iframeRef = ref<HTMLIFrameElement | null>(null);
const url = ref<string | null>(null);
const failed = ref(false);
let controller: AbortController | null = null;
let stopEvents: (() => void)[] = [];

interface PendingSelection {
  requestId: string;
  targetId: string;
  payload: HanaikadaSendPayload;
  options: TargetInstanceOption[];
}

const pendingSelection = ref<PendingSelection | null>(null);
const busyInstanceId = ref<string | null>(null);

const iframeOrigin = computed(() => {
  if (!url.value) return null;
  try {
    return new URL(url.value).origin;
  } catch {
    return null;
  }
});

function postToFrame(message: Record<string, unknown>) {
  const frameWindow = iframeRef.value?.contentWindow;
  const origin = iframeOrigin.value;
  if (!frameWindow || !origin) return;
  frameWindow.postMessage({ ns: HANAIKADA_NS, v: HANAIKADA_PROTOCOL, ...message }, origin);
}

async function advertiseHost() {
  if (!iframeOrigin.value || !iframeRef.value?.contentWindow) return;
  try {
    const raw = await props.api.instances.list();
    const summaries = extractInstanceSummaries(raw);
    const targets = computeHostTargets(summaries, props.scoped ? props.instanceId ?? null : null);
    postToFrame({
      type: "host",
      host: {
        name: "hanafubuki",
        label: "Hanafubuki",
        targets,
      },
    });
  } catch {
    // Host bridge may still be warming up; next hello or instance event will retry.
  }
}

async function runSend(
  requestId: string,
  instanceId: string,
  targetId: string,
  payload: HanaikadaSendPayload,
  startIfStopped: boolean,
) {
  try {
    const result = await dispatchToInstance(props.api, instanceId, targetId, payload, {
      startIfStopped,
      locale: current.value,
    });
    postToFrame({ type: "result", id: requestId, ok: result.ok, message: result.message });
  } catch (err) {
    postToFrame({
      type: "result",
      id: requestId,
      ok: false,
      message: err instanceof Error ? err.message : String(err),
    });
  }
}

async function handleSendRequest(requestId: string, targetId: string, payload: HanaikadaSendPayload) {
  try {
    const [rawInstances, runtimes] = await Promise.all([
      props.api.instances.list(),
      props.api.instances.listRuntimes(),
    ]);
    const summaries = extractInstanceSummaries(rawInstances);
    const scopedId = props.scoped ? props.instanceId ?? null : null;
    const options = compatibleInstancesForTarget(targetId, summaries, runtimes, scopedId);
    if (!options.length) {
      postToFrame({ type: "result", id: requestId, ok: false, message: t.value.noCompatibleInstance });
      return;
    }
    if (options.length === 1 && options[0].running) {
      await runSend(requestId, options[0].id, targetId, payload, false);
      return;
    }
    pendingSelection.value = { requestId, targetId, payload, options };
  } catch (err) {
    postToFrame({
      type: "result",
      id: requestId,
      ok: false,
      message: err instanceof Error ? err.message : String(err),
    });
  }
}

async function onDialogSelect(option: TargetInstanceOption, startIfStopped: boolean) {
  const pending = pendingSelection.value;
  if (!pending) return;
  busyInstanceId.value = option.id;
  try {
    await runSend(pending.requestId, option.id, pending.targetId, pending.payload, startIfStopped);
  } finally {
    busyInstanceId.value = null;
    pendingSelection.value = null;
  }
}

function onDialogCancel() {
  const pending = pendingSelection.value;
  pendingSelection.value = null;
  if (pending) {
    postToFrame({ type: "result", id: pending.requestId, ok: false, message: t.value.sendCancelled });
  }
}

function onWindowMessage(event: MessageEvent) {
  const frameWindow = iframeRef.value?.contentWindow;
  const origin = iframeOrigin.value;
  if (!frameWindow || !origin || event.source !== frameWindow || event.origin !== origin) return;
  const data = event.data;
  if (!data || typeof data !== "object" || data.ns !== HANAIKADA_NS || data.v !== HANAIKADA_PROTOCOL) return;
  if (data.type === "hello") {
    void advertiseHost();
  } else if (data.type === "send" && typeof data.id === "string" && typeof data.target === "string" && data.payload) {
    void handleSendRequest(data.id, data.target, data.payload as HanaikadaSendPayload);
  }
}

async function load() {
  controller?.abort();
  const request = new AbortController();
  controller = request;
  url.value = null;
  failed.value = false;
  pendingSelection.value = null;
  const signal = request.signal;
  const timeout = setTimeout(() => request.abort(), 15000);
  try {
    const { scope, path } = entryPath(props.scoped, props.instanceId);
    for (;;) {
      const result = entryUrl(await backendJson(props.api, path, "GET", signal), scope);
      if (controller !== request || signal.aborted) return;
      if (result !== null) {
        url.value = result;
        return;
      }
      await new Promise((resolve) => setTimeout(resolve, 750));
      if (signal.aborted) throw Error("Startup timeout");
    }
  } catch {
    // Network/parser errors can contain the app URL (and its token). Do not
    // display or log them; give the user a retry in the current locale.
    if (controller === request) failed.value = true;
  } finally {
    clearTimeout(timeout);
  }
}

onMounted(() => {
  window.addEventListener("message", onWindowMessage);
  if (props.api?.events?.on) {
    const onInstance = props.api.events.on("instance", () => {
      void advertiseHost();
    });
    const onRuntime = props.api.events.on("instance:runtime", () => {
      void advertiseHost();
    });
    stopEvents = [() => onInstance.dispose(), () => onRuntime.dispose()];
  }
});

watch(() => [props.scoped, props.instanceId], load, { immediate: true });
onBeforeUnmount(() => {
  window.removeEventListener("message", onWindowMessage);
  stopEvents.forEach((fn) => fn());
  stopEvents = [];
  controller?.abort();
  controller = null;
});
</script>

<template>
  <section class="hf-hanaikada-embed">
    <iframe
      v-if="url"
      ref="iframeRef"
      :src="url"
      :title="t.title"
      referrerpolicy="no-referrer"
      sandbox="allow-scripts allow-same-origin allow-forms allow-downloads allow-popups"
      allow="clipboard-read; clipboard-write"
      @load="advertiseHost"
    />
    <InfoBar v-else-if="failed" severity="error" :message="t.unavailable">
      <template #action><button type="button" class="btn" @click="load">{{ t.retry }}</button></template>
    </InfoBar>
    <component v-else-if="LoadingState" :is="LoadingState" :text="t.loading" />
    <p v-else role="status">{{ t.loading }}</p>

    <TargetInstanceDialog
      v-if="pendingSelection"
      :locale="current"
      :options="pendingSelection.options"
      :busy-id="busyInstanceId"
      @select="onDialogSelect"
      @cancel="onDialogCancel"
    />
  </section>
</template>

<style scoped>
.hf-hanaikada-embed {
  position: relative;
  display: flex;
  flex-direction: column;
  width: 100%;
  height: 100%;
  min-height: 24rem;
  min-width: 0;
  overflow: hidden;
}
.hf-hanaikada-embed iframe { display: block; flex: 1 1 0; width: 100%; min-height: 0; border: 0; }
</style>
