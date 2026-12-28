import { createApp, type App } from 'vue'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { api, type Balances, type HistoryEntry } from './api'
import { useFaucet } from './useFaucet'

const addresses = ['T9yED5xMV5ARV98BexN97aLZ1UUq7eKSxm', 'TBthewbwcZKTd99XrfwoUzpTtvmkoFqt9q']
const cool = { trx: 0, usdt: 0 }
const preview = () => vi.advanceTimersByTimeAsync(150)

function deferred<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>(done => { resolve = done })
  return { promise, resolve }
}

let app: App | undefined
async function open() {
  app?.unmount()
  let page!: ReturnType<typeof useFaucet>
  app = createApp({
    setup() {
      page = useFaucet()
      return () => null
    },
  })
  app.mount(document.createElement('div'))
  await preview()
  return page
}

beforeEach(() => {
  vi.useFakeTimers()
  vi.setSystemTime(1_800_000_000_000)
  Object.assign(cool, { trx: 0, usdt: 0 })
  const accounts = [{
    id: 1, label: '测试账号', address: addresses[0],
    cooldowns: { nile: { trx: 0, usdt: 0 }, shasta: { trx: 0, usdt: 0 } },
  }]
  vi.spyOn(api, 'state').mockResolvedValue({
    addresses, standalone: true, accounts,
    groups: [
      { id: 'en', name: '英文群', url: 'https://example.com/en' },
      { id: 'zh1', name: '中文 1 群', url: 'https://example.com/zh1' },
      { id: 'zh2', name: '中文 2 群', url: 'https://example.com/zh2' },
    ],
    cooldowns: { nile: cool, shasta: { trx: 0, usdt: 0 } },
  })
  vi.spyOn(api, 'preview').mockImplementation(async data => ({ commands: [data.address] }))
  vi.spyOn(api, 'cooldown').mockResolvedValue({ trx: 0, usdt: 0 })
  vi.spyOn(api, 'schedule').mockResolvedValue({ jobs: [] })
  vi.spyOn(api, 'history').mockResolvedValue({ entries: [] })
  vi.spyOn(api, 'clearHistory').mockResolvedValue({ entries: [] })
  vi.spyOn(api, 'reserve').mockRejectedValue(new Error('未模拟的预约请求'))
  vi.spyOn(api, 'check').mockResolvedValue({ trx: '5', usdt: '6' })
  vi.spyOn(api, 'preflight').mockResolvedValue({ message: '已就绪' })
  vi.spyOn(api, 'claim').mockResolvedValue({ code: 0, status: 'skipped', lines: ['已跳过'], historyId: null })
})

afterEach(() => {
  app?.unmount()
  app = undefined
  vi.unstubAllEnvs()
  vi.useRealTimers()
  sessionStorage.clear()
})

it('重新打开页面后，只有当前实例轮询状态', async () => {
  await open()
  await open()
  vi.mocked(api.state).mockClear()
  await vi.advanceTimersByTimeAsync(30_000)
  expect(api.state).toHaveBeenCalledTimes(1)
})

it('Docker 构建在首次加载和重置时均使用独立账号', async () => {
  vi.stubEnv('VITE_DEFAULT_ACCOUNT', 'standalone')
  const page = await open()
  expect(page.selection.value.botAccount).toBeNull()
  expect(page.selection.value.accountId).toBe(1)
  expect(api.cooldown).toHaveBeenCalledWith(expect.objectContaining({ botAccount: null }), expect.anything())
  page.update({ botAccount: 2 })
  page.reset()
  expect(page.selection.value.botAccount).toBeNull()
})

it('指定时间晚于冷却限制才能确认，确认期间时间已过时不会转为立即领取', async () => {
  const now = Date.now() / 1000
  cool.usdt = now + 120
  const page = await open()
  await page.prepare(true, now + 179)
  expect(api.preflight).not.toHaveBeenCalled()
  await page.prepare(true, now + 180)
  expect(page.canConfirm.value).toBe(true)
  await vi.advanceTimersByTimeAsync(181000)
  expect(page.canConfirm.value).toBe(false)
  await page.submit()
  expect(api.reserve).not.toHaveBeenCalled()
  expect(api.claim).not.toHaveBeenCalled()
})

it('切换地址后，旧预览与旧余额晚到也不会覆盖新数据', async () => {
  const oldPreview = deferred<{ commands: string[] }>()
  const oldBalance = deferred<Balances>()
  vi.mocked(api.preview).mockReturnValueOnce(oldPreview.promise)
  vi.mocked(api.check).mockReturnValueOnce(oldBalance.promise)
  const page = await open()
  const firstCheck = page.check()
  page.update({ address: addresses[1] })
  await preview()
  await page.check()
  oldPreview.resolve({ commands: [addresses[0]] })
  oldBalance.resolve({ trx: '1', usdt: '2' })
  await firstCheck
  expect(page.commands.value).toEqual([addresses[1]])
  expect(page.amounts.value).toEqual({ trx: '5', usdt: '6' })
})

it('更改配置使旧确认失效，新确认锁定参数且只允许提交一次', async () => {
  const page = await open()
  await page.prepare()
  const selected = { network: 'shasta', address: addresses[1], asset: 'trx', below: '0.01', botAccount: 2, group: 'zh2' } as const
  page.update(selected)
  await preview()
  await page.submit()
  expect(api.claim).not.toHaveBeenCalled()
  await Promise.all([page.prepare(), page.prepare()])
  expect(api.preflight).toHaveBeenCalledTimes(2)
  const selectedWithAccount = { ...selected, accountId: null }
  expect(page.confirmation.value?.data).toEqual(selectedWithAccount)
  await Promise.all([page.submit(), page.submit()])
  expect(api.claim).toHaveBeenCalledExactlyOnceWith(selectedWithAccount)
})

it('切换领取群组使确认失效，保留余额和原有冷却', async () => {
  const now = Date.now() / 1000
  vi.mocked(api.cooldown).mockResolvedValue({ trx: now + 600, usdt: 0 })
  const page = await open()
  expect(page.selection.value.group).toBe('en')
  await page.check()
  await page.prepare()
  page.update({ group: 'zh1' })
  await preview()
  await page.submit()
  expect(api.claim).not.toHaveBeenCalled()
  expect(page.amounts.value).toEqual({ trx: '5', usdt: '6' })
  expect(page.remaining.value.trx).toBeGreaterThan(0)
  await page.prepare()
  expect(page.confirmation.value?.data.group).toBe('zh1')
  await page.submit()
  page.reset()
  expect(page.selection.value.group).toBe('en')
  expect(page.history.value[0].data.group).toBe('zh1')
})

it('没有群组字段的旧记录仍属于英文群', async () => {
  sessionStorage.setItem('nile.operations.v1', JSON.stringify([{
    data: { network: 'nile', address: addresses[0], asset: 'trx', botAccount: 1, below: null },
    result: { code: 1, status: 'group_muted', lines: [] }, timestamp: 1,
  }]))
  const page = await open()
  page.update({ group: 'zh2' })
  expect(page.history.value[0].data.group).toBe('en')
})

it('双币领取仅在两币均冷却时停用，单币领取只检查选中币种', async () => {
  const now = Date.now() / 1000
  cool.trx = now + 10
  cool.usdt = now + 2
  const page = await open()
  expect(page.cooling.value).toBe(true)
  await page.prepare()
  expect(api.preflight).not.toHaveBeenCalled()
  await vi.advanceTimersByTimeAsync(2000)
  expect(page.remaining.value).toEqual({ trx: 8, usdt: 0 })
  expect(page.cooling.value).toBe(false)
  page.update({ asset: 'trx' })
  expect(page.cooling.value).toBe(true)
  page.update({ asset: 'usdt' })
  expect(page.cooling.value).toBe(false)
})

it('提交断线后记录未确认，不自动重试，手动清理后重新加载无历史', async () => {
  vi.mocked(api.claim).mockRejectedValue(new Error('连接中断'))
  const page = await open()
  await page.prepare()
  await page.submit()
  await vi.advanceTimersByTimeAsync(60000)
  await page.submit()
  expect(api.claim).toHaveBeenCalledTimes(1)
  expect(page.latest.value?.result).toMatchObject({ status: 'uncertain', code: 3 })
  const reloaded = await open()
  expect(reloaded.history.value).toEqual([page.latest.value])
  reloaded.clearHistory()
  expect(reloaded.history.value).toEqual([])
  expect((await open()).history.value).toEqual([])
})

const sharedEntry: HistoryEntry = {
  timestamp: 1_800_000_000_000,
  data: { network: 'nile', group: 'en', address: addresses[0], asset: 'both', botAccount: 1, below: null },
  id: 'a'.repeat(32), source: 'web', transactions: [],
  result: { code: 0, status: 'increased', lines: ['观察到余额增加'] },
}

it('网页申请已保存时按共享记录编号显示一次，刷新后不会写入旧标签页缓存', async () => {
  const page = await open()
  vi.mocked(api.history).mockResolvedValue({ entries: [sharedEntry] })
  vi.mocked(api.claim).mockResolvedValue({ ...sharedEntry.result, historyId: sharedEntry.id })
  await page.prepare()
  await page.submit()
  await preview()
  expect(page.history.value).toEqual([sharedEntry])
  expect(sessionStorage.getItem('nile.operations.v1')).toBeNull()
  expect((await open()).history.value).toEqual([sharedEntry])
})

it('历史查询失败不影响预约和领取，保留上次成功读取的记录和保存失败的申请', async () => {
  vi.mocked(api.history).mockResolvedValueOnce({ entries: [sharedEntry] }).mockRejectedValue(new Error('读取失败'))
  const page = await open()
  await page.refresh()
  expect(page.historyIssue.value).toContain('读取失败')
  expect(page.serviceError.value).toBe('')
  expect(page.history.value).toEqual([sharedEntry])
  await page.prepare(true, Math.floor(Date.now() / 1000) + 120)
  expect(page.canConfirm.value).toBe(true)
  page.confirmation.value = undefined
  await page.prepare()
  await page.submit()
  expect(api.claim).toHaveBeenCalledTimes(1)
  expect(page.history.value.map(item => item.source).sort()).toEqual(['session', 'web'])
  expect((await open()).history.value).toEqual([page.latest.value])
})

it('清空只提交已确认的编号，保留并发新记录并忽略先前查询的迟到响应', async () => {
  const earlier = deferred<{ entries: HistoryEntry[] }>()
  const newer: HistoryEntry = { ...sharedEntry, id: 'b'.repeat(32), timestamp: sharedEntry.timestamp + 1, source: 'cli' }
  vi.mocked(api.history).mockResolvedValueOnce({ entries: [sharedEntry] })
  const page = await open()
  const snapshot = page.history.value.slice()
  vi.mocked(api.history).mockReturnValueOnce(earlier.promise)
  const loading = page.refreshHistory()
  vi.mocked(api.clearHistory).mockResolvedValue({ entries: [newer] })
  await page.clearHistory(snapshot)
  earlier.resolve({ entries: [sharedEntry] })
  await loading
  expect(api.clearHistory).toHaveBeenCalledExactlyOnceWith([sharedEntry.id])
  expect(page.history.value).toEqual([newer])
})

it('清空共享记录失败时不删除已有记录，显示失败提示并可重新读取', async () => {
  vi.mocked(api.history).mockResolvedValue({ entries: [sharedEntry] })
  vi.mocked(api.clearHistory).mockRejectedValue(new Error('服务断开'))
  const page = await open()
  await page.clearHistory()
  expect(page.historyIssue.value).toContain('服务断开')
  expect(page.history.value).toEqual([sharedEntry])
  await page.refreshHistory()
  expect(page.historyIssue.value).toBe('')
})

it('清空经过序列化的当前标签页记录时按值匹配', async () => {
  vi.mocked(api.history).mockResolvedValue({ entries: [] })
  sessionStorage.setItem('nile.operations.v1', JSON.stringify([{
    timestamp: Date.now(),
    data: { network: 'nile', address: addresses[0], asset: 'trx', botAccount: 1, accountId: null, below: null, group: 'en' },
    result: { code: 0, status: 'skipped', lines: ['余额已达到阈值，跳过申请。'] },
  }]))
  const page = await open()
  const serializedSnapshot = JSON.parse(JSON.stringify(page.history.value))
  await page.clearHistory(serializedSnapshot)
  expect(page.history.value).toEqual([])
  expect(api.clearHistory).not.toHaveBeenCalled()
})
