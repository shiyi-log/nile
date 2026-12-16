<script setup lang="ts">
import { History, Trash2 } from 'lucide-vue-next'
import { shallowRef } from 'vue'
import { networks, assets, sender, statuses, type FaucetGroup, type GroupId } from '../api'
import type { Entry } from '../useFaucet'
import ClaimDetails from './ClaimDetails.vue'
import ModalPanel from './ModalPanel.vue'

defineProps<{ entries: Entry[]; groupById: ReadonlyMap<GroupId, FaucetGroup> }>()
defineEmits<{ clear: [] }>()
const clearing = shallowRef(false)
</script>

<template>
  <section class="panel">
    <div class="between">
      <h2><History/>申请记录</h2>
      <button type="button" class="link muted" :disabled="!entries.length" @click="clearing = true"><Trash2 :size="16"/> 清空记录</button>
    </div>
    <p class="hint">保留当前标签页最近 50 次手动申请。命令行和其他标签页的操作不会显示在这里。</p>
    <div v-if="!entries.length" class="empty">本次会话还没有申请记录。<a href="#faucet">前往水龙头</a></div>
    <details v-for="entry in entries" :key="entry.timestamp">
      <summary>
        <time>{{ new Date(entry.timestamp).toLocaleString('zh-CN', { hour12: false }) }}</time>
        <strong>{{ networks[entry.data.network] }} · {{ assets[entry.data.asset] }}</strong>
        <code>{{ entry.data.address }}</code>
        <span :class="entry.result.status">{{ statuses[entry.result.status] }}</span>
      </summary>
      <div class="log">
        {{ sender(entry.data.botAccount) }} {{ entry.data.below ? ' · 余额低于 ' + entry.data.below : '' }}
        <span v-if="groupById.has(entry.data.group)"> · {{ groupById.get(entry.data.group)?.name }}</span>
        <ClaimDetails :result="entry.result" :group="groupById.get(entry.data.group)"/>
      </div>
    </details>
    <ModalPanel v-if="clearing" title="清空操作记录" @close="clearing = false">
      <p>只会清除当前标签页的申请记录，预约和领取冷却时间保持不变。</p>
      <div class="modal-actions">
        <button class="secondary" @click="clearing = false">取消</button>
        <button class="primary" @click="$emit('clear'); clearing = false">确认清空</button>
      </div>
    </ModalPanel>
  </section>
</template>

<style scoped>
.between { margin-bottom: 20px; }
.hint { margin: 0 0 16px; }
details { border-top: 1px solid var(--line); font-size: 14px; }
summary { display: grid; grid-template-columns: 1fr 1fr 2.2fr minmax(180px, 1fr); gap: 12px; align-items: center; padding: 20px 0; cursor: pointer; }
summary span { text-align: right; }
code { overflow-wrap: anywhere; }
time, .log { color: var(--muted); }
.log { background: var(--subtle); padding: 14px; line-height: 1.8; margin-bottom: 12px; }
@media(max-width: 850px) {
  summary { grid-template-columns: 1fr auto; }
  code { grid-column: 1 / -1; grid-row: 3; }
  time { grid-column: 1 / -1; }
}
</style>
