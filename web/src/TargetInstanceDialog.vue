<script setup lang="ts">
import { computed } from "vue";
import { strings, type Locale } from "./locale";
import type { TargetInstanceOption } from "./webuiBridge";

const props = defineProps<{
  locale: Locale;
  options: TargetInstanceOption[];
  busyId?: string | null;
}>();

const emit = defineEmits<{
  (e: "select", option: TargetInstanceOption, startIfStopped: boolean): void;
  (e: "cancel"): void;
}>();

const t = computed(() => strings[props.locale]);
</script>

<template>
  <div class="hf-hanaikada-modal-backdrop" role="dialog" aria-modal="true" :aria-label="t.chooseInstanceTitle">
    <div class="hf-hanaikada-modal">
      <header class="hf-hanaikada-modal-header">
        <h3>{{ t.chooseInstanceTitle }}</h3>
        <p>{{ t.chooseInstanceDesc }}</p>
      </header>
      <ul class="hf-hanaikada-instance-list">
        <li v-for="item in options" :key="item.id" class="hf-hanaikada-instance-row">
          <div class="hf-hanaikada-instance-meta">
            <span class="hf-hanaikada-instance-name">{{ item.name }}</span>
            <span class="hf-hanaikada-instance-badge" :class="item.running ? 'is-running' : 'is-stopped'">
              {{ item.running ? t.running : t.stopped }}
            </span>
          </div>
          <button
            type="button"
            class="btn primary"
            :disabled="Boolean(busyId)"
            @click="emit('select', item, !item.running)"
          >
            {{ busyId === item.id ? t.startingInstance : item.running ? t.send : t.startAndSend }}
          </button>
        </li>
      </ul>
      <footer class="hf-hanaikada-modal-footer">
        <button type="button" class="btn" :disabled="Boolean(busyId)" @click="emit('cancel')">
          {{ t.cancel }}
        </button>
      </footer>
    </div>
  </div>
</template>

<style scoped>
.hf-hanaikada-modal-backdrop {
  position: absolute;
  inset: 0;
  z-index: 20;
  display: flex;
  align-items: center;
  justify-content: center;
  background: rgba(0, 0, 0, 0.42);
  backdrop-filter: blur(4px);
}
.hf-hanaikada-modal {
  width: min(420px, calc(100% - 32px));
  padding: 18px 20px;
  border-radius: var(--radius-lg, 12px);
  background: var(--color-surface-elevated, #22252b);
  color: var(--color-text-primary, #f3f4f6);
  border: 1px solid var(--color-border-subtle, rgba(255, 255, 255, 0.12));
  box-shadow: 0 18px 42px rgba(0, 0, 0, 0.35);
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.hf-hanaikada-modal-header h3 {
  margin: 0 0 4px;
  font-size: 1rem;
  font-weight: 600;
}
.hf-hanaikada-modal-header p {
  margin: 0;
  font-size: 0.85rem;
  color: var(--color-text-secondary, rgba(255, 255, 255, 0.72));
}
.hf-hanaikada-instance-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
  max-height: 260px;
  overflow-y: auto;
}
.hf-hanaikada-instance-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 12px;
  border-radius: var(--radius-md, 8px);
  background: var(--color-surface-subtle, rgba(255, 255, 255, 0.05));
}
.hf-hanaikada-instance-meta {
  display: flex;
  flex-direction: column;
  gap: 3px;
  min-width: 0;
}
.hf-hanaikada-instance-name {
  font-weight: 500;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.hf-hanaikada-instance-badge {
  font-size: 0.75rem;
  width: fit-content;
  padding: 1px 6px;
  border-radius: 999px;
}
.hf-hanaikada-instance-badge.is-running {
  background: rgba(34, 197, 94, 0.18);
  color: #4ade80;
}
.hf-hanaikada-instance-badge.is-stopped {
  background: rgba(148, 163, 184, 0.18);
  color: var(--color-text-secondary, #cbd5e1);
}
.hf-hanaikada-modal-footer {
  display: flex;
  justify-content: flex-end;
}
</style>
