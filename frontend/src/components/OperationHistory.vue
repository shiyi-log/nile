<script setup lang="ts">
import { CircleCheck, History, RefreshCw, Trash2 } from 'lucide-vue-next'
import { shallowRef } from 'vue'
import { networks, assets, sender, statuses, type FaucetGroup, type GroupId, type TelegramAccount } from '../api'
import type { Entry } from '../useOperationHistory'
import ClaimDetails from './ClaimDetails.vue'
import HistoryTransactions from './HistoryTransactions.vue'
import ModalPanel from './ModalPanel.vue'

const props = defineProps<{
  entries: Entry[]
  groupById: ReadonlyMap<GroupId, FaucetGroup>
  accounts: TelegramAccount[]
  issue: string
  loading: boolean
  clearing: boolean
}>()
const emit = defineEmits<{ clear: [snapshot: Entry[]]; refresh: [] }>()
const snapshot = shallowRef<Entry[]>()
const sources = { web: '网页', cli: '命令行', scheduled: '定时任务', backfill: '命令行', session: '仅当前标签页' }
function senderLabel(entry: Entry) {
  return sender(entry.data.botAccount, entry.data.accountId,
    props.accounts.find(account => account.id === entry.data.accountId)?.label)
}

function confirmClear() {
  if (!snapshot.value) return
  emit('clear', snapshot.value)
  snapshot.value = undefined
}
</script>

<template>
  <section class="panel history" aria-label="申请记录">
    <div class="between head">
      <h2><History/>申请记录</h2>
      <div class="actions controls">
        <button type="button" class="link" :disabled="loading || clearing" @click="emit('refresh')">
          <RefreshCw :class="{spin: loading}" :size="16"/>刷新
        </button>
        <button type="button" class="link muted" :disabled="!entries.length || loading || clearing" @click="snapshot = entries.slice()">
          <Trash2 :size="16"/>{{ clearing ? '正在清空' : '清空记录' }}
        </button>
      </div>
    </div>
    <p class="hint">显示最近 50 次申请。网页、命令行和定时任务共用本机记录。</p>
    <p v-if="issue" class="error" role="alert">{{ issue }}</p>
    <div v-else-if="loading && !entries.length" class="empty" role="status">正在读取申请记录…</div>
    <div v-else-if="!entries.length" class="empty">暂无申请记录。<a href="#faucet">前往水龙头</a></div>
    <article v-for="entry in entries" :key="entry.id ?? 'session-' + entry.timestamp">
      <div class="meta">
        <time>{{ new Date(entry.timestamp).toLocaleString('zh-CN', { hour12: false }) }}</time>
        <span class="number">{{ sources[entry.source] }}</span>
        <span v-if="entry.source === 'backfill'" class="number">补录</span>
        <span v-if="entry.transactions?.length" class="confirmed"><CircleCheck :size="15"/>链上已确认</span>
      </div>
      <details>
        <summary>
          <strong>{{ networks[entry.data.network] }} · {{ assets[entry.data.asset] }}</strong>
          <code>{{ entry.data.address }}</code>
          <span v-if="entry.transactions?.length" class="link">申请详情</span>
          <span v-else :class="entry.result.status">{{ statuses[entry.result.status] }}</span>
        </summary>
        <div class="log">
          {{ senderLabel(entry) }} {{ entry.data.below ? ' · 余额低于 ' + entry.data.below : '' }}
          <span v-if="groupById.has(entry.data.group)"> · {{ groupById.get(entry.data.group)?.name }}</span>
          <ClaimDetails :result="entry.result" :group="groupById.get(entry.data.group)"/>
        </div>
      </details>
      <HistoryTransactions v-if="entry.transactions?.length" :transactions="entry.transactions" :network="entry.data.network"/>
    </article>
    <ModalPanel v-if="snapshot" title="清空操作记录" @close="snapshot = undefined">
      <p>确认清空当前显示的 {{ snapshot.length }} 条申请记录？共享记录会从本机所有标签页删除，预约和领取冷却时间保持不变。</p>
      <div class="modal-actions">
        <button class="secondary" @click="snapshot = undefined">取消</button>
        <button class="primary" @click="confirmClear">确认清空</button>
      </div>
    </ModalPanel>
  </section>
</template>

<style scoped>
.history { overflow-wrap: anywhere; }
.head, .meta { flex-wrap: wrap; }
.controls { gap: 18px; }
.controls button { min-height: 32px; }
.hint { margin: 8px 0 16px; }
.error { margin-bottom: 14px; }
article { border-top: 1px solid var(--line); padding: 18px 0; font-size: 14px; }
article:last-of-type { padding-bottom: 0; }
.meta, .confirmed { display: flex; align-items: center; gap: 8px; font-size: 13px; }
.meta { margin-bottom: 8px; }
.confirmed { color: var(--green); background: var(--green-tint); border-radius: 6px; padding: 4px 8px; gap: 5px; margin-left: auto; }
summary { display: grid; grid-template-columns: auto 1fr auto; gap: 10px 24px; align-items: center; padding: 5px 0; cursor: pointer; }
summary span { text-align: right; }
summary:hover strong { color: var(--blue); }
time, .log { color: var(--muted); }
.log { background: var(--subtle); border-radius: 10px; padding: 14px; line-height: 1.8; margin-top: 12px; }
@media(max-width: 850px) {
  summary { grid-template-columns: 1fr auto; gap: 8px; }
  code { grid-column: 1 / -1; grid-row: 2; }
  .controls { gap: 12px; }
}
</style>
