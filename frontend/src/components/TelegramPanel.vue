<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, shallowRef } from 'vue'
import { CheckCircle2, KeyRound, LoaderCircle, LogIn, Smartphone } from 'lucide-vue-next'
import { type AccountPanel, type TelegramStatus, message, RequestError, telegram } from '../api'
import ModalPanel from './ModalPanel.vue'
import TelegramSettings from './TelegramSettings.vue'
import TokenIcon from './TokenIcon.vue'

const props = defineProps<{ initial: AccountPanel }>()
const emit = defineEmits<{ close: []; loggedIn: []; useAccount: [] }>()
const panel = shallowRef(props.initial)
const status = shallowRef<TelegramStatus>()
const step = shallowRef<'phone' | 'code' | 'password' | 'done'>('phone')
const phone = shallowRef('')
const code = shallowRef('')
const password = shallowRef('')
const replace = shallowRef(false)
const busy = shallowRef(false)
const saved = shallowRef(false)
const error = shallowRef('')
const title = computed(() => panel.value === 'settings' ? 'API 设置' : '账号登录')
const canSend = computed(() => phone.value.trim().length > 0 && (!status.value?.loggedIn || replace.value))
let flow = ''

// 登录过程只在当前对话框中保留。关闭、返回或离开页面时释放服务端的短期状态。
function release() {
  if (flow) void telegram.cancel(flow).catch(() => {})
  flow = ''
  phone.value = code.value = password.value = ''
  replace.value = false
}
onBeforeUnmount(release)

async function run(action: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    await action()
  } catch (cause) {
    if (flow && (!(cause instanceof RequestError) || cause.status !== 422)) {
      release()
      step.value = 'phone'
    }
    error.value = message(cause)
  } finally {
    code.value = password.value = ''
    busy.value = false
  }
}

function load() {
  void run(async () => { status.value = await telegram.status() })
}
onMounted(load)

function switchTo(next: AccountPanel) {
  if (busy.value) return
  error.value = ''
  saved.value = false
  release()
  step.value = 'phone'
  panel.value = next
}

function save(id: string, hash: string) {
  void run(async () => {
    status.value = await telegram.save(id, hash)
    saved.value = true
    if (props.initial === 'login') panel.value = 'login'
  })
}

function start() {
  if (!canSend.value) return
  void run(async () => {
    const result = await telegram.start(phone.value.trim(), replace.value)
    phone.value = ''
    flow = result.flow
    step.value = result.step
  })
}

function verify() {
  if (!flow) return
  void run(async () => {
    const result = step.value === 'code'
      ? await telegram.verify(flow, code.value)
      : await telegram.password(flow, password.value)
    step.value = result.step
    if (result.step === 'done') {
      flow = ''
      emit('loggedIn')
    }
  })
}
</script>

<template>
  <ModalPanel :title="title" :locked="busy" @close="emit('close')">
    <div v-if="!status" class="actions">
      <LoaderCircle v-if="busy" class="spin" :size="20"/>
      <button v-else type="button" class="link" @click="load">重新读取配置</button>
    </div>
    <template v-else-if="panel === 'settings'">
      <div v-if="saved" class="success" role="status">
        <CheckCircle2 :size="38"/>
        <strong>API 设置已保存</strong>
        <p>新设置将在下次登录时使用，已有登录保持不变。</p>
        <div class="modal-actions">
          <button type="button" class="secondary" @click="emit('close')">完成</button>
          <button type="button" class="primary" @click="switchTo('login')">前往账号登录</button>
        </div>
      </div>
      <TelegramSettings v-else :hint="status.apiIdHint" :busy="busy" @save="save"/>
    </template>
    <div v-else-if="step === 'done'" class="success" role="status">
      <CheckCircle2 :size="38"/>
      <strong>登录成功</strong>
      <p>独立账号已保存在本机。选择下方按钮可将它设为本次领取的发送账号。</p>
      <button class="primary wide" type="button" @click="emit('useAccount')">使用独立账号</button>
    </div>
    <template v-else>
      <div class="identity">
        <TokenIcon type="telegram" :size="32"/>
        <div>Telegram 个人账号<small>水龙头独立登录</small></div>
        <button v-if="status.configured && step === 'phone'" type="button" class="link" :disabled="busy" @click="switchTo('settings')">
          <KeyRound :size="15"/>API 设置
        </button>
      </div>
      <template v-if="!status.configured">
        <p>首次登录需要先设置 Telegram 应用的 API ID 和 API Hash。复用 Bot 项目的个人账号时可以直接在「发送账号」中选择。</p>
        <button type="button" class="primary wide" @click="switchTo('settings')">去设置 API</button>
      </template>
      <form v-else-if="step === 'phone'" autocomplete="off" @submit.prevent="start">
        <p v-if="saved" class="increased" role="status">API 设置已保存，可以继续登录。</p>
        <div v-if="status.loggedIn" class="existing">
          <p>本机已有独立账号的登录记录，发送时会核实登录状态。</p>
          <button type="button" class="link" :disabled="busy" @click="emit('useAccount')">使用独立账号</button>
          <label class="replace"><input v-model="replace" type="checkbox" :disabled="busy"/>确认重新登录，成功后替换现有独立账号</label>
        </div>
        <label class="field">手机号
          <span class="input"><Smartphone :size="17"/>
            <input v-model.trim="phone" type="tel" maxlength="48" autocomplete="off" :disabled="busy" placeholder="包含国家码，例如 +86 138 0000 0000" required/>
          </span>
        </label>
        <p class="hint">请使用自己的 Telegram 账号。此操作仅用于登录，不发送领币消息。</p>
        <button type="submit" class="primary wide" :disabled="!canSend || busy">
          <LoaderCircle v-if="busy" class="spin" :size="17"/><LogIn v-else :size="17"/>
          {{ busy ? '正在请求验证码…' : '发送验证码' }}
        </button>
      </form>
      <form v-else autocomplete="off" @submit.prevent="verify">
        <template v-if="step === 'code'">
          <p>请输入 Telegram 发来的验证码。请在 5 分钟内完成本次登录。</p>
          <label class="field">验证码
            <span class="input"><input v-model.trim="code" autocomplete="one-time-code" inputmode="numeric" :disabled="busy" pattern="[0-9]{4,8}" maxlength="8" placeholder="4 至 8 位数字" required/></span>
          </label>
        </template>
        <template v-else>
          <p>此账号已启用 Telegram 两步验证，请输入两步验证密码。</p>
          <label class="field">两步验证密码
            <span class="input"><input v-model="password" autocomplete="off" type="password" :disabled="busy" maxlength="256" required/></span>
          </label>
        </template>
        <div class="modal-actions">
          <button type="button" class="secondary" :disabled="busy" @click="emit('close')">取消登录</button>
          <button type="submit" class="primary" :disabled="busy || (step === 'code' ? !/^\d{4,8}$/.test(code) : !password)">
            {{ busy ? '验证中…' : step === 'code' ? '下一步' : '确认登录' }}
          </button>
        </div>
      </form>
    </template>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
  </ModalPanel>
</template>

<style scoped>
.identity { display: flex; align-items: center; gap: 11px; background: var(--subtle); padding: 14px; border-radius: 12px; margin-bottom: 18px; font-size: 15px; font-weight: 600; }
.identity button { margin-left: auto; }
.identity small { color: var(--muted); font-weight: 400; font-size: 12px; display: block; margin-top: 4px; }
.field { display: grid; gap: 9px; margin-top: 18px; color: var(--label); font-size: 14px; font-weight: 550; }
.input { gap: 10px; color: var(--muted); font-weight: 400; }
.existing .link { margin: 8px 0 15px; }
.replace { color: var(--label); font-size: 14px; display: flex; gap: 6px; align-items: center; }
.replace input { flex: none; width: 16px; height: 16px; accent-color: var(--blue); }
.wide { margin-top: 22px; width: 100%; }
.success { text-align: center; }
.success svg { color: var(--green); }
.success strong { display: block; margin-top: 10px; font-size: 19px; }
.success .modal-actions { justify-content: center; }
</style>
