<script setup lang="ts">
import { computed, shallowRef } from 'vue'
import { ArrowUpRight, KeyRound, LockKeyhole } from 'lucide-vue-next'

defineProps<{ hint: string | null; busy: boolean }>()
defineEmits<{ save: [id: string, hash: string] }>()

const id = shallowRef('')
const hash = shallowRef('')
const valid = computed(() => /^[1-9]\d{0,9}$/.test(id.value) && /^[a-f0-9]{32}$/i.test(hash.value))
</script>

<template>
  <form autocomplete="off" @submit.prevent="valid && $emit('save', id, hash)">
    <div class="between">
      <strong>Telegram 应用</strong>
      <a href="https://my.telegram.org/apps" class="link" target="_blank" rel="noreferrer">获取 API 凭据<ArrowUpRight :size="15"/></a>
    </div>
    <p>{{ hint ? '已配置 API ID ' + hint + '。重新保存后，下次登录将使用新配置。' : '用于在本机登录水龙头独立账号，不会修改 Bot 项目中的账号设置。' }}</p>
    <label>API ID
      <span class="input"><KeyRound :size="17"/>
        <input v-model.trim="id" autocomplete="off" inputmode="numeric" maxlength="10" placeholder="输入数字 ID" :disabled="busy" required/>
      </span>
    </label>
    <label>API Hash
      <span class="input"><LockKeyhole :size="17"/>
        <input v-model.trim="hash" type="password" autocomplete="off" spellcheck="false" placeholder="输入 32 位十六进制字符" :disabled="busy" required/>
      </span>
    </label>
    <p class="hint">应用凭据加密保存在本机，已保存的 API Hash 不会回显。</p>
    <button class="primary" :disabled="busy || !valid">{{ busy ? '保存中…' : '保存设置' }}</button>
  </form>
</template>

<style scoped>
strong { font-size: 15px; }
label { display: grid; gap: 9px; margin-top: 18px; font-weight: 550; color: var(--label); font-size: 14px; }
.input { gap: 10px; color: var(--muted); font-weight: 400; }
.hint { margin-top: 16px; }
.primary { margin-top: 22px; width: 100%; }
</style>
