<script setup lang="ts">
import { defineAsyncComponent, onBeforeUnmount, onMounted, shallowRef } from 'vue'
import { admin, message, type AdminSession } from './api'
import AdminLogin from './components/AdminLogin.vue'

const Dashboard = defineAsyncComponent(() => import('./App.vue'))
const session = shallowRef<AdminSession>()
const issue = shallowRef('')
const expired = shallowRef(false)
const signingOut = shallowRef(false)
const logoutIssue = shallowRef('')
let version = 0
let timer: number | undefined
let channel: BroadcastChannel | undefined

function apply(next: AdminSession, timedOut = false) {
  version++
  window.clearTimeout(timer)
  session.value = next
  issue.value = logoutIssue.value = ''
  expired.value = timedOut
  document.title = next.authenticated ? 'Nile Faucet · 测试币水龙头' : '管理员登录 · Nile Faucet'
  if (!next.authenticated) {
    try { sessionStorage.removeItem('nile.operations.v1') } catch { /* 禁用存储时仅销毁内存中的状态。 */ }
    return
  }
  if (location.pathname === '/login') history.replaceState(null, '', '/' + location.hash)
  if (next.required && next.expiresAt) {
    // 服务端会话有效期以服务器为准，前端在到期时再次查询，避免设备时钟偏差。
    const remaining = Math.max(10000, next.expiresAt * 1000 - Date.now())
    timer = window.setTimeout(check, Math.min(remaining, 8 * 3600 * 1000))
  }
}

function lock(timedOut = true) {
  if (session.value?.authenticated && session.value.required) {
    apply({ required: true, authenticated: false, username: null, expiresAt: null }, timedOut)
  }
}

function unauthorized() { lock() }

async function check() {
  if (signingOut.value) return
  const requested = ++version
  issue.value = ''
  try {
    const state = await admin.session()
    if (requested !== version) return
    if (typeof state.authenticated !== 'boolean' || typeof state.required !== 'boolean') {
      throw new Error('会话信息异常，请重新连接。')
    }
    apply(state, !state.authenticated && !!session.value?.authenticated)
  } catch (error) {
    if (requested !== version) return
    session.value = undefined
    issue.value = message(error)
  }
}

async function logout() {
  if (signingOut.value) return
  signingOut.value = true
  version++
  try {
    const next = await admin.logout()
    if (next.authenticated) throw new Error('退出未完成，请重试。')
    apply(next)
    channel?.postMessage('logout')
  } catch (error) {
    logoutIssue.value = '未能确认退出。' + message(error)
  } finally {
    signingOut.value = false
  }
}

function onVisible() {
  if (!document.hidden && session.value?.required && session.value.authenticated) void check()
}

onMounted(() => {
  window.addEventListener('nile:unauthorized', unauthorized)
  document.addEventListener('visibilitychange', onVisible)
  if (typeof BroadcastChannel !== 'undefined') {
    channel = new BroadcastChannel('nile.admin')
    channel.onmessage = event => { if (event.data === 'logout') lock(false) }
  }
  void check()
})
onBeforeUnmount(() => {
  window.clearTimeout(timer)
  window.removeEventListener('nile:unauthorized', unauthorized)
  document.removeEventListener('visibilitychange', onVisible)
  channel?.close()
})
</script>

<template>
  <Dashboard v-if="session?.authenticated" :admin-name="session.username" :signing-out="signingOut"
    :logout-issue="logoutIssue" @logout="logout"/>
  <AdminLogin v-else-if="session" :expired="expired" @success="apply"/>
  <main v-else class="startup">
    <img src="/drop.svg" width="40" alt="Nile Faucet"/>
    <p v-if="issue" role="alert">{{ issue }}</p>
    <p v-else role="status">正在检查登录状态…</p>
    <button v-if="issue" type="button" class="secondary" @click="check">重新连接</button>
  </main>
</template>

<style scoped>
.startup { min-height: 100dvh; display: grid; justify-items: center; align-content: center; gap: 12px; }
</style>
