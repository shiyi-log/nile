<script setup lang="ts">
import { Check, Copy, CircleAlert } from 'lucide-vue-next'
import { onBeforeUnmount, shallowRef } from 'vue'

const props = defineProps<{ text: string; label: string }>()
const status = shallowRef('')
let timer: number
async function copy() {
  clearTimeout(timer)
  try {
    await navigator.clipboard.writeText(props.text)
    status.value = '已复制'
  } catch {
    status.value = '请手动复制'
  }
  timer = window.setTimeout(() => { status.value = '' }, 1500)
}
onBeforeUnmount(() => clearTimeout(timer))
</script>

<template>
  <button type="button" class="icon-button copy" :aria-label="label" :title="label" :disabled="!text" @click="copy">
    <Check v-if="status === '已复制'" :size="17"/>
    <CircleAlert v-else-if="status" :size="17"/>
    <Copy v-else :size="16"/>
    <span v-if="status" role="status">{{ status }}</span>
  </button>
</template>

<style scoped>
.copy { position: relative; }
.copy span { position: absolute; bottom: 100%; right: 0; width: max-content; background: #132643; color: white; padding: 5px 8px; font-size: 12px; border-radius: 6px; z-index: 2; }
</style>
