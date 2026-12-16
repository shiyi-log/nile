<script setup lang="ts">
import { ArrowUpRight } from 'lucide-vue-next'
import { assets, type HistoryTransaction, type Network } from '../api'
import CopyButton from './CopyButton.vue'
import TokenIcon from './TokenIcon.vue'

defineProps<{ transactions: HistoryTransaction[]; network: Network }>()

function formatAmount(amount: string) {
  // 金额使用十进制字符串分组，避免转换成浮点数时丢失精度。
  const [integer, decimal] = amount.split('.')
  return BigInt(integer).toLocaleString('en-US') + (decimal ? '.' + decimal : '')
}
</script>

<template>
  <ul aria-label="链上到账明细">
    <li v-for="tx in transactions" :key="tx.txid">
      <div class="receipt">
        <TokenIcon :type="tx.asset" :size="26"/>
        <strong>{{ formatAmount(tx.amount) }} {{ assets[tx.asset] }}</strong>
        <time :datetime="new Date(tx.timestamp).toISOString()">到账 {{ new Date(tx.timestamp).toLocaleString('zh-CN', { hour12: false }) }}</time>
      </div>
      <div class="hash">
        <a :href="'https://' + network + '.tronscan.org/#/transaction/' + tx.txid" target="_blank" rel="noreferrer"
          :title="'在 Tronscan 查看 ' + assets[tx.asset] + ' 交易'">
          <code>{{ tx.txid }}</code><ArrowUpRight :size="15"/>
        </a>
        <CopyButton :text="tx.txid" :label="'复制 ' + assets[tx.asset] + ' 交易哈希'"/>
      </div>
    </li>
  </ul>
</template>

<style scoped>
ul { padding: 0 18px; margin: 12px 0 0; list-style: none; border-radius: 12px; background: var(--subtle); }
li { display: grid; grid-template-columns: minmax(220px, 1fr) minmax(0, 2.4fr); gap: 12px; padding: 15px 0; align-items: center; }
li + li { border-top: 1px solid var(--line); }
.receipt { display: grid; grid-template-columns: auto minmax(0, 1fr); gap: 4px 10px; align-items: center; }
.receipt > svg { grid-row: span 2; }
strong { font-size: 16px; font-variant-numeric: tabular-nums; }
time { font-size: 12px; color: var(--muted); }
.hash, .hash a { display: flex; align-items: center; gap: 6px; }
.hash { justify-content: space-between; }
.hash a:hover { text-decoration: underline; }
code { font-size: 13px; line-height: 1.5; overflow-wrap: anywhere; }
@media(max-width: 980px) {
  li { grid-template-columns: minmax(0, 1fr); gap: 10px; }
  ul { padding-inline: 12px; }
  code { font-size: 12px; }
}
</style>
