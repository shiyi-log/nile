<script setup lang="ts">
import { computed, shallowRef } from 'vue'
import { CalendarClock, Clock3, LoaderCircle, ShieldCheck } from 'lucide-vue-next'

const props = defineProps<{
  now: number
  earliest?: number
  enabled: boolean
  busy: boolean
  issue: string
}>()
const emit = defineEmits<{ prepare: [time: number] }>()
const value = shallowRef('')
const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone

// datetime-local 使用浏览器所在时区，向后端提交绝对时间，避免容器时区影响预约。
function localValue(seconds: number) {
  const date = new Date(seconds * 1000)
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 19)
}
const minimum = computed(() => props.earliest ?? props.now + 1)
const chosen = computed(() => new Date(value.value).getTime() / 1000)
const error = computed(() => {
  if (!value.value) return ''
  if (!Number.isSafeInteger(chosen.value) || chosen.value > 253402300799 - 25 * 3600 ||
      localValue(chosen.value) !== (value.value.length === 16 ? value.value + ':00' : value.value)) return '请选择有效的本地时间。'
  if (chosen.value <= props.now) return '请选择未来的时间。'
  if (chosen.value < minimum.value) return '所选时间早于冷却结束后 1 分钟，请调整时间。'
  return ''
})
const valid = computed(() => props.enabled && !props.busy && !!value.value && !error.value)
</script>

<template>
  <section class="panel timing" aria-label="执行时间">
    <div class="between">
      <h2><CalendarClock/>执行时间</h2>
      <span class="number">每 25 小时</span>
    </div>
    <div v-if="earliest && enabled" class="earliest">
      <span class="hint"><Clock3 :size="16"/>冷却结束后 1 分钟可执行</span>
      <div class="between">
        <time>{{ new Date(earliest * 1000).toLocaleString('zh-CN', { hour12: false }) }}</time>
        <button class="link" type="button" :disabled="busy" @click="value = localValue(earliest)">使用最早时间</button>
      </div>
    </div>
    <div class="time-field">
      <label for="task-time">首次执行时间</label>
      <input id="task-time" v-model="value" class="input" type="datetime-local" step="1"
        :min="localValue(minimum)" max="9999-12-31T23:59:59" :disabled="busy" aria-describedby="timezone"/>
      <span id="timezone" class="hint">浏览器本地时区 · {{ timezone }}</span>
    </div>
    <div class="note">
      <h3><ShieldCheck :size="18"/>执行规则</h3>
      <p>每 25 小时向选定的群申请，直到手动停止。双币会分别申请。服务离线超过 4 小时会跳过错过的轮次。</p>
    </div>
    <div>
      <p v-if="issue || error" role="alert" class="error">{{ issue || error }}</p>
      <button type="button" class="primary" :disabled="!valid" @click="emit('prepare', chosen)">
        <LoaderCircle v-if="busy" class="spin" :size="18"/><CalendarClock v-else :size="18"/>添加定时任务
      </button>
    </div>
  </section>
</template>

<style scoped>
.timing { display: flex; flex-direction: column; gap: 24px; }
.time-field, .earliest { display: grid; gap: 10px; grid-template-columns: minmax(0, 1fr); font-size: 14px; color: var(--label); }
.time-field label, time { font-weight: 600; }
.time-field input { min-height: 48px; flex: none; display: block; text-align: left; }
.time-field input:focus { border-color: var(--blue); }
.earliest { border-radius: 12px; background: var(--tint); padding: 16px; }
.earliest .between { flex-wrap: wrap; }
.note { margin-top: auto; }
.note h3 { font-size: 14px; display: flex; gap: 7px; align-items: center; margin: 0; color: var(--label); }
.note svg { color: var(--green); }
.error { margin: 0 0 12px; }
.primary { width: 100%; min-height: 49px; }
</style>
