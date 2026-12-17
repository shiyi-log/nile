<script setup lang="ts">
import { nextTick, shallowRef, useTemplateRef } from 'vue'
import { ArrowRight, CircleAlert, Eye, EyeOff, LoaderCircle, LockKeyhole, UserRound } from 'lucide-vue-next'
import { admin, message, type AdminSession } from '../api'
import NileLandscape from './NileLandscape.vue'

defineProps<{ expired: boolean }>()
const emit = defineEmits<{ success: [session: AdminSession] }>()
const username = shallowRef('')
const password = shallowRef('')
const visible = shallowRef(false)
const busy = shallowRef(false)
const error = shallowRef('')
const passField = useTemplateRef('passField')

async function submit() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  visible.value = false
  try {
    const state = await admin.login(username.value.trim(), password.value)
    if (state.authenticated !== true || !state.required) throw new Error('无法确认登录状态，请刷新后重试。')
    emit('success', state)
  } catch (cause) {
    error.value = message(cause)
  } finally {
    password.value = ''
    busy.value = false
    await nextTick()
    passField.value?.focus()
  }
}
</script>

<template>
  <main class="signin">
    <div class="landscape">
      <NileLandscape/>
      <div class="wordmark"><img src="/drop.svg" alt="" width="35" height="40"/>Nile Faucet</div>
    </div>
    <div class="entry">
      <form method="post" aria-labelledby="sign-title" @submit.prevent="submit">
        <h1 id="sign-title">管理员登录</h1>
        <p class="intro">登录后可管理 TRON 测试币申请。</p>
        <p v-if="expired && !error" class="expired" role="status">登录已过期，请重新登录。</p>
        <label for="admin-name">用户名</label>
        <div class="control">
          <UserRound :size="19" aria-hidden="true"/>
          <input id="admin-name" v-model="username" name="username" autocomplete="username" maxlength="128"
            autocapitalize="off" :spellcheck="false" placeholder="请输入用户名" :disabled="busy" required/>
        </div>
        <label for="admin-password">密码</label>
        <div class="control">
          <LockKeyhole :size="19" aria-hidden="true"/>
          <input id="admin-password" ref="passField" v-model="password" :type="visible ? 'text' : 'password'"
            name="password" autocomplete="current-password" placeholder="请输入密码" maxlength="256" :disabled="busy" required/>
          <button class="visibility" type="button" :disabled="busy" :aria-label="visible ? '隐藏密码' : '显示密码'" @click="visible = !visible">
            <EyeOff v-if="visible" :size="20"/><Eye v-else :size="20"/>
          </button>
        </div>
        <p v-if="error" class="error" role="alert"><CircleAlert :size="16"/>{{ error }}</p>
        <button class="login" type="submit" :disabled="busy || !username.trim() || !password">
          <LoaderCircle v-if="busy" class="spin" :size="19"/>{{ busy ? '正在登录…' : '登录' }}
          <ArrowRight v-if="!busy" :size="19" aria-hidden="true"/>
        </button>
      </form>
    </div>
  </main>
</template>

<style scoped>
.signin {
  min-height: 100vh; min-height: 100svh; display: grid; grid-template-columns: minmax(0, 1.14fr) minmax(470px, 1fr);
  color-scheme: light; background: #fcfdff; color: #0b213f;
}
.landscape { position: relative; overflow: hidden; background: #102c58; isolation: isolate; }
.wordmark { position: absolute; top: clamp(32px, 5vw, 76px); left: 8%; display: flex; align-items: center;
  color: white; gap: 10px; font-size: 26px; letter-spacing: -.95px; font-weight: 720; }
.entry { display: grid; align-items: center; justify-items: center; padding: 56px 44px; }
form { width: min(100%, 394px); }
h1 { margin: 0; font-weight: 680; font-size: clamp(30px, 2.45vw, 38px); line-height: 1.4; letter-spacing: .01em; }
.intro { color: #5c6f88; margin: 10px 0 38px; font-size: 15px; }
label { display: block; font-size: 15px; font-weight: 570; color: #1c3552; margin: 24px 0 10px; }
.control { height: 54px; padding-left: 17px; display: flex; align-items: center; gap: 12px; background: #fff;
  border: 1px solid #cdd8e7; border-radius: 11px; color: #6c819b; transition: border-color .15s, box-shadow .15s; }
.control:focus-within { border-color: #2368e5; box-shadow: 0 0 0 4px #1465f514; }
.control input { height: 100%; padding: 0 4px 0 0; color: #0d2443; font-size: 16px; background: transparent; }
.control input::placeholder { color: #778ba2; font-size: 15px; }
.visibility { display: grid; place-items: center; min-width: 48px; min-height: 44px; margin-right: 2px; border-radius: 8px; }
.visibility:hover { color: #1465f5; }
.login { width: 100%; height: 54px; margin-top: 34px; display: flex; justify-content: center; align-items: center; gap: 12px;
  color: #fff; font-size: 16px; font-weight: 600; border-radius: 11px; background: #125fe5; box-shadow: 0 6px 18px #164db420; }
.login:enabled:hover { background: #064dcb; }
.login:disabled { opacity: 1; background: #3b74d9; box-shadow: none; }
.error { display: flex; align-items: center; color: #b32739; gap: 7px; margin-top: 14px; }
.error + .login { margin-top: 16px; }
.expired { color: #885324; margin-top: -20px; }
@media (max-width: 820px) {
  .signin { grid-template-columns: 1fr; grid-template-rows: clamp(185px, 32svh, 360px) 1fr; }
  .wordmark { top: 20px; left: 6%; font-size: 21px; gap: 6px; }
  .wordmark img { height: 30px; width: 27px; }
  .entry { align-items: start; padding: clamp(30px, 6vh, 64px) 7% 44px; }
  h1 { font-size: 28px; }
  .intro { margin: 7px 0 28px; font-size: 14px; }
  label { margin-top: 20px; }
  .login { margin-top: 26px; }
}
@media (max-width: 820px) and (min-width: 540px) and (orientation: portrait) {
  .signin { grid-template-rows: min(51vw, 39svh) 1fr; }
}
@media(max-height: 520px) and (orientation: landscape) {
  .signin { grid-template-columns: 38% 62%; grid-template-rows: auto; }
  .entry { padding: 25px 8%; }
  h1 { font-size: 24px; }
  .intro { margin-bottom: 14px; }
  label { margin: 12px 0 6px; }
  .control,.login { height: 44px; }
  .login { margin-top: 19px; }
}
</style>
