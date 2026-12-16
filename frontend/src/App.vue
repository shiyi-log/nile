<script setup lang="ts">
import { computed, onBeforeUnmount, shallowRef, useTemplateRef, watch } from 'vue'
import {
  ArrowUpRight, BookUser, CalendarClock, CircleHelp, Droplets, History, Info, LoaderCircle,
  KeyRound, LogIn, Moon, Send, ShieldCheck, Sun,
} from 'lucide-vue-next'
import { assets, claimLabels, commandCoin, networks, sender, statuses, type AccountPanel } from './api'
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

const {
  selection, busy, serviceError, refresh, reset, settings, addressList, groups, groupById, update, prepare, submit,
  confirmation, cooling, remaining, commands, issue, usable, canApply, cooldownIssue, warning, check, balanceIssue,
  amounts, checking, latest, history, clearHistory, refreshHistory, historyIssue, loadingHistory, clearingHistory,
  job, scheduled, now, dueAt, canConfirm, cancelSchedule,
} = useFaucet()

const tabs = [
  { id: 'faucet', name: '水龙头', icon: Droplets, title: '测试币水龙头', note: '为 TRON 测试网地址领取 TRX 和 USDT' },
  { id: 'addresses', name: '地址簿', icon: BookUser, title: '地址簿', note: '选择一个公开地址，返回水龙头继续操作' },
  { id: 'schedule', name: '定时任务', icon: CalendarClock, title: '定时任务', note: '指定领取时间，确认后只执行一次' },
  { id: 'history', name: '操作记录', icon: History, title: '操作记录', note: '查看本机的申请结果和最近一次预约' },
]
const current = () => tabs.find(tab => '#' + tab.id === location.hash) ?? tabs[0]
const tab = shallowRef(current())
const scheduling = computed(() => tab.value.id === 'schedule')
function navigate() {
  tab.value = current()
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
function useStandalone() {
  update({ botAccount: null })
  accountPanel.value = undefined
  if (!scheduling.value) location.hash = 'faucet'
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
  <header>
    <div class="shell header-inner">
      <a class="brand" href="#faucet"><img src="/drop.svg" alt="" width="36" height="40"/>Nile Faucet</a>
      <nav aria-label="主导航">
        <a v-for="item in tabs" :key="item.id" :href="'#' + item.id" :aria-current="item.id === tab.id ? 'page' : undefined">
          <component :is="item.icon" :size="18"/>{{ item.name }}
        </a>
      </nav>
      <div class="actions tools">
        <button class="account-tool" aria-label="账号登录" title="账号登录" type="button" :disabled="!!busy" @click="accountPanel = 'login'"><LogIn :size="18"/><span>账号登录</span></button>
        <button class="account-tool" aria-label="API 设置" title="API 设置" type="button" :disabled="!!busy" @click="accountPanel = 'settings'"><KeyRound :size="18"/><span>API 设置</span></button>
        <span class="online" :class="{offline: serviceError || !settings}">
          <i/>{{ serviceError ? '本地服务离线' : settings ? '本地服务在线' : '连接中' }}
        </span>
        <button type="button" class="icon-button" aria-label="使用说明" title="使用说明" @click="help = true"><CircleHelp :size="20"/></button>
        <button type="button" class="icon-button" :aria-label="dark ? '切换浅色模式' : '切换深色模式'" @click="dark = !dark">
          <Sun v-if="dark" :size="20"/><Moon v-else :size="20"/>
        </button>
      </div>
    </div>
  </header>

  <main>
    <WaterArtwork/>
    <div class="shell content">
      <div class="title">
        <h1>{{ tab.title }}</h1>
        <p>{{ tab.note }}</p>
        <div v-if="tab.id === 'faucet'" class="actions shortcuts">
          <a href="#history"><History :size="16"/>查看操作记录</a>
          <a href="#schedule"><CalendarClock :size="16"/>{{ scheduled ? '管理定时任务' : '设置定时任务' }}</a>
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
        <ScheduledClaim v-if="job && (scheduling || scheduled || job.status === 'finished')" :job="job" :group="groupById.get(job.group)"
          :busy="!!busy" @cancel="cancelSchedule"/>
        <div v-if="scheduling && scheduled && warning" class="notice error" role="alert">{{ warning }}</div>
        <div v-if="!scheduling || !scheduled" class="workspace">
          <FaucetForm :model="selection" :groups="groups" :addresses="addressList" :enabled="canApply" :busy="busy"
            :schedule-only="scheduling"
            :cooling="cooling" :can-reserve="!!dueAt" :standalone="!!settings?.standalone" :issue="issue || cooldownIssue || warning"
            @update="update" @reset="reset" @prepare="prepare()" @reserve="prepare(true)" @login="accountPanel = 'login'"/>
          <ScheduleSettings v-if="scheduling" :now="now" :earliest="dueAt" :enabled="canApply" :busy="!!busy"
            :issue="issue || cooldownIssue || warning" @prepare="prepare(true, $event)"/>
          <div v-else class="overview">
            <AccountOverview :group="serviceError ? undefined : groupById.get(selection.group)" :amounts="amounts" :checking="checking"
              :remaining="remaining" :commands="commands" :asset="selection.asset" :can-apply="canApply" :disabled="!usable || !!busy" :issue="balanceIssue" @check="check"/>
          </div>
        </div>
        <div v-if="latest && !scheduling" ref="resultPanel" role="status" class="panel result">
          <strong :class="latest.result.status">{{ statuses[latest.result.status] }}</strong>
          <span> · {{ sender(latest.data.botAccount) }} · {{ groupById.get(latest.data.group)?.name }}</span>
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
      <template v-else>
        <ScheduledClaim v-if="job" :job="job" :group="groupById.get(job.group)" :busy="!!busy" read-only/>
        <OperationHistory :entries="history" :group-by-id="groupById" :issue="historyIssue"
          :loading="loadingHistory" :clearing="clearingHistory" @clear="clearHistory" @refresh="refreshHistory"/>
      </template>
    </div>
  </main>

  <TelegramPanel v-if="accountPanel" :initial="accountPanel" @close="accountPanel = undefined"
    @logged-in="refresh" @use-account="useStandalone"/>
  <ModalPanel v-if="confirmation" :title="confirmation.dueAt ? '确认定时任务' : '确认发送领取指令'" @close="confirmation = undefined">
    <p class="confirm-note"><Info :size="18"/>请确认发送账号已加入所选群组并设置了 Telegram 用户名。发送后，群成员能看到你的个人账号和接收地址。</p>
    <dl>
      <dt>测试网络</dt><dd>{{ networks[confirmation.data.network] }}</dd>
      <dt>发送账号</dt><dd>{{ sender(confirmation.data.botAccount) }}</dd>
      <dt>目标群组</dt><dd>{{ groupById.get(confirmation.data.group)?.name }}</dd>
      <dt>领取方式</dt><dd>{{ claimLabels[confirmation.data.asset] }}</dd>
      <template v-if="confirmation.dueAt">
        <dt>预约时间</dt><dd>{{ new Date(confirmation.dueAt * 1000).toLocaleString('zh-CN', { hour12: false }) }}</dd>
      </template>
      <template v-if="confirmation.data.below">
        <dt>申请条件</dt><dd>余额低于 {{ confirmation.data.below }} {{ assets[confirmation.data.asset] }}</dd>
      </template>
    </dl>
    <div v-for="cmd in confirmation.commands" :key="cmd" class="confirm-command">
      <strong>{{ claimLabels[commandCoin(cmd)] }}</strong> {{ cmd }}
    </div>
    <p>{{ confirmation.message }}</p>
    <p v-if="confirmation.dueAt">将按上方本地时间自动申请一次。请保持本机服务在线，延迟超过 4 小时自动过期。执行前可在「定时任务」中取消。</p>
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
</template>

<style scoped>
header { background: var(--surface); border-bottom: 1px solid var(--line); }
.header-inner { display: flex; align-items: center; height: 76px; gap: clamp(18px, 2.5vw, 34px); white-space: nowrap; }
.brand { color: var(--ink); display: flex; align-items: center; font-size: 23px; font-weight: 760; gap: 9px; letter-spacing: -.8px; }
nav { height: 100%; display: flex; align-items: stretch; gap: clamp(14px, 1.5vw, 24px); }
nav a,.account-tool { color: var(--muted); display: flex; gap: 7px; align-items: center; font-size: 15px; font-weight: 550; position: relative; padding: 0 3px; }
.account-tool { font-size: 14px; min-height: 36px; }
nav a[aria-current],nav a:hover,.account-tool:hover,footer a:hover { color: var(--blue); }
nav a[aria-current]::after { content: ''; background: currentColor; height: 3px; border-radius: 3px; position: absolute; inset: auto 0 -1px; }
.tools { margin-left: auto; gap: 9px; }
.online { display: inline-flex; align-items: center; gap: 9px; margin-left: 10px; color: var(--muted); font-size: 13px; }
.online::after { content: ''; height: 20px; width: 1px; background: var(--border); margin: 0 6px 0 13px; }
.online i { background: #12b87e; width: 7px; height: 7px; border-radius: 50%; box-shadow: 0 0 0 4px #0fc98417; }
.offline i { background: #d79c40; box-shadow: none; }
main { position: relative; }
.content { position: relative; padding-bottom: 34px; }
.title { height: 188px; display: flex; flex-direction: column; justify-content: center; gap: 12px; }
h1 { font-size: 36px; line-height: 1.3; font-weight: 700; letter-spacing: -.9px; margin: 0; }
.title p { font-size: 16px; margin: 0; color: var(--muted); }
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
@media(max-width: 1180px) {
  .header-inner { gap: 23px; }
  nav { gap: 12px; }
  nav a { font-size: 14px; gap: 5px; }
  .online { font-size: 0; gap: 0; }
  .online::after { display: none; }
}
@media(max-width: 1000px) {
  .account-tool span { display: none; }
  .account-tool { justify-content: center; width: 32px; }
  .workspace { gap: 16px; grid-template-columns: minmax(0, 1.1fr) minmax(0, 1fr); }
  .overview { gap: 16px; }
}
@media(max-width: 870px) {
  .workspace { grid-template-columns: minmax(0, 1fr); }
  .overview { grid-template-rows: auto; }
  nav svg { display: none; }
}
@media(max-width: 760px) {
  .header-inner { flex-wrap: wrap; height: auto; gap: 0; }
  .tools { order: 2; gap: 4px; }
  .online { font-size: 12px; gap: 6px; margin-right: 6px; }
  .brand { font-size: 20px; height: 62px; gap: 6px; }
  .brand img { width: 29px; }
  nav { order: 3; width: 100%; height: 45px; justify-content: space-between; gap: 0; }
  nav a { font-size: 14px; justify-content: center; gap: 6px; padding: 0 5px; }
  nav svg { display: block; }
  .title { min-height: 120px; height: auto; padding-block: 22px; gap: 8px; }
  h1 { font-size: 29px; }
  .title p { font-size: 14px; }
  footer { flex-direction: column; gap: 14px; }
}
@media(max-width: 540px) {
  nav { height: 56px; }
  nav a { flex: 1; padding: 0 3px; font-size: 13px; flex-direction: column; gap: 4px; }
  .shortcuts a { font-size: 13px; padding: 9px 10px; gap: 5px; }
  h1 { font-size: 26px; }
  .title p { font-size: 12px; max-width: 75%; }
  .online { font-size: 0; gap: 0; margin-inline: 4px; }
}
@media(max-width: 355px) {
  .brand { font-size: 16px; gap: 2px; }
  .tools { gap: 0; }
  .online { display: none; }
}
</style>
