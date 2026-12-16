<script setup lang="ts">
import { computed, shallowRef } from 'vue'
import { BookOpen } from 'lucide-vue-next'
import AddressBook from './AddressBook.vue'
import ModalPanel from './ModalPanel.vue'

const props = defineProps<{ addresses: string[]; disabled: boolean }>()
const address = defineModel<string>('address', { required: true })
const label = defineModel<string>('label', { required: true })
const picker = shallowRef(false)
const index = computed(() => props.addresses.indexOf(address.value))
const invalid = computed(() => !!address.value && !/^T[1-9A-HJ-NP-Za-km-z]{33}$/.test(address.value))
</script>

<template>
  <label class="binding-field">
    <span>账号备注 <small>选填</small></span>
    <span class="input">
      <input v-model="label" aria-label="账号备注" :disabled="disabled" maxlength="32" autocomplete="off" placeholder="例如，开发测试"/>
    </span>
  </label>
  <div class="binding-field">
    <div class="between">
      <label for="binding-address">固定领币地址</label>
      <button v-if="addresses.length" type="button" class="link" :disabled="disabled" @click="picker = true">
        <BookOpen :size="15"/>选择地址
      </button>
    </div>
    <span class="input">
      <input id="binding-address" v-model.trim="address" class="address" required :disabled="disabled"
        pattern="T[1-9A-HJ-NP-Za-km-z]{33}" spellcheck="false" autocomplete="off" autocapitalize="off"
        :aria-invalid="invalid" aria-describedby="binding-hint" placeholder="输入 TRON 测试网公开地址"/>
    </span>
    <span id="binding-hint" class="hint">
      <span v-if="invalid" class="error" role="alert">请输入以 T 开头的 34 位 TRON 公开地址。</span>
      <template v-else>
        <span v-if="index >= 0" class="number">#{{ String(index + 1).padStart(3, '0') }}</span>
        该账号的手动申请和定时任务都会使用这个地址。
      </template>
    </span>
  </div>
  <ModalPanel v-if="picker" title="选择固定领币地址" @close="picker = false">
    <AddressBook compact :addresses="addresses" :current="address" @select="address = $event; picker = false"/>
  </ModalPanel>
</template>

<style scoped>
.binding-field { display: grid; gap: 9px; margin-top: 18px; color: var(--label); font-size: 14px; font-weight: 550; grid-template-columns: minmax(0, 1fr); }
.input { font-weight: 400; }
small { font-size: 12px; font-weight: 400; color: var(--muted); }
.address { font: 14px/1.4 var(--mono); }
input[aria-invalid=true] { color: var(--error); }
@media(max-width: 445px) {
  .input { padding: 0 9px; }
  .address { font-size: clamp(11px, 3.15vw, 13px); }
}
</style>
