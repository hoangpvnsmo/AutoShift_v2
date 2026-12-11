<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from "vue";
import { X } from "lucide-vue-next";
defineProps<{ title: string; wide?: boolean }>();
const emit = defineEmits<{ close: [] }>();
const dialog = ref<HTMLDialogElement>();
let previous: HTMLElement | null = null;
onMounted(() => {
  previous = document.activeElement as HTMLElement;
  dialog.value?.showModal();
});
onBeforeUnmount(() => {
  dialog.value?.close();
  previous?.focus();
});
</script>
<template>
  <Teleport to="body">
    <dialog
      ref="dialog"
      :class="['dialog', { wide }]"
      @cancel.prevent="emit('close')"
      @click="
        (event) => {
          if (event.target === dialog) emit('close');
        }
      "
      aria-labelledby="dialog-title"
    >
      <header class="dialog-header">
        <h2 id="dialog-title">{{ title }}</h2>
        <button class="icon-button" aria-label="Đóng" @click="emit('close')">
          <X :size="20" />
        </button>
      </header>
      <div class="dialog-body"><slot /></div>
    </dialog>
  </Teleport>
</template>
