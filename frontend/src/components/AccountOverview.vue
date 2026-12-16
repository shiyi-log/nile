<script setup lang="ts">
import { computed } from 'vue'
import { ArrowUpRight, RefreshCw, SquareTerminal, Wallet } from 'lucide-vue-next'
import { assets, claimLabels, coins, commandCoin, type Asset, type Balances, type Coin, type FaucetGroup } from '../api'
import CopyButton from './CopyButton.vue'
import TokenIcon from './TokenIcon.vue'

const props = defineProps<{
  group?: FaucetGroup
  amounts?: Balances
  checking: boolean
  disabled: boolean
  canApply: boolean
  issue: string
  remaining: Record<Coin, number>
  commands: string[]
  asset: Asset
}>()
defineEmits<{ check: [] }>()
const rows = computed(() => props.commands.map(text => {
  const [verb, address] = text.split(' ')
  return { verb, address, text, coin: commandCoin(text) }
}))

function countdown(seconds: number) {
  const minutes = Math.floor(seconds / 60)
  return [Math.floor(minutes / 60), minutes % 60, seconds % 60].map(n => String(n).padStart(2, '0')).join(':')
}
</script>

<template>
  <section class="panel balances">
    <div class="between">
      <h2><Wallet/>钱包余额</h2>
      <button type="button" class="link" :disabled="checking || disabled" @click="$emit('check')">
        <RefreshCw :class="{spin: checking}" :size="15"/>{{ checking ? '查询中' : '查询余额' }}
      </button>
    </div>
    <div class="balance-rows">
      <div v-for="coin in coins" :key="coin" class="balance-row">
        <span class="token"><TokenIcon :type="coin" :size="32"/>{{ assets[coin] }}</span>
        <span class="amount" :class="{unknown: !amounts}" :title="amounts ? amounts[coin] : '点击查询余额读取链上数据'">
          {{ amounts ? amounts[coin] : checking ? '…' : '—' }}
        </span>
        <span v-if="remaining[coin] > 0" class="badge cooling">冷却 {{ countdown(remaining[coin]) }}</span>
        <span v-else-if="group && canApply" class="badge" title="本机未记录冷却，手动申请的额度以 TronFAQ 回复为准"><i/>可申请</span>
        <span v-else class="hint">待更新</span>
      </div>
    </div>
    <div v-if="issue" class="error" role="alert">{{ issue }}</div>
  </section>

  <section class="panel preview">
    <div class="between">
      <h2><SquareTerminal/>指令预览</h2>
      <span class="mode">{{ claimLabels[asset] }}<template v-if="commands.length"> · {{ commands.length }} 条指令</template></span>
    </div>
    <div class="terminal" aria-live="polite">
      <div v-for="row in rows" :key="row.verb" class="command">
        <div class="between">
          <span class="kind"><TokenIcon :type="row.coin" :size="17"/>{{ claimLabels[row.coin] }}</span>
          <CopyButton :text="row.text" :label="'复制 ' + row.verb + ' 指令'"/>
        </div>
        <code><b>{{ row.verb }}</b> {{ row.address }}</code>
      </div>
      <span v-if="!rows.length" class="prompt">输入有效地址后显示领取指令</span>
    </div>
    <div class="destination" v-if="group">
      <TokenIcon type="telegram" :size="17"/>
      <span>目标群组</span>
      <a :href="group.url" target="_blank" rel="noopener noreferrer">{{ group.name }}<ArrowUpRight :size="15"/></a>
    </div>
  </section>
</template>

<style scoped>
.balances, .preview { display: flex; flex-direction: column; justify-content: space-between; gap: 15px; }
.balance-row { display: flex; align-items: center; gap: 12px; padding: 13px 0; }
.balance-row + .balance-row { border-top: 1px solid var(--line); padding-top: 19px; padding-bottom: 2px; }
.balance-row:first-child { padding-bottom: 19px; }
.token { display: inline-flex; gap: 12px; align-items: center; font-weight: 650; min-width: 100px; }
.amount { font-size: 19px; font-weight: 650; overflow-wrap: anywhere; font-variant-numeric: tabular-nums; }
.unknown { font-weight: 500; color: var(--muted); }
.badge { margin-left: auto; font-size: 12px; color: var(--green); padding: 5px 10px; background: var(--green-tint); display: inline-flex; gap: 6px; align-items: center; border-radius: 20px; white-space: nowrap; }
.badge i { width: 6px; height: 6px; border-radius: 50%; background: #18b883; }
.cooling { background: var(--tint); color: var(--blue); font-variant-numeric: tabular-nums; }
.preview { gap: 18px; container-type: inline-size; }
.mode { color: var(--blue); background: var(--tint); border-radius: 7px; padding: 5px 9px; font-size: 12px; font-weight: 550; }
.terminal { padding: 10px 17px 14px; color: #d9e6fa; background: var(--terminal); border-radius: 12px; font-size: 13px; }
.prompt { color: #9bacc9; display: block; text-align: center; padding: 30px 0; }
.kind { display: flex; align-items: center; gap: 7px; font-weight: 600; color: #f3f8ff; }
.command + .command { border-top: 1px solid #ffffff24; padding-top: 7px; margin-top: 10px; }
.command code { display: block; overflow-wrap: anywhere; line-height: 1.6; font-size: clamp(12px, 1.06vw, 14px); letter-spacing: -.2px; }
.command b { color: #6cdafa; font-weight: 600; }
.command :deep(.icon-button) { color: #a9bcd5; margin-right: -6px; }
.command :deep(.icon-button:hover) { color: #fff; background: #ffffff1c; }
.destination { display: flex; align-items: center; gap: 7px; color: var(--muted); font-size: 13px; flex-wrap: wrap; }
.destination a { color: var(--label); display: inline-flex; align-items: center; gap: 4px; margin-left: auto; }
.destination a:hover { color: var(--blue); }
@container (max-width: 398px) {
  .command code { font-size: 12px; }
}
@container (max-width: 355px) { .command b { display: block; } }
@media(max-width: 540px) {
  .destination { font-size: 12px; gap: 4px; }
  .destination span { display: none; }
  .destination a { margin-left: 1px; }
  .token { min-width: 77px; font-size: 14px; gap: 8px; }
  .token svg { width: 26px; }
  .balance-row { gap: 6px; }
  .amount { font-size: 16px; }
  .badge { font-size: 11px; padding: 4px 7px; }
  .terminal { padding: 9px 12px 13px; }
}
</style>
