<script setup lang="ts">
import { computed, shallowRef, watch } from 'vue'
import { Check, ChevronLeft, ChevronRight, Search, Wallet } from 'lucide-vue-next'
import CopyButton from './CopyButton.vue'

const props = defineProps<{ addresses: string[]; current: string; compact?: boolean }>()
defineEmits<{ select: [address: string] }>()
const query = shallowRef('')
const page = shallowRef(0)
const limit = computed(() => props.compact ? 6 : 10)
const filtered = computed(() => {
  const key = query.value.trim().toLowerCase().replace(/^#/, '')
  return props.addresses.map((address, index) => ({
    address, number: String(index + 1).padStart(3, '0'),
  })).filter(({ address, number }) => !key || (/^[0-9]{1,3}$/.test(key)
    ? number.includes(key) : address.toLowerCase().includes(key)))
})
const pages = computed(() => Math.ceil(filtered.value.length / limit.value))
const visible = computed(() => filtered.value.slice(page.value * limit.value, (page.value + 1) * limit.value))
watch([query, () => props.addresses.length], () => { page.value = 0 })
</script>

<template>
  <section :class="compact ? 'chooser' : 'panel directory'">
    <div class="between toolbar">
      <h2 v-if="!compact"><Wallet/> 公开地址 <small>{{ addresses.length }}</small></h2>
      <div class="input search"><Search :size="17"/><input v-model="query" type="search" placeholder="搜索编号或地址" aria-label="搜索编号或地址" :autofocus="compact"/></div>
    </div>
    <div v-for="row in visible" :key="row.number" class="row">
      <button type="button" class="item" :class="{ current: row.address === current }" @click="$emit('select', row.address)">
        <span class="number">#{{ row.number }}</span>
        <span class="addr">{{ row.address }}</span>
        <Check v-if="compact && current === row.address" :size="17"/>
        <span v-if="!compact" class="choose">使用地址</span>
      </button>
      <CopyButton v-if="!compact" :text="row.address" :label="'复制地址 ' + row.number"/>
    </div>
    <div v-if="!visible.length" class="empty">{{ addresses.length ? '没有匹配的地址，请换个关键词。' : '未发现公开地址清单，可在水龙头页面手动输入。' }}</div>
    <div v-if="pages > 1" class="between pages">
      <span>共 {{ filtered.length }} 个地址</span>
      <div class="actions">
        <button type="button" class="icon-button" aria-label="上一页" :disabled="!page" @click="page--"><ChevronLeft :size="18"/></button>
        {{ page + 1 }} / {{ pages }}
        <button type="button" class="icon-button" aria-label="下一页" :disabled="page + 1 === pages" @click="page++"><ChevronRight :size="18"/></button>
      </div>
    </div>
  </section>
</template>

<style scoped>
.toolbar { gap: 15px; flex-wrap: wrap; padding-bottom: 18px; }
.search { flex: 1; color: var(--muted); gap: 8px; }
.directory .search { max-width: 330px; }
small { font-size: 13px; font-weight: 500; color: var(--muted); }
.row { display: flex; align-items: center; gap: 10px; border-top: 1px solid var(--line); }
.item { min-width: 0; flex: 1; display: flex; gap: 12px; align-items: center; padding: 15px 1px; color: var(--ink); }
.item:hover,.current { color: var(--blue); }
.addr { flex: 1; text-align: left; overflow-wrap: anywhere; font: 14px/1.5 var(--mono); }
.chooser .addr { font-size: 13px; }
.choose { color: var(--blue); font-size: 13px; }
.pages { border-top: 1px solid var(--line); padding-top: 16px; color: var(--muted); font-size: 13px; }
@media (max-width: 640px) {
  .directory .search { flex-basis: 100%; max-width: none; }
  .choose { display: none; }
  .addr { font-size: 12px; }
}
</style>
