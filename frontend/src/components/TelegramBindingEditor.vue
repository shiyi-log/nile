<script setup lang="ts">
import { computed, shallowRef } from 'vue'
import { message, telegram, type TelegramAccount } from '../api'
import ModalPanel from './ModalPanel.vue'
import TelegramBindingFields from './TelegramBindingFields.vue'

const props = defineProps<{ account: TelegramAccount; addresses: string[]; busy: boolean }>()
const emit = defineEmits<{ close: []; changed: [] }>()
const original = props.account
const address = shallowRef(original.address ?? '')
const label = shallowRef(original.label)
const saving = shallowRef(false)
const error = shallowRef('')
const confirming = shallowRef(false)
const changed = computed(() => original.address !== address.value || original.label !== label.value.trim())
// 确认框打开时，另一标签页可能已保存新的绑定。
const stale = computed(() => props.account.address !== original.address || props.account.label !== original.label)
const locked = computed(() => saving.value || props.busy || stale.value)
const ready = computed(() => changed.value && !locked.value && /^T[1-9A-HJ-NP-Za-km-z]{33}$/.test(address.value))

async function save() {
  if (!ready.value || !confirming.value) return
  saving.value = true
  error.value = ''
  try {
    await telegram.bind(original.id, address.value, label.value.trim(), original.address, original.label)
    emit('changed')
  } catch (cause) {
    confirming.value = false
    error.value = message(cause)
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <ModalPanel :title="confirming ? '确认账号绑定' : '编辑账号绑定'" :locked="saving" @close="emit('close')">
    <strong>独立账号 #{{ original.id }}</strong>
    <p v-if="stale" class="error" role="alert">账号信息已更新，请关闭后重新核对。</p>
    <template v-else-if="confirming">
      <dl>
        <dt>账号备注</dt><dd>{{ label.trim() || '未填写' }}</dd>
        <dt>原地址</dt><dd><code>{{ original.address || '未绑定' }}</code></dd>
        <dt>固定领币地址</dt><dd><code>{{ address }}</code></dd>
      </dl>
      <p>后续申请将使用上方固定地址。保存不会发出领币指令，也不会重置冷却时间。</p>
      <div class="modal-actions">
        <button type="button" class="secondary" :disabled="saving" @click="confirming = false">返回修改</button>
        <button type="button" class="primary" :disabled="!ready" @click="save">{{ saving ? '正在保存…' : '确认绑定' }}</button>
      </div>
    </template>
    <form v-else autocomplete="off" @submit.prevent="ready && (confirming = true)">
      <TelegramBindingFields v-model:address="address" v-model:label="label" :addresses="addresses" :disabled="locked"/>
      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <div class="modal-actions">
        <button type="button" class="secondary" @click="emit('close')">取消</button>
        <button class="primary" :disabled="!ready">核对绑定</button>
      </div>
    </form>
  </ModalPanel>
</template>

<style scoped>
strong { font-size: 15px; }
dl { display: grid; grid-template-columns: auto 1fr; gap: 12px 18px; padding: 16px; background: var(--subtle); border-radius: 10px; font-size: 14px; }
dt { color: var(--muted); }
dd { margin: 0; overflow-wrap: anywhere; }
code { font-size: 13px; }
.modal-actions { flex-wrap: wrap; }
@media(max-width: 490px) {
  dl { grid-template-columns: minmax(0,1fr); gap: 6px; }
  dt:not(:first-child) { margin-top: 8px; }
}
</style>
