<script setup lang="ts">
import { computed, onBeforeUnmount, shallowRef, useTemplateRef, watch } from 'vue'
import {
  ArrowUpRight, BookUser, CalendarClock, CircleQuestionMark, Droplets, History, Info, LoaderCircle,
  KeyRound, LogIn, LogOut, Menu, Moon, Send, ShieldCheck, Sun, X,
} from '@lucide/vue'
import { assets, claimLabels, commandCoin, networks, sender, statuses, type AccountPanel, type TelegramAccount } from './api'
import { useFaucet } from './useFaucet'
import FaucetForm from './components/FaucetForm.vue'
import AccountOverview from './components/AccountOverview.vue'
import AddressBook from './components/AddressBook.vue'
import ClaimDetails from './components/ClaimDetails.vue'
import OperationHistory from './components/OperationHistory.vue'
import WaterArtwork from './components/WaterArtwork.vue'
import ModalPanel from './components/ModalPanel.vue'
import TelegramPanel from './components/TelegramPanel.vue'
import ScheduledClaim from './components/ScheduledClaim.vue'
import ScheduleSettings from './components/ScheduleSettings.vue'
import TelegramAccounts from './components/TelegramAccounts.vue'

defineProps<{ adminName: string | null; signingOut: boolean; logoutIssue: string }>()
defineEmits<{ logout: [] }>()

const {
  selection, busy, serviceError, refresh, reset, settings, addressList, groups, groupById, update, prepare, submit,
  confirmation, cooling, remaining, commands, issue, usable, canApply, cooldownIssue, warning, check, balanceIssue,
  amounts, checking, latest, history, clearHistory, refreshHistory, historyIssue, loadingHistory, clearingHistory,
  activeJobs, endedJobs, now, dueAt, canConfirm, cancelSchedule,
} = useFaucet()

const tabs = [
  { id: 'faucet', name: '水龙头', icon: Droplets, title: '测试币水龙头', note: '为 TRON 测试网地址领取 TRX 和 USDT' },
  { id: 'addresses', name: '地址簿', icon: BookUser, title: '地址簿', note: '选择一个公开地址，返回水龙头继续操作' },
  { id: 'schedule', name: '定时任务', icon: CalendarClock, title: '定时任务', note: '可添加多个任务，每 25 小时循环，直到手动停止' },
  { id: 'history', name: '操作记录', icon: History, title: '操作记录', note: '查看申请结果与已结束的定时任务' },
  { id: 'accounts', name: 'Telegram 账号', icon: Send, title: 'Telegram 账号', note: '固定每个账号的领币地址和独立冷却时间' },
]
const current = () => tabs.find(tab => '#' + tab.id === location.hash) ?? tabs[0]
const tab = shallowRef(current())
const scheduling = computed(() => tab.value.id === 'schedule')
const managingAccounts = computed(() => tab.value.id === 'accounts')
const sidebarOpen = shallowRef(false)
function navigate() {
  tab.value = current()
  sidebarOpen.value = false
  if (scheduling.value || tab.value.id === 'history') void refresh()
  window.scrollTo(0, 0)
}
window.addEventListener('hashchange', navigate)
onBeforeUnmount(() => window.removeEventListener('hashchange', navigate))
function selectAddress(address: string) {
  if (busy.value) return
  update({ address })
  location.hash = 'faucet'
}

const help = shallowRef(false)
const accountPanel = shallowRef<AccountPanel>()
const accountToLogin = shallowRef<TelegramAccount>()
const chosenAccount = computed(() => settings.value?.accounts.find(account =>
  selection.value.botAccount === null && account.id === selection.value.accountId))
function addTelegramAccount() {
  accountToLogin.value = undefined
  accountPanel.value = 'login'
}
function reloginTelegramAccount(id: number) {
  accountToLogin.value = settings.value?.accounts.find(account => account.id === id)
  accountPanel.value = 'login'
}
function selectTelegramAccount(id: number) {
  const account = settings.value?.accounts.find(item => item.id === id)
  if (!account?.address) return
  update({ botAccount: null, accountId: id, address: account.address })
  location.hash = 'faucet'
}
async function useTelegramAccount(id: number) {
  accountPanel.value = undefined
  await refresh()
  selectTelegramAccount(id)
}
function openTelegramSettings() {
  accountToLogin.value = undefined
  accountPanel.value = 'settings'
}
function openAccountManager() {
  accountPanel.value = undefined
  location.hash = 'accounts'
}
function senderLabel(accountId: number | null | undefined, botAccount: number | null) {
  return botAccount === null
    ? sender(null, accountId, settings.value?.accounts.find(item => item.id === accountId)?.label)
    : sender(botAccount)
}
const resultPanel = useTemplateRef('resultPanel')
watch(latest, () => resultPanel.value?.scrollIntoView({ block: 'nearest' }), { flush: 'post' })
const dark = shallowRef(false)
try { dark.value = localStorage.getItem('nile.theme') === 'dark' } catch { /* 使用默认主题。 */ }
watch(dark, (enabled) => {
  const theme = enabled ? 'dark' : 'light'
  document.documentElement.dataset.theme = theme
  try { localStorage.setItem('nile.theme', theme) } catch { /* 浏览器禁用存储时仍可切换主题。 */ }
}, { immediate: true })
const explorer = computed(() => 'https://' + selection.value.network + '.tronscan.org/' +
  (commands.value.length ? '#/address/' + selection.value.address : ''))
</script>

<template>
  <div class="app-frame">
    <button v-if="sidebarOpen" class="sidebar-scrim" aria-label="关闭侧边栏" @click="sidebarOpen = false"/>
    <aside id="app-sidebar" class="sidebar" :class="{ open: sidebarOpen }">
      <a class="brand" href="#faucet"><img src="/drop.svg" alt="" width="37" height="42"/>Nile Faucet</a>
      <p class="sidebar-caption">TRON 测试网工具</p>
      <nav aria-label="主导航">
        <a v-for="item in tabs" :key="item.id" :href="'#' + item.id" :aria-current="item.id === tab.id ? 'page' : undefined">
          <component :is="item.icon" :size="19"/><span>{{ item.name }}</span>
        </a>
      </nav>
      <div class="sidebar-bottom">
        <div class="sidebar-account">
          <span class="online" :class="{offline: serviceError || !settings}">
            <i/>{{ adminName ? (serviceError ? '服务离线' : settings ? '服务在线' : '连接中') : (serviceError ? '本地服务离线' : settings ? '本地服务在线' : '连接中') }}
          </span>
          <strong>{{ chosenAccount?.label || sender(selection.botAccount, selection.accountId) }}</strong>
          <code v-if="chosenAccount?.address">{{ chosenAccount.address }}</code>
        </div>
        <button class="sidebar-action" type="button" :disabled="!!busy" @click="addTelegramAccount"><LogIn :size="17"/>{{ adminName ? '添加 Telegram 账号' : '账号登录' }}</button>
        <button class="sidebar-action" type="button" :disabled="!!busy" @click="openTelegramSettings"><KeyRound :size="17"/>API 设置</button>
        <button class="sidebar-action" type="button" @click="help = true"><CircleQuestionMark :size="17"/>使用说明</button>
        <button class="sidebar-action" type="button" @click="dark = !dark"><Sun v-if="dark" :size="17"/><Moon v-else :size="17"/>{{ dark ? '切换浅色模式' : '切换深色模式' }}</button>
        <button v-if="adminName" class="sidebar-action logout" type="button" :disabled="signingOut" @click="$emit('logout')">
          <LogOut :size="17"/>{{ signingOut ? '正在退出…' : '退出登录' }}
        </button>
        <p v-if="logoutIssue" class="error" role="alert">{{ logoutIssue }}</p>
      </div>
    </aside>
    <div class="main-column">
      <header class="topbar">
        <button type="button" class="icon-button mobile-menu" aria-label="打开侧边栏" aria-controls="app-sidebar"
          :aria-expanded="sidebarOpen" @click="sidebarOpen = !sidebarOpen">
          <X v-if="sidebarOpen" :size="22"/><Menu v-else :size="22"/>
        </button>
        <a class="mobile-brand" href="#faucet"><img src="/drop.svg" alt="" width="29" height="32"/>Nile Faucet</a>
        <span class="page-context">{{ tab.title }}</span>
      </header>
      <main class="shell">
    <WaterArtwork/>
    <div class="shell content">
      <div class="title">
        <h1>{{ tab.title }}</h1>
        <p>{{ tab.note }}</p>
        <div v-if="tab.id === 'faucet'" class="actions shortcuts">
          <a href="#history"><History :size="16"/>查看操作记录</a>
          <a href="#schedule"><CalendarClock :size="16"/>{{ activeJobs.length ? '管理定时任务（' + activeJobs.length + '）' : '设置定时任务' }}</a>
        </div>
      </div>
      <div v-if="serviceError" role="alert" class="notice error between">
        {{ serviceError }}
        <button class="link" @click="refresh">重新连接</button>
      </div>
      <div v-if="busy" class="notice actions" role="status">
        <LoaderCircle class="spin" :size="18"/>
        {{ busy === 'claim' ? '申请处理中。发送后将观察约 90 秒的余额变化，请勿重复发送。' : busy === 'schedule' ? '正在更新预约…' : '正在本地检查发送账号…' }}
      </div>
      <template v-if="tab.id === 'faucet' || scheduling">
        <ScheduledClaim v-for="job in (scheduling ? activeJobs : activeJobs.slice(0, 1))" :key="job.id"
          :job="job" :group="groupById.get(job.group)" :number="addressList.indexOf(job.address) + 1"
          :busy="!!busy" @cancel="cancelSchedule"/>
        <h2 v-if="scheduling" class="new-task">添加定时任务</h2>
        <div class="workspace">
          <FaucetForm :model="selection" :groups="groups" :addresses="addressList" :accounts="settings?.accounts ?? []" :enabled="canApply" :busy="busy"
            :schedule-only="scheduling"
            :cooling="cooling" :can-reserve="!!dueAt" :standalone="!!settings?.accounts.length" :issue="issue || cooldownIssue || warning"
            @update="update" @reset="reset" @prepare="prepare()" @reserve="prepare(true)" @login="openAccountManager"/>
          <ScheduleSettings v-if="scheduling" :now="now" :earliest="dueAt" :enabled="canApply" :busy="!!busy"
            :issue="issue || cooldownIssue || warning" @prepare="prepare(true, $event)"/>
          <div v-else class="overview">
            <AccountOverview :group="serviceError ? undefined : groupById.get(selection.group)" :amounts="amounts" :checking="checking"
              :remaining="remaining" :commands="commands" :asset="selection.asset" :can-apply="canApply" :disabled="!usable || !!busy" :issue="balanceIssue" @check="check"/>
          </div>
        </div>
        <div v-if="latest && !scheduling" ref="resultPanel" role="status" class="panel result">
          <strong :class="latest.result.status">{{ statuses[latest.result.status] }}</strong>
          <span> · {{ senderLabel(latest.data.accountId, latest.data.botAccount) }} · {{ groupById.get(latest.data.group)?.name }}</span>
          <ClaimDetails :result="latest.result" :group="groupById.get(latest.data.group)"/>
          <p v-if="latest.source === 'session'">本机保存结果未确认，已在当前标签页保留记录。</p>
        </div>
        <footer class="between">
          <span class="hint"><ShieldCheck :size="16"/>测试币仅用于开发测试，无实际价值</span>
          <div class="actions">
            <a href="https://developers.tron.network/docs/getting-testnet-tokens-on-tron" target="_blank" rel="noreferrer">领币文档<ArrowUpRight :size="14"/></a>
            <a :href="explorer" target="_blank" rel="noreferrer">区块浏览器<ArrowUpRight :size="14"/></a>
          </div>
        </footer>
      </template>
      <template v-else-if="tab.id === 'addresses'">
        <AddressBook :addresses="addressList" :current="selection.address" @select="selectAddress"/>
      </template>
      <template v-else-if="tab.id === 'history'">
        <details v-if="endedJobs.length" class="finished-tasks">
          <summary>已结束的定时任务（{{ endedJobs.length }}）</summary>
          <ScheduledClaim v-for="job in endedJobs" :key="job.id" :job="job" :group="groupById.get(job.group)"
            :number="addressList.indexOf(job.address) + 1" :busy="!!busy" read-only/>
        </details>
        <OperationHistory :entries="history" :group-by-id="groupById" :issue="historyIssue"
          :accounts="settings?.accounts ?? []" :loading="loadingHistory" :clearing="clearingHistory"
          @clear="clearHistory" @refresh="refreshHistory"/>
      </template>
      <TelegramAccounts v-else :accounts="settings?.accounts ?? []" :addresses="addressList"
        :selected="selection.botAccount === null ? selection.accountId : null" :now="now" :network="selection.network"
        :busy="!!busy" @add="addTelegramAccount" @settings="openTelegramSettings"
        @login="reloginTelegramAccount" @select="selectTelegramAccount" @changed="refresh"/>
    </div>
  </main>

  <TelegramPanel v-if="accountPanel" :initial="accountPanel" :addresses="addressList" :account="accountToLogin"
    @close="accountPanel = undefined" @logged-in="refresh" @use-account="useTelegramAccount"/>
  <ModalPanel v-if="confirmation" :title="confirmation.dueAt ? '确认定时任务' : '确认发送领取指令'" @close="confirmation = undefined">
    <p class="confirm-note"><Info :size="18"/>请确认发送账号已加入所选群组并设置了 Telegram 用户名。发送后，群成员能看到你的个人账号和接收地址。</p>
    <dl>
      <dt>测试网络</dt><dd>{{ networks[confirmation.data.network] }}</dd>
      <dt>发送账号</dt><dd>{{ senderLabel(confirmation.data.accountId, confirmation.data.botAccount) }}</dd>
      <dt>目标群组</dt><dd>{{ groupById.get(confirmation.data.group)?.name }}</dd>
      <dt>领取方式</dt><dd>{{ claimLabels[confirmation.data.asset] }}</dd>
      <template v-if="confirmation.dueAt">
        <dt>执行频率</dt><dd><strong>每 25 小时，直到手动停止</strong></dd>
        <dt>首次执行</dt>
        <dd>{{ new Date(confirmation.dueAt * 1000).toLocaleString('zh-CN', { hour12: false }) }}</dd>
      </template>
      <template v-if="confirmation.data.below">
        <dt>申请条件</dt><dd>余额低于 {{ confirmation.data.below }} {{ assets[confirmation.data.asset] }}</dd>
      </template>
    </dl>
    <div v-for="cmd in confirmation.commands" :key="cmd" class="confirm-command">
      <strong>{{ claimLabels[commandCoin(cmd)] }}</strong> {{ cmd }}
    </div>
    <p>{{ confirmation.message }}</p>
    <p v-if="confirmation.dueAt">每轮按以上账号、地址和群组申请。延迟超过 4 小时会跳过该轮。可在「定时任务」中单独停止。</p>
    <p v-else-if="confirmation.data.asset === 'both' && (remaining.trx || remaining.usdt)">
      {{ remaining.trx ? 'TRX' : 'USDT' }} 仍在冷却，脚本将按发送时的冷却状态跳过相应指令。
    </p>
    <p v-if="!canConfirm" class="error">当前无法提交，请关闭窗口后检查本地服务和冷却状态。</p>
    <div class="modal-actions">
      <button type="button" class="secondary" @click="confirmation = undefined">取消</button>
      <button type="button" class="primary" :disabled="!canConfirm || !!busy" @click="submit">
        <template v-if="confirmation.dueAt"><CalendarClock :size="16"/>确认预约</template>
        <template v-else><Send :size="16"/>确认发送</template>
      </button>
    </div>
  </ModalPanel>
  <ModalPanel v-if="help" title="使用说明" @close="help = false">
    <h3>Telegram 独立账号</h3>
    <p>在「API 设置」填写自己的 Telegram API ID 和 API Hash，再通过「账号登录」完成验证。登录成功后可选择「使用独立账号」。复用本机 Bot 个人账号时无需另行登录。</p>
    <h3>群组发言要求</h3>
    <p>请先在 Telegram 设置中填写用户名（@username），只填写昵称无法通过群验证。如果 Group Help 已提示禁言，请设置用户名后回到群里，点击自己那条提示下的「Done」。如已收到 TronFAQ 的发放回复，请先查询余额，避免重复申请。</p>
    <h3>地址与余额</h3>
    <p>从地址簿选择测试钱包，或粘贴公开地址。点击「查询余额」才会查询所选网络上的 TRX 与 USDT。请勿输入私钥、助记词或主网地址。</p>
    <h3>领取流程</h3>
    <p>在「领取群组」选择英文群或中文 1、2 群，点「打开群组」用发送账号加入。点击「申请测试币」只检查本地账号，确认发送后才会尝试在所选群里发布指令。双币模式先申请 TRX，再申请 USDT。首条发送失败时停止，不会自动换群。</p>
    <h3>冷却与结果</h3>
    <p>同一 Telegram 账号在每个网络中，每种币 24 小时可领取一次。更换群组或接收地址不会重置冷却。双币领取会跳过冷却中的币种。手动在群内领取的记录不会自动同步，「可申请」仅代表本机没有冷却记录。实际额度以 TronFAQ 回复为准。</p>
  </ModalPanel>
    </div>
  </div>
</template>

<style scoped>
.new-task { margin: 24px 0 14px; font-size: 18px; }
.finished-tasks { margin-bottom: 18px; }
.finished-tasks summary { font-size: 14px; cursor: pointer; padding-block: 10px; color: var(--label); }
.app-frame { min-height: 100vh; }
.sidebar {
  position: fixed; inset: 0 auto 0 0; z-index: 30; width: 246px; height: 100vh; height: 100dvh;
  min-height: 0; overflow-y: auto; padding: 23px 16px 17px;
  display: flex; flex-direction: column; background: var(--surface); border-right: 1px solid var(--line);
}
.brand { color: var(--ink); display: flex; align-items: center; gap: 9px; padding: 1px 10px; font-size: 22px; font-weight: 760; letter-spacing: -.7px; }
.sidebar-caption { margin: 25px 13px 11px; color: var(--muted); font-size: 12px; }
.sidebar nav { display: grid; gap: 5px; }
.sidebar nav a,.sidebar-action { display: flex; align-items: center; gap: 12px; min-height: 44px; border-radius: 9px; padding: 0 12px; color: var(--label); font-size: 14px; font-weight: 540; transition: background-color .15s,color .15s; }
.sidebar nav a:hover,.sidebar-action:hover { color: var(--blue); background: var(--subtle); }
.sidebar nav a[aria-current="page"] { color: var(--blue); background: var(--tint); font-weight: 640; }
.sidebar nav svg { flex-shrink: 0; }
.sidebar-bottom { margin-top: auto; display: grid; gap: 3px; }
.sidebar-account { padding: 12px; border-radius: 10px; background: var(--subtle); display: grid; gap: 8px; min-width: 0; }
.online { display: flex; align-items: center; gap: 8px; color: var(--muted); font-size: 12px; }
.online i { width: 7px; height: 7px; background: #12b87e; border-radius: 50%; box-shadow: 0 0 0 4px #0fc98417; }
.offline i { background: #d79c40; box-shadow: none; }
.sidebar-account strong { font-size: 14px; overflow-wrap: anywhere; }
.sidebar-account code { color: var(--muted); font-size: 11px; overflow-wrap: anywhere; }
.sidebar-action { width: 100%; border: 0; text-align: left; background: transparent; cursor: pointer; font-weight: 450; }
.logout { margin-top: 4px; border-top: 1px solid var(--line); border-radius: 0; }
.main-column { min-height: 100vh; margin-left: 246px; }
.topbar { min-height: 54px; display: flex; align-items: center; gap: 12px; padding: 0 30px; background: #ffffffbd; border-bottom: 1px solid var(--line); backdrop-filter: blur(14px); }
:root[data-theme="dark"] .topbar { background: #111f35eb; }
.page-context { color: var(--muted); font-size: 13px; }
.mobile-menu,.mobile-brand { display: none; }
main { position: relative; }
main.shell { width: min(1200px, 96%); margin-inline: auto; }
.content { position: relative; padding-bottom: 34px; }
.title { height: 164px; display: flex; flex-direction: column; justify-content: center; gap: 10px; }
h1 { font-size: 34px; line-height: 1.3; font-weight: 700; letter-spacing: -.9px; margin: 0; }
.title p { font-size: 15px; margin: 0; color: var(--muted); }
.shortcuts a { display: inline-flex; gap: 7px; align-items: center; color: var(--blue); background: var(--surface); border: 1px solid var(--border); font-size: 14px; font-weight: 550; border-radius: 9px; padding: 8px 13px; }
.shortcuts a:hover { background: var(--tint); border-color: var(--blue); }
.workspace { display: grid; grid-template-columns: minmax(0, 1.16fr) minmax(0, 1fr); gap: 24px; }
.overview { display: grid; min-width: 0; grid-template-columns: minmax(0, 1fr); grid-template-rows: 1fr 1.28fr; gap: 22px; }
.workspace > * { min-width: 0; }
footer { margin-top: 24px; padding: 0 3px; }
footer .actions { gap: 22px; }
footer a { display: inline-flex; align-items: center; gap: 3px; color: var(--muted); font-size: 13px; }
.confirm-note,.notice { border-radius: 10px; padding: 14px; font-size: 14px; display: flex; align-items: center; background: var(--tint); color: var(--label); gap: 9px; }
.notice { margin-bottom: 16px; border: 1px solid var(--border); background: var(--surface); }
.confirm-command { padding: 10px; background: var(--subtle); font: 13px/1.6 var(--mono); overflow-wrap: anywhere; }
.confirm-command strong { display: block; font-family: inherit; color: var(--label); }
dl { display: grid; grid-template-columns: 85px 1fr; gap: 10px; font-size: 14px; margin: 20px 0; }
dt { color: var(--muted); }
dd { margin: 0; overflow-wrap: anywhere; }
.result { margin-top: 20px; line-height: 1.85; font-size: 14px; overflow-wrap: anywhere; scroll-margin-bottom: 25px; }
.sidebar-scrim { display: none; }
@media(max-width: 1040px) {
  .sidebar { width: 220px; padding-inline: 13px; }
  .main-column { margin-left: 220px; }
  .workspace { grid-template-columns: minmax(0, 1fr); gap: 16px; }
  .overview { grid-template-rows: auto; }
}
@media(max-width: 760px) {
  .sidebar { width: min(290px, 84vw); transform: translateX(-105%); visibility: hidden; transition: transform .2s ease, visibility .2s; box-shadow: 15px 0 50px #12294a20; }
  .sidebar.open { transform: translateX(0); visibility: visible; }
  .sidebar-scrim { position: fixed; inset: 0; display: block; z-index: 29; width: 100%; background: #0d244a55; border: 0; }
  .sidebar-bottom { margin-top: 22px; }
  .main-column { margin-left: 0; }
  .topbar { min-height: 60px; padding-inline: 14px; }
  .mobile-menu { display: inline-grid; place-items: center; flex: none; }
  .mobile-brand { color: var(--ink); display: inline-flex; align-items: center; gap: 6px; font-weight: 730; font-size: 19px; }
  .page-context { margin-left: auto; font-size: 12px; }
  main.shell { width: 94%; }
  .title { min-height: 126px; height: auto; padding-block: 20px; gap: 8px; }
  h1 { font-size: 28px; }
  .title p { font-size: 13px; }
  footer { flex-direction: column; gap: 14px; }
}
@media(max-height: 560px) {
  .sidebar { padding-block: 12px; }
  .sidebar-caption { margin-block: 12px 7px; }
  .sidebar-bottom { margin-top: 14px; }
}
@media(max-width: 500px) {
  .topbar { min-height: 56px; }
  .mobile-brand { font-size: 17px; }
  .page-context { max-width: 96px; text-align: right; }
  .shortcuts a { font-size: 13px; padding: 9px 10px; gap: 5px; }
  h1 { font-size: 26px; }
}
@media(prefers-reduced-motion: reduce) {
  .sidebar { transition: none; }
}
</style>
