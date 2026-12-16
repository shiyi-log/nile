<script setup lang="ts">
import { computed, shallowRef } from 'vue'
import { ArrowUpRight, BookOpen, CalendarClock, Check, ChevronDown, Clock3, LoaderCircle, RotateCcw, Send, SlidersHorizontal, Users } from 'lucide-vue-next'
import { claimLabels, type Asset, type FaucetGroup, type RequestData, sender, type TelegramAccount } from '../api'
import AddressBook from './AddressBook.vue'
import ModalPanel from './ModalPanel.vue'
import CopyButton from './CopyButton.vue'
import TokenIcon from './TokenIcon.vue'

const props = defineProps<{
  model: RequestData
  groups: FaucetGroup[]
  addresses: string[]
  accounts: TelegramAccount[]
  busy: string
  standalone: boolean
  cooling: boolean
  canReserve: boolean
  enabled: boolean
  issue: string
  scheduleOnly?: boolean
}>()
const emit = defineEmits<{
  update: [patch: Partial<RequestData>]
  reset: []
  prepare: []
  reserve: []
  login: []
}>()
const options = (Object.keys(claimLabels) as Asset[]).map(id => ({ id, name: claimLabels[id] }))
const selectedGroup = computed(() => props.groups.find(group => group.id === props.model.group))
const picker = shallowRef(false)
const accountPanel = shallowRef(false)
const account = shallowRef('1')
const mode = shallowRef<'bot' | 'standalone'>('bot')
const accountId = shallowRef(String(props.model.accountId ?? 1))
const independent = computed(() => props.accounts.find(item => item.id === (props.model.accountId ?? 1)))
const validId = computed(() => /^[1-9]\d*$/.test(account.value) && Number.isSafeInteger(Number(account.value)))
const number = computed(() => {
  const index = props.addresses.indexOf(props.model.address)
  return index < 0 ? '' : String(index + 1).padStart(3, '0')
})
function openAccount() {
  mode.value = props.model.botAccount == null ? 'standalone' : 'bot'
  account.value = String(props.model.botAccount ?? 1)
  accountId.value = String(props.model.accountId ?? 1)
  accountPanel.value = true
}
function saveAccount() {
  if (mode.value === 'bot' && !validId.value) return
  const selected = props.accounts.find(item => item.id === Number(accountId.value))
  if (mode.value === 'bot') {
    emit('update', { botAccount: Number(account.value), accountId: null })
  } else {
    if (!selected?.address) return
    emit('update', { botAccount: null, accountId: selected.id, address: selected.address })
  }
  accountPanel.value = false
}
</script>

<template>
  <section class="panel form-panel">
    <div class="between">
      <h2><SlidersHorizontal/>领取设置</h2>
      <button type="button" class="link muted" :disabled="!!busy" @click="emit('reset')"><RotateCcw :size="15"/>重置</button>
    </div>
    <fieldset :disabled="!!busy" class="fields">
      <div class="two">
        <label class="field">
          <span>测试网络</span>
          <span class="input network">
            <svg width="23" height="23" viewBox="0 0 26 26" aria-hidden="true">
              <path d="m2 2 17 3 5 4-12.5 15L2 2l12 9 5-6M14 11l10-2m-10 2-2.5 13" stroke="#f03e50" stroke-width="1.8" fill="none" stroke-linejoin="round"/>
            </svg>
            <select aria-label="测试网络" :value="model.network" @change="emit('update', { network: ($event.target as HTMLSelectElement).value as RequestData['network'] })">
              <option value="nile">Nile</option>
              <option value="shasta">Shasta</option>
            </select>
            <ChevronDown :size="17"/>
          </span>
        </label>
        <div class="field">
          <span>发送账号</span>
          <button class="input account" type="button" aria-label="设置发送账号" @click="openAccount">
            <TokenIcon type="telegram" :size="22"/>{{ model.botAccount === null ? (independent?.label || '独立账号') + ' #' + model.accountId : sender(model.botAccount) }}<ChevronDown :size="17"/>
          </button>
        </div>
      </div>
      <div class="field">
        <div class="between">
          <label for="group">领取群组</label>
          <a v-if="selectedGroup" class="link" :href="selectedGroup.url" target="_blank" rel="noreferrer">
            打开群组<ArrowUpRight :size="15"/>
          </a>
        </div>
        <span class="input group-select">
          <Users :size="20"/>
          <select id="group" aria-label="领取群组" :value="model.group" :disabled="!groups.length"
            @change="emit('update', { group: ($event.target as HTMLSelectElement).value as RequestData['group'] })">
            <option v-for="group in groups" :key="group.id" :value="group.id">{{ group.name }}</option>
          </select>
          <ChevronDown :size="17"/>
        </span>
      </div>
      <div class="field">
        <div class="between">
          <div class="actions">
            <label for="address">接收地址</label>
            <span v-if="number" class="number small-number">#{{ number }}</span>
          </div>
          <button v-if="addresses.length && model.botAccount !== null" type="button" class="link" @click="picker = true"><BookOpen :size="16"/>选择地址</button>
        </div>
        <div class="input address">
          <span v-if="number" class="number">#{{ number }}</span>
          <input id="address" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="输入 TRON 测试网公开地址"
            :readonly="model.botAccount === null" :value="model.address"
            @focus="($event.target as HTMLInputElement).select()" @input="emit('update', { address: ($event.target as HTMLInputElement).value.trim() })"/>
          <CopyButton :text="model.address" label="复制接收地址"/>
        </div>
      </div>
      <div class="field">
        <span>领取币种</span>
        <div class="asset-select" role="group" aria-label="领取币种">
          <button v-for="asset in options" :key="asset.id" class="input asset" type="button" :aria-pressed="model.asset === asset.id"
            @click="model.asset !== asset.id && emit('update', { asset: asset.id, below: null })">
            <span v-if="asset.id === 'both'" class="dual">
              <TokenIcon type="trx" :size="22"/><TokenIcon type="usdt" :size="22"/>
            </span>
            <TokenIcon v-else :type="asset.id" :size="23"/>
            {{ asset.name }}
            <span v-if="model.asset === asset.id" class="tick"><Check :size="11" :stroke-width="3"/></span>
          </button>
        </div>
      </div>
      <label v-if="model.asset !== 'both'" class="field">
        <span>余额低于此数量时申请 <small>选填</small></span>
        <span class="input">
          <input inputmode="decimal" placeholder="不限制余额" maxlength="80" :value="model.below ?? ''"
            @input="emit('update', {below: ($event.target as HTMLInputElement).value.trim() || null})"/>
          {{ model.asset.toUpperCase() }}
        </span>
      </label>
      <div v-if="!scheduleOnly">
        <div v-if="issue" class="error" role="alert">{{ issue }}</div>
        <div v-else class="hint"><Clock3 :size="15"/>同一账号在每个网络每种币 24 小时可领一次</div>
        <button class="claim" :class="cooling && canReserve ? 'secondary' : 'primary'" type="button" :disabled="!enabled || cooling || !!busy" @click="emit('prepare')">
          <LoaderCircle v-if="busy" class="spin" :size="19"/><Send v-else :size="18"/>
          {{ busy === 'preflight' ? '正在检查账号…' : busy === 'claim' ? '正在处理申请…' : cooling ? '当前币种冷却中' : '申请测试币' }}
        </button>
        <button v-if="canReserve" type="button" :class="cooling ? 'primary' : 'secondary'" class="claim"
          :disabled="!enabled || !!busy" @click="emit('reserve')">
          <CalendarClock :size="18"/>冷却后自动领取
        </button>
      </div>
    </fieldset>
    <ModalPanel v-if="picker" title="选择接收地址" @close="picker = false">
      <AddressBook :addresses="addresses" :current="model.address" compact @select="emit('update', {address: $event}); picker = false"/>
    </ModalPanel>
    <ModalPanel v-if="accountPanel" title="设置发送账号" @close="accountPanel = false">
      <form @submit.prevent="saveAccount">
        <label class="field">账号来源
          <span class="input">
            <select v-model="mode" aria-label="账号来源">
              <option value="bot">Bot 项目的个人账号</option>
              <option value="standalone">水龙头独立账号</option>
            </select><ChevronDown :size="16"/>
          </span>
        </label>
        <label v-if="mode === 'bot'" class="field account-number">
          个人账号编号
          <span class="input"><input v-model.trim="account" inputmode="numeric" placeholder="填写 Bot 中的个人账号编号"/></span>
          <span class="hint">请填写相邻 Bot 项目的本地账号编号。</span>
        </label>
        <div v-else class="account-number">
          <label class="field">独立账号
            <span class="input">
              <select v-model="accountId" aria-label="独立账号">
                <option v-for="item in accounts" :key="item.id" :value="String(item.id)" :disabled="!item.address">
                  {{ item.label || '独立账号' }} #{{ item.id }}{{ item.address ? '' : '（未绑定地址）' }}
                </option>
              </select><ChevronDown :size="16"/>
            </span>
          </label>
          <p>{{ standalone ? '账号只能使用已绑定的固定地址。更改绑定请到 Telegram 账号页面并再次确认。' : '请先添加 Telegram 账号并绑定固定地址。' }}</p>
          <button class="link" type="button" @click="accountPanel = false; emit('login')">
            {{ standalone ? '管理 Telegram 账号' : '添加 Telegram 账号' }}
          </button>
        </div>
        <div class="modal-actions">
          <button type="button" class="secondary" @click="accountPanel = false">取消</button>
          <button class="primary" :disabled="mode === 'bot' ? !validId : !accounts.some(item => item.id === Number(accountId) && !!item.address)">保存设置</button>
        </div>
      </form>
    </ModalPanel>
  </section>
</template>

<style scoped>
.form-panel,.fields,.field { display: flex; flex-direction: column; }
.form-panel { gap: 26px; }
.fields { gap: 23px; flex: 1; justify-content: space-between; padding: 0; border: 0; min-width: 0; margin: 0; }
.field { gap: 10px; font-size: 14px; font-weight: 550; color: var(--label); min-width: 0; }
.two { display: grid; grid-template-columns: 1fr 1fr; gap: 18px; }
.network, .group-select, .account { position: relative; font-weight: 550; gap: 10px; color: var(--ink); }
.network select, .group-select select { position: absolute; inset: 0; width: 100%; height: 100%; padding-left: 46px; }
.group-select select { padding-right: 36px; text-overflow: ellipsis; }
.group-select > svg:first-child { color: var(--blue); }
.network :deep(.lucide),.account :deep(.lucide),.group-select > svg:last-child { margin-left: auto; color: var(--muted); pointer-events: none; }
.address { padding-right: 8px; gap: 9px; }
.address input { font: 14px/1.3 var(--mono); letter-spacing: -.2px; text-overflow: ellipsis; }
.small-number { display: none; }
.account { overflow-wrap: anywhere; }
.asset-select { display: grid; gap: 12px; grid-template-columns: 1fr 1fr 1.18fr; }
.asset { gap: 9px; height: 54px; justify-content: center; position: relative; overflow: hidden; padding: 0; font-weight: 600; }
.asset[aria-pressed=true] { color: var(--blue); background: var(--tint); border-color: var(--blue); box-shadow: inset 0 0 0 .45px var(--blue); }
.tick { position: absolute; right: 0; top: 0; background: var(--blue); color: white; width: 20px; height: 18px; display: grid; place-items: center; border-bottom-left-radius: 10px; }
.dual { display: flex; align-items: center; }
.dual svg + svg { margin-left: -7px; border-radius: 50%; box-shadow: 0 0 0 1.5px var(--surface); }
.claim { width: 100%; margin-top: 16px; min-height: 49px; }
.account-number { margin-top: 18px; }
.account-number .link { margin-top: 10px; }
small { color: var(--muted); font-weight: normal; }
@media (max-width: 560px) {
  .form-panel { gap: 21px; }
  .fields { gap: 19px; }
  .two { gap: 10px; grid-template-columns: .85fr 1.15fr; }
  .account, .network { padding: 0 9px; font-size: 13px; gap: 6px; }
  .network select { padding-left: 35px; }
  .asset-select { gap: 6px; grid-template-columns: 1fr 1fr 1.3fr; }
  .asset { gap: 4px; flex-direction: column; font-size: 13px; height: 63px; }
  .asset :deep(svg:not(.lucide)) { width: 18px; height: 18px; }
  .address { gap: 2px; padding: 0 5px 0 10px; }
  .address .number { display: none; }
  .small-number { display: inline; }
  .tick { width: 14px; height: 13px; }
  .address input { font-size: clamp(11px, calc((100vw - 113px) / 20), 13px); }
}
@media (min-width: 871px) and (max-width: 980px) {
  .address input { font-size: 12px; }
  .asset { font-size: 13px; gap: 5px; }
}
@media(max-width: 375px) {
  .two { grid-template-columns: 1fr; gap: 15px; }
}
</style>
