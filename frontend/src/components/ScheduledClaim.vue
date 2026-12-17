<script setup lang="ts">
import { CalendarClock, LoaderCircle } from 'lucide-vue-next'
import { computed, shallowRef } from 'vue'
import { assets, networks, sender, statuses, type FaucetGroup, type ScheduledJob } from '../api'
import ClaimDetails from './ClaimDetails.vue'
import ModalPanel from './ModalPanel.vue'

const props = defineProps<{ job: ScheduledJob; number: number; group?: FaucetGroup; busy: boolean; readOnly?: boolean }>()
const emit = defineEmits<{ cancel: [id: string] }>()
const cancelling = shallowRef<string>()
const due = computed(() => new Date(props.job.dueAt * 1000))
const localTime = computed(() => due.value.toLocaleString('zh-CN', { hour12: false }))
const recurring = computed(() => props.job.intervalHours === 25)
const stoppable = computed(() => !props.job.stopRequested && (
  props.job.status === 'pending' || (recurring.value && props.job.status === 'running')
))
const account = computed(() => sender(props.job.botAccount, props.job.accountId))
const labels = {
  pending: '待执行', running: '执行中', finished: '已结束', cancelled: '已停止', expired: '已过期',
}

function confirmCancel() {
  // 确认期间任务可能已经启动，或被其他页面替换。
  if (props.busy || !stoppable.value || cancelling.value !== props.job.id) return
  cancelling.value = undefined
  emit('cancel', props.job.id)
}
</script>

<template>
  <section class="panel schedule" aria-label="领取预约">
    <div class="heading">
      <h2>
        <LoaderCircle v-if="job.status === 'running'" class="spin"/>
        <CalendarClock v-else/>
        {{ account }}
      </h2>
      <span class="state" role="status">{{ job.stopRequested ? '本轮结束后停止' : labels[job.status] }}</span>
    </div>
    <time v-if="!readOnly" class="when" :datetime="due.toISOString()">
      {{ job.status === 'running' ? '本轮计划' : '下次执行' }} {{ localTime }}
    </time>
    <div class="task">
      <strong>{{ networks[job.network] }} · {{ assets[job.asset] }}</strong>
      <span>{{ recurring ? '每 25 小时' : '旧预约 · 执行后结束' }}</span>
      <a v-if="group" :href="group.url" target="_blank" rel="noreferrer">{{ group.name }}</a>
      <span v-if="job.below">余额低于 {{ job.below }} {{ assets[job.asset] }} 时申请</span>
      <code><strong v-if="number">#{{ String(number).padStart(3, '0') }} · </strong>{{ job.address }}</code>
    </div>
    <a v-if="readOnly" class="link cancel" href="#schedule">查看定时任务</a>
    <button v-else-if="stoppable" type="button" class="secondary cancel"
      :disabled="busy" @click="cancelling = job.id">{{ recurring ? '停止任务' : '取消旧预约' }}</button>
    <p v-if="job.status === 'running'" class="hint">
      {{ job.stopRequested ? '正在完成本轮，后续不再执行。' : '正在处理本次申请，请勿重复提交。' }}
    </p>
    <div v-if="job.result" class="outcome" role="status">
      <span v-if="job.lastDueAt">上轮计划 {{ new Date(job.lastDueAt * 1000).toLocaleString('zh-CN', { hour12: false }) }} · </span>
      <strong :class="job.result.status">{{ statuses[job.result.status] }}</strong>
      <ClaimDetails :result="job.result" :group="group"/>
    </div>
    <p v-else-if="job.status === 'expired'" class="hint">已错过预约时间，本次预约不会自动补发。</p>
    <p v-else-if="job.status === 'finished'" class="hint">暂未收到执行结果，请核对群消息和余额。</p>
  </section>

  <ModalPanel v-if="stoppable && cancelling === job.id" :title="recurring ? '停止这条定时任务？' : '取消旧预约？'"
    @close="cancelling = undefined">
    <p>{{ account }} 原定于 {{ localTime }} 在{{ group?.name }}申请 {{ networks[job.network] }} 的 {{ assets[job.asset] }}。</p>
    <code class="target">{{ job.address }}</code>
    <p v-if="recurring">停止后将取消这条任务的后续所有轮次。已开始的申请会完成，其他任务和冷却时间不受影响。</p>
    <p v-else>取消后不会执行这条旧预约，其他任务和冷却时间不受影响。</p>
    <div class="modal-actions">
      <button type="button" class="secondary" @click="cancelling = undefined">返回</button>
      <button type="button" class="primary" :disabled="busy" @click="confirmCancel">{{ recurring ? '确认停止' : '确认取消' }}</button>
    </div>
  </ModalPanel>
</template>

<style scoped>
.schedule {
  display: grid; grid-template-columns: auto minmax(0, 1fr) auto; align-items: center;
  gap: 7px 22px; margin-bottom: 20px; padding-block: 18px; font-size: 14px;
  color: var(--label); overflow-wrap: anywhere;
}
.heading, .task { display: flex; align-items: center; flex-wrap: wrap; gap: 6px 12px; }
.heading h2 { color: var(--ink); font-size: 17px; }
.state { color: var(--blue); background: var(--tint); padding: 4px 8px; border-radius: 6px; font-size: 12px; }
.when { font-variant-numeric: tabular-nums; }
.task, .hint { grid-column: 1 / 3; }
.task { line-height: 1.6; }
.task code { color: var(--muted); font-size: 13px; }
.cancel { grid-column: 3; grid-row: 1 / 4; font-size: 14px; }
.hint { margin: 0; }
.outcome { grid-column: 1 / -1; border-top: 1px solid var(--line); padding-top: 10px; margin-top: 5px; line-height: 1.7; }
.target { display: block; margin-top: 10px; overflow-wrap: anywhere; font-size: 13px; }
@media (max-width: 720px) {
  .schedule { grid-template-columns: minmax(0, 1fr) auto; gap: 8px; font-size: 13px; margin-bottom: 16px; }
  .cancel { grid-column: 2; grid-row: 1; padding: 8px 12px; min-height: 38px; }
  .when, .task, .hint { grid-column: 1 / -1; }
  .task code { width: 100%; font-size: 12px; }
  .modal-actions { flex-wrap: wrap; }
}
</style>
