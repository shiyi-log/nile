<script setup lang="ts">
import { computed, shallowRef } from 'vue'
import { CheckCircle2, ChevronRight, KeyRound, LogIn, PencilLine, Plus, Users } from 'lucide-vue-next'
import { assets, coins, networks, type Network, type TelegramAccount } from '../api'
import CopyButton from './CopyButton.vue'
import TelegramBindingEditor from './TelegramBindingEditor.vue'
import TokenIcon from './TokenIcon.vue'

const props = defineProps<{
  accounts: TelegramAccount[]
  addresses: string[]
  selected?: number | null
  now: number
  network: Network
  busy: boolean
}>()
const emit = defineEmits<{
  add: []
  login: [accountId: number]
  select: [accountId: number]
  changed: []
  settings: []
}>()
const editingId = shallowRef<number>()
const editing = computed(() => props.accounts.find(account => account.id === editingId.value))
const numbers = computed(() => new Map(props.addresses.map((address, index) => [address, String(index + 1).padStart(3, '0')])))

function countdown(until: number) {
  const remaining = Math.max(0, until - props.now)
  if (!remaining) return '可申请'
  return [Math.floor(remaining / 3600), Math.floor(remaining / 60) % 60, remaining % 60]
    .map(part => String(part).padStart(2, '0')).join(':')
}

function saved() {
  editingId.value = undefined
  emit('changed')
}
</script>

<template>
  <section class="panel accounts" aria-label="Telegram 账号管理">
    <div class="between account-head">
      <h2><Users/>独立账号 <span class="number">{{ accounts.length }}</span></h2>
      <div class="actions tools">
        <button class="link" type="button" :disabled="busy" @click="emit('settings')"><KeyRound :size="16"/>API 设置</button>
        <button class="primary" type="button" :disabled="busy" @click="emit('add')"><Plus :size="17"/>添加账号</button>
      </div>
    </div>
    <p class="hint">按当前网络 {{ networks[network] }} 显示冷却时间。每个账号使用自己的固定领币地址，切换账号不会自动发送指令。</p>
    <div v-if="!accounts.length" class="empty">暂无独立账号。点击「添加账号」登录 Telegram 并选择固定领币地址。</div>
    <article v-for="account in accounts" :key="account.id" :data-account-id="account.id">
      <div class="identity">
        <div class="name">
          <TokenIcon type="telegram" :size="25"/>
          <strong>{{ account.label || '独立账号' }}</strong>
          <span class="number">#{{ account.id }}</span>
          <span v-if="selected === account.id" class="selected"><CheckCircle2 :size="14"/>当前使用</span>
        </div>
        <div v-if="account.address" class="address">
          <span v-if="numbers.has(account.address)" class="wallet">#{{ numbers.get(account.address) }}</span>
          <code>{{ account.address }}</code>
          <CopyButton :text="account.address" :label="'复制账号 #' + account.id + ' 固定领币地址'"/>
        </div>
        <p v-else class="error">未绑定领币地址，请先绑定再申请。</p>
      </div>
      <div class="cooldowns" :aria-label="networks[network] + ' 冷却时间'">
        <div v-for="coin in coins" :key="coin" class="coin">
          <TokenIcon :type="coin" :size="19"/>
          <span>{{ assets[coin] }}</span>
          <time v-if="account.cooldowns[network][coin] > now"
            :title="'冷却结束 ' + new Date(account.cooldowns[network][coin] * 1000).toLocaleString('zh-CN', { hour12: false })">
            {{ countdown(account.cooldowns[network][coin]) }}
          </time>
          <span v-else class="ready">{{ account.address ? '可申请' : '无冷却' }}</span>
        </div>
      </div>
      <div class="options">
        <button type="button" class="link" :disabled="busy" @click="editingId = account.id">
          <PencilLine :size="15"/>{{ account.address ? '编辑绑定' : '绑定地址' }}
        </button>
        <button type="button" class="link muted" :disabled="busy" @click="emit('login', account.id)">
          <LogIn :size="15"/>重新登录
        </button>
        <button type="button" class="secondary use" :disabled="busy || !account.address" @click="emit('select', account.id)">
          {{ selected === account.id ? '前往水龙头' : '使用此账号' }}<ChevronRight :size="16"/>
        </button>
      </div>
    </article>
  </section>
  <TelegramBindingEditor v-if="editing" :key="editing.id" :account="editing" :addresses="addresses"
    :busy="busy" @changed="saved" @close="editingId = undefined"/>
</template>

<style scoped>
.accounts { container-type: inline-size; }
.account-head, .name, .options { flex-wrap: wrap; }
.tools { gap: 18px; }
.primary { padding: 10px 16px; min-height: 40px; font-size: 14px; }
.hint { margin: 14px 0 20px; }
article {
  display: grid; grid-template-columns: minmax(0, 1fr) 163px auto; align-items: center; gap: 20px;
  padding: 22px 0; border-top: 1px solid var(--line);
}
article:last-child { padding-bottom: 0; }
.identity { min-width: 0; }
.name, .selected, .address, .options { display: flex; align-items: center; gap: 9px; }
.name strong { font-size: 16px; overflow-wrap: anywhere; }
.selected { gap: 4px; font-size: 12px; color: var(--green); }
.address { margin-top: 7px; color: var(--label); }
.wallet { font-size: 13px; color: var(--muted); }
code { font-size: 13px; overflow-wrap: anywhere; line-height: 1.5; }
.cooldowns { display: grid; gap: 12px; }
.coin { display: grid; grid-template-columns: auto 1fr auto; align-items: center; gap: 7px; font-weight: 550; font-size: 13px; }
time { font-variant-numeric: tabular-nums; color: var(--label); }
.ready { color: var(--green); }
.options { gap: 16px; }
.options .link, .tools .link { min-height: 36px; }
.use { font-size: 13px; gap: 4px; min-height: 38px; padding: 9px 11px; }
@container(max-width: 920px) {
  article { grid-template-columns: minmax(0,1fr) 163px; gap: 10px 20px; }
  .options { grid-column: 1 / -1; }
  .use { margin-left: auto; }
}
@container(max-width: 590px) {
  article { grid-template-columns: minmax(0,1fr); padding-block: 18px; gap: 12px; }
  .cooldowns { grid-template-columns: 1fr 1fr; background: var(--subtle); padding: 11px 12px; border-radius: 10px; gap: 18px; }
  .options { gap: 12px; }
  .options .link, .use { font-size: 12px; gap: 4px; }
  .address { gap: 6px; }
  code { font-size: 12px; }
}
@container(max-width: 390px) {
  .account-head { gap: 12px; }
  .tools { flex: 1; justify-content: space-between; }
  .tools .primary { padding: 9px 11px; white-space: nowrap; }
  .coin { grid-template-columns: auto 1fr; gap: 4px 7px; }
  .coin :last-child { grid-column: 2; }
}
@container(max-width: 300px) {
  .use { width: 100%; }
}
</style>
