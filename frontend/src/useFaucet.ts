import { computed, onBeforeUnmount, onMounted, shallowRef, watch } from 'vue'
import { api, coins, message, type Balances, type Coin, type RequestData, type ScheduledJob, type State } from './api'

import { useOperationHistory } from './useOperationHistory'

const defaultGroup = 'en'

function usePreview(selection: () => RequestData) {
  const commands = shallowRef<string[]>([])
  const issue = shallowRef('')
  watch(selection, (data, _, cleanup) => {
    commands.value = []
    issue.value = ''
    if (!data.address) return
    if (!/^T[1-9A-HJ-NP-Za-km-z]{33}$/.test(data.address)) {
      issue.value = '请输入以 T 开头的 34 位 TRON 公开地址。'
      return
    }
    const controller = new AbortController()
    const timer = window.setTimeout(async () => {
      try {
        const result = await api.preview(data, controller.signal)
        if (!controller.signal.aborted) commands.value = result.commands
      } catch (error) {
        if (!controller.signal.aborted) issue.value = message(error)
      }
    }, 120)
    cleanup(() => { clearTimeout(timer); controller.abort() })
  }, { immediate: true, flush: 'sync' })
  return { commands, issue }
}

function useBalance(selection: () => RequestData) {
  const amounts = shallowRef<Balances>()
  const balanceIssue = shallowRef('')
  const checking = shallowRef(false)
  let controller: AbortController | undefined
  function resetBalance() {
    controller?.abort()
    checking.value = false
    amounts.value = undefined
    balanceIssue.value = ''
  }
  watch([() => selection().network, () => selection().address], resetBalance, { flush: 'sync' })
  onBeforeUnmount(() => controller?.abort())

  async function check() {
    if (checking.value) return
    resetBalance()
    checking.value = true
    const { network, address } = selection()
    controller = new AbortController()
    const signal = controller.signal
    try {
      const data = await api.check({ network, address }, signal)
      if (!signal.aborted) amounts.value = data
    } catch (error) {
      if (!signal.aborted) balanceIssue.value = message(error)
    } finally {
      if (!signal.aborted) checking.value = false
    }
  }
  return { amounts, checking, balanceIssue, check, resetBalance }
}

export function useFaucet() {
  const settings = shallowRef<State>()
  const serviceError = shallowRef('')
  const now = shallowRef(Math.floor(Date.now() / 1000))
  const addressList = computed(() => settings.value?.addresses ?? [])
  const initial = (): RequestData => ({
    network: 'nile', group: defaultGroup, address: addressList.value[0] ?? '', asset: 'both', below: null,
    botAccount: import.meta.env.VITE_DEFAULT_ACCOUNT === 'standalone' ? null : 1,
    accountId: import.meta.env.VITE_DEFAULT_ACCOUNT === 'standalone' ? 1 : null,
  })
  const selection = shallowRef<RequestData>(initial())
  const groups = computed(() => settings.value?.groups ?? [])
  const groupById = computed(() => new Map(groups.value.map(group => [group.id, group])))
  const preview = usePreview(() => selection.value)
  const balance = useBalance(() => selection.value)
  const { latest, history, historyIssue, loadingHistory, clearingHistory, refreshHistory, clearHistory, record } = useOperationHistory()
  const busy = shallowRef<'preflight' | 'claim' | 'schedule' | ''>('')
  const warning = shallowRef('')
  const confirmation = shallowRef<{
    data: RequestData; message: string; commands: string[]; dueAt?: number; customTime?: boolean
  }>()
  const jobs = shallowRef<ScheduledJob[]>([])
  const activeJobs = computed(() => jobs.value.filter(job => job.status === 'pending' || job.status === 'running'))
  const endedJobs = computed(() => jobs.value.filter(job => job.status !== 'pending' && job.status !== 'running'))
  let jobVersion = 0
  const accountUntil = shallowRef<Record<Coin, number>>()
  const cooldownIssue = shallowRef('')
  // 先完成地址校验。切换账号时取消旧请求，避免异步回包覆盖当前账号的倒计时。
  watch([preview.commands, settings], async ([commands, state], _, cleanup) => {
    if (!commands.length || !state) {
      accountUntil.value = undefined
      cooldownIssue.value = ''
      return
    }
    const controller = new AbortController()
    cleanup(() => controller.abort())
    try {
      const result = await api.cooldown(selection.value, controller.signal)
      if (controller.signal.aborted) return
      accountUntil.value = result
      now.value = Math.floor(Date.now() / 1000)
      cooldownIssue.value = ''
    } catch (error) {
      if (controller.signal.aborted) return
      accountUntil.value = undefined
      cooldownIssue.value = message(error)
    }
  }, { flush: 'sync' })
  const remaining = computed(() => {
    const until = settings.value?.cooldowns[selection.value.network]
    const seconds = (coin: Coin) => Math.max(0, Math.max(until?.[coin] ?? 0, accountUntil.value?.[coin] ?? 0) - now.value)
    return {
      trx: seconds('trx'),
      usdt: seconds('usdt'),
    }
  })
  const cooling = computed(() => coins.every(c => {
    const asset = selection.value.asset
    return (asset !== 'both' && asset !== c) || remaining.value[c] > 0
  }))
  const usable = computed(() => !!settings.value && !serviceError.value && !!preview.commands.value.length)
  const canApply = computed(() => usable.value && !!accountUntil.value && groupById.value.has(selection.value.group))
  const dueAt = computed(() => {
    const asset = selection.value.asset
    const wait = asset === 'both' ? Math.max(remaining.value.trx, remaining.value.usdt) : remaining.value[asset]
    return wait ? now.value + wait + 60 : undefined
  })
  function allowed(reserve: boolean, time?: number) {
    if (!canApply.value) return false
    if (!reserve) return !cooling.value
    if (time === undefined) return dueAt.value !== undefined
    return Number.isSafeInteger(time) && time > now.value && time >= (dueAt.value ?? 0)
  }
  const canConfirm = computed(() => {
    const pending = confirmation.value
    if (!pending || pending.data !== selection.value) return false
    if (pending.customTime) return allowed(true, pending.dueAt)
    return pending.dueAt === undefined ? allowed(false) : allowed(true) && pending.dueAt === dueAt.value
  })
  let loading = false
  async function refresh() {
    void refreshHistory()
    if (loading) return
    loading = true
    try {
      const version = jobVersion
      const [state, schedule] = await Promise.all([api.state(), api.schedule()])
      if (jobVersion === version) jobs.value = schedule.jobs
      const firstLoad = !settings.value
      settings.value = state
      if (selection.value.botAccount === null) {
        const selected = state.accounts.find(account => account.id === (selection.value.accountId ?? 1))
        const address = selected?.address ?? ''
        if (firstLoad || selection.value.address !== address) update({ accountId: selected?.id ?? 1, address })
      } else if (firstLoad && !selection.value.address) {
        update({ address: state.addresses[0] ?? '' })
      }
      now.value = Math.floor(Date.now() / 1000)
      serviceError.value = ''
    } catch (error) {
      serviceError.value = message(error)
    } finally {
      loading = false
    }
  }

  function update(patch: Partial<RequestData>) {
    if (busy.value) return
    warning.value = ''
    latest.value = undefined
    confirmation.value = undefined
    const next = { ...selection.value, ...patch }
    if (next.botAccount === null) {
      const chosen = settings.value?.accounts.find(account => account.id === (next.accountId ?? 1))
      if (chosen?.address) next.address = chosen.address
    } else {
      next.accountId = null
    }
    selection.value = next
  }

  function reset() {
    update(initial())
    balance.resetBalance()
  }

  async function prepare(reserve = false, time?: number) {
    if (busy.value || confirmation.value || !allowed(reserve, time)) return
    warning.value = ''
    latest.value = undefined
    busy.value = 'preflight'
    const data = selection.value
    try {
      const result = await api.preflight(data)
      if (data === selection.value && allowed(reserve, time)) {
        confirmation.value = {
          data, message: result.message, commands: preview.commands.value,
          dueAt: reserve ? time ?? dueAt.value : undefined, customTime: reserve && time !== undefined,
        }
      }
    } catch (error) {
      warning.value = message(error)
    } finally {
      busy.value = ''
    }
  }

  async function changeSchedule(action: () => Promise<{ jobs: ScheduledJob[] }>) {
    if (busy.value) return
    warning.value = ''
    busy.value = 'schedule'
    try {
      const response = await action()
      jobVersion++
      jobs.value = response.jobs
    } catch (error) {
      warning.value = message(error)
      void refresh()
    } finally {
      busy.value = ''
    }
  }

  function cancelSchedule(id: string) {
    if (activeJobs.value.some(item => item.id === id && !item.stopRequested)) {
      return changeSchedule(() => api.cancelSchedule(id))
    }
  }

  async function submit() {
    const pending = confirmation.value
    if (!pending || busy.value || pending.data !== selection.value || !canConfirm.value) return
    confirmation.value = undefined
    if (pending.dueAt !== undefined) {
      // 两个入口都提交确认框中的首次时间，服务端会再次校验冷却。
      const firstDue = pending.dueAt
      await changeSchedule(() => api.reserve(pending.data, firstDue))
      return
    }
    busy.value = 'claim'
    balance.resetBalance()
    try {
      const { historyId, ...result } = await api.claim(pending.data)
      record(pending.data, result, historyId)
    } catch (error) {
      record(pending.data, { code: 3, status: 'uncertain', lines: [message(error), '请检查群消息和余额，避免重复发送。'] }, null)
    }
    accountUntil.value = undefined
    busy.value = ''
    void refresh()
  }

  let tick: number
  let poll: number
  onMounted(() => {
    void refresh()
    tick = window.setInterval(() => { now.value = Math.floor(Date.now() / 1000) }, 1000)
    poll = window.setInterval(() => { if (!document.hidden) void refresh() }, 30000)
  })
  onBeforeUnmount(() => { clearInterval(tick); clearInterval(poll) })

  return {
    settings, serviceError, addressList, groups, groupById, selection, ...preview, ...balance, warning, usable, canApply, cooldownIssue, busy,
    remaining, cooling, confirmation, latest, history, refresh, reset, update, prepare, submit,
    activeJobs, endedJobs, now, dueAt, canConfirm, cancelSchedule,
    historyIssue, loadingHistory, clearingHistory, refreshHistory, clearHistory,
  }
}
