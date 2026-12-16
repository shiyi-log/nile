<script setup lang="ts">
import { X } from 'lucide-vue-next'
import { onMounted, useTemplateRef } from 'vue'

defineProps<{ title: string; locked?: boolean }>()
defineEmits<{ close: [] }>()
const box = useTemplateRef('box')
onMounted(() => box.value?.showModal())
</script>

<template>
  <dialog ref="box" :aria-label="title" @cancel.prevent="!locked && $emit('close')" @click.self="!locked && $emit('close')">
    <div class="dialog-inner">
      <div class="between modal-head">
        <h2>{{ title }}</h2>
        <button type="button" class="icon-button" aria-label="关闭" :disabled="locked" @click="$emit('close')"><X :size="20"/></button>
      </div>
      <slot/>
    </div>
  </dialog>
</template>

<style scoped>
dialog { background: var(--surface); color: var(--ink); border: 1px solid var(--border); border-radius: 20px; padding: 0; margin: auto; width: min(532px, 94vw); max-height: 90dvh; box-shadow: 0 24px 100px #031d5133; }
dialog::backdrop { background: #0e224d61; backdrop-filter: blur(4px); }
.dialog-inner { padding: clamp(18px, 4vw, 28px); }
.modal-head { margin-bottom: 20px; }
</style>
