<script setup lang="ts">
import { CalendarClock, LoaderCircle } from 'lucide-vue-next'
import { computed, shallowRef } from 'vue'
import { assets, networks, sender, statuses, type FaucetGroup, type ScheduledJob } from '../api'
import ClaimDetails from './ClaimDetails.vue'
import ModalPanel from './ModalPanel.vue'

const props = defineProps<{ job: ScheduledJob; group?: FaucetGroup; busy: boolean; readOnly?: boolean }>()
const emit = defineEmits<{ cancel: [id: string] }>()
const cancelling = shallowRef<string>()
const due = computed(() => new Date(props.job.dueAt * 1000))
const localTime = computed(() => due.value.toLocaleString('zh-CN', { hour12: false }))
const labels = {
  pending: '待执行', running: '执行中', finished: '已结束', cancelled: '已取消', expired: '已过期',
}

function confirmCancel() {
  // 确认期间任务可能已经启动，或被其他页面替换。
  if (props.busy || props.job.status !== 'pending' || cancelling.value !== props.job.id) return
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
        {{ readOnly ? '最近一次预约' : '预约领取' }}
      </h2>
      <span class="state" role="status">{{ labels[job.status] }}</span>
    </div>
    <time class="when" :datetime="due.toISOString()">预约时间 {{ localTime }}</time>
    <div class="task">
      <strong>{{ networks[job.network] }} · {{ assets[job.asset] }}</strong>
      <span>{{ sender(job.botAccount) }}</span>
      <a v-if="group" :href="group.url" target="_blank" rel="noreferrer">{{ group.name }}</a>
      <span v-if="job.below">余额低于 {{ job.below }} {{ assets[job.asset] }} 时申请</span>
      <code>{{ job.address }}</code>
    </div>
    <a v-if="readOnly" class="link cancel" href="#schedule">查看定时任务</a>
    <button v-else-if="job.status === 'pending'" type="button" class="secondary cancel"
      :disabled="busy" @click="cancelling = job.id">取消预约</button>
    <p v-if="job.status === 'pending'" class="hint">只执行一次，届时请保持本机服务在线。</p>
    <p v-else-if="job.status === 'running'" class="hint">正在处理本次申请，请保持本机服务在线，避免重复提交。</p>
    <div v-if="job.result" class="outcome" role="status">
      <strong :class="job.result.status">{{ statuses[job.result.status] }}</strong>
      <ClaimDetails :result="job.result" :group="group"/>
    </div>
    <p v-else-if="job.status === 'expired'" class="hint">已错过预约时间，本次预约不会自动补发。</p>
    <p v-else-if="job.status === 'finished'" class="hint">暂未收到执行结果，请核对群消息和余额。</p>
  </section>

  <ModalPanel v-if="job.status === 'pending' && cancelling === job.id" title="取消本次预约？"
    @close="cancelling = undefined">
    <p>{{ sender(job.botAccount) }} 原定于 {{ localTime }} 在{{ group?.name }}申请 {{ networks[job.network] }} 的 {{ assets[job.asset] }}。</p>
    <code class="target">{{ job.address }}</code>
    <p>取消后将不再执行本次申请，已有的冷却时间保持不变。</p>
    <div class="modal-actions">
      <button type="button" class="secondary" @click="cancelling = undefined">保留预约</button>
      <button type="button" class="primary" :disabled="busy" @click="confirmCancel">确认取消</button>
    </div>
  </ModalPanel>
</template>

<style scoped>
.schedule {
  display: grid; grid-template-columns: auto 1fr auto; align-items: center;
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
