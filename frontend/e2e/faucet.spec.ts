import { expect, test, type Page } from '@playwright/test'
import type { HistoryEntry, Network, ScheduledJob, TelegramAccount } from '../src/api'

const addresses = ['T9yED5xMV5ARV98BexN97aLZ1UUq7eKSxm', 'TBthewbwcZKTd99XrfwoUzpTtvmkoFqt9q']
const groups = [
  { id: 'en', name: 'TRON 英文开发者群', url: 'https://t.me/TronOfficialDevelopersGroupEn' },
  { id: 'zh1', name: 'TRON 中文开发者 1 群', url: 'https://t.me/+C2AxlIxQr5Q0ZjRl' },
  { id: 'zh2', name: 'TRON 中文开发者 2 群', url: 'https://t.me/+ki9p_5GV2dUwYWQ9' },
] as const
const denied = 'Telegram 明确拒绝了本次群消息，未确认领币。'
const restricted = 'TRX Telegram 已限制此账号在公开群组发言（USER_BANNED_IN_CHANNEL）。请在 Telegram 中查看账号限制详情。'
const increased = '观察到余额增加 12 TRX，来源未核实。'
const outcomes = {
  failed: { code: 1, lines: [denied] },
  increased: { code: 0, lines: [increased] },
  restricted: { code: 1, lines: [restricted] },
  username_required: {
    code: 1,
    lines: ['TRX 未发送。请先在 Telegram 设置中添加用户名（@username）。如已被 Group Help 禁言，设置后请返回群内点击「Done」。'],
  },
  group_muted: {
    code: 1,
    lines: [increased, 'USDT 未发送。当前账号在目标群组无法发言。如 Group Help 提示缺少用户名，请先设置用户名，再回群点击「Done」。'],
  },
}
// 测试使用保留的虚构号码，所有请求均在浏览器内完成。
const account = {
  apiId: '424242', apiHash: 'a'.repeat(32), phone: '+12025550123',
  code: '34567', password: 'fixture-password', flow: 'fixture-flow',
}

type FaucetOptions = {
  configured?: boolean
  cooldowns?: Record<number, Record<string, { trx: number; usdt: number }>>
  entries?: HistoryEntry[]
  accounts?: TelegramAccount[]
  jobs?: ScheduledJob[]
}

function mockAccount(id: number, address: string, until = 0): TelegramAccount {
  return {
    id, label: '测试号 ' + id, address,
    cooldowns: { nile: { trx: until, usdt: until }, shasta: { trx: 0, usdt: 0 } },
  }
}

async function openFaucet(
  page: Page,
  outcome: keyof typeof outcomes = 'failed',
  { configured = false, cooldowns = {}, entries = [], accounts = [], jobs = [] }: FaucetOptions = {},
) {
  const calls = {
    preview: [] as unknown[],
    check: [] as unknown[], preflight: [] as unknown[], claim: [] as unknown[], cooldown: [] as unknown[],
    schedule: [] as unknown[], cancel: [] as unknown[],
    clearHistory: [] as unknown[],
    telegram: [] as { action: string; data: unknown }[],
  }
  let pending: TelegramAccount | undefined
  const status = () => ({ configured, loggedIn: !!accounts.length, apiIdHint: configured ? '****42' : null })
  function accountCooldown(data: { botAccount: number | null; accountId?: number; network: Network }) {
    const value = data.botAccount === null
      ? accounts.find(item => item.id === data.accountId)?.cooldowns[data.network]
      : cooldowns[data.botAccount]?.[data.network]
    return value ?? { trx: 0, usdt: 0 }
  }
  // 直接读取本次构建产物，不依赖正在运行的容器，也不向真实服务提交操作。
  await page.context().route('**/*', async route => {
    const request = route.request()
    const url = new URL(request.url())
    if (url.origin !== 'http://127.0.0.1:2250') return route.abort()
    if (!url.pathname.startsWith('/api/')) {
      if (request.method() !== 'GET') return route.abort()
      if (url.pathname === '/') return route.fulfill({ path: 'dist/index.html' })
      if (url.pathname === '/drop.svg' || /^\/assets\/[\w.-]+$/.test(url.pathname)) {
        return route.fulfill({ path: 'dist' + url.pathname })
      }
      return route.abort()
    }
    if (url.pathname === '/api/auth/session' && request.method() === 'GET') {
      return route.fulfill({ json: { required: false, authenticated: true, username: null, expiresAt: null } })
    }
    if (url.pathname === '/api/state' && request.method() === 'GET') {
      return route.fulfill({ json: {
        addresses,
        cooldowns: { nile: { trx: 0, usdt: 0 }, shasta: { trx: 0, usdt: 0 } },
        group: 'TronOfficialDevelopersGroupEn',
        groups,
        standalone: !!accounts.length,
        accounts,
      } })
    }
    if (url.pathname === '/api/telegram/status' && request.method() === 'GET') {
      return route.fulfill({ json: status() })
    }
    if (url.pathname === '/api/schedule' && request.method() === 'GET') {
      return route.fulfill({ json: { jobs } })
    }
    if (url.pathname === '/api/history' && request.method() === 'GET') {
      return route.fulfill({ json: { entries } })
    }
    if (request.method() !== 'POST' || request.headers()['x-nile-client'] !== 'web') {
      return route.fulfill({ status: 403, json: { detail: '客户端请求头不正确' } })
    }
    const data = request.postDataJSON()
    if (url.pathname.startsWith('/api/telegram/')) {
      calls.telegram.push({ action: url.pathname.slice('/api/telegram/'.length), data })
    }
    switch (url.pathname) {
      case '/api/telegram/settings':
        configured = true
        return route.fulfill({ json: status() })
      case '/api/telegram/start':
        pending = data.replace
          ? accounts.find(item => item.id === data.accountId)
          : { ...mockAccount(accounts.length + 1, data.address), label: data.label }
        if (!pending?.address) return route.fulfill({ status: 422, json: { detail: '缺少固定领币地址' } })
        return route.fulfill({ json: { flow: account.flow, step: 'code' } })
      case '/api/telegram/verify':
        return route.fulfill({ json: { step: 'password' } })
      case '/api/telegram/password': {
        if (!pending) return route.fulfill({ status: 410, json: { detail: '登录已过期' } })
        const active = pending
        if (!accounts.some(item => item.id === active.id)) accounts.push(active)
        pending = undefined
        return route.fulfill({ json: { step: 'done', accountId: active.id } })
      }
      case '/api/telegram/bind': {
        const target = accounts.find(item => item.id === data.accountId)
        if (!target || data.confirmed !== true || target.address !== data.expectedAddress || target.label !== data.expectedLabel) {
          return route.fulfill({ status: 409, json: { detail: '账号信息已更新' } })
        }
        target.address = data.address
        target.label = data.label
        return route.fulfill({ json: { id: target.id, label: target.label, address: target.address } })
      }
      case '/api/telegram/cancel':
        pending = undefined
        return route.fulfill({ json: { ok: true } })
      case '/api/preview': {
        calls.preview.push(data)
        const commands = []
        if (data.asset !== 'usdt') commands.push('!' + data.network + ' ' + data.address)
        if (data.asset !== 'trx') commands.push('!' + data.network + '_usdt ' + data.address)
        return route.fulfill({ json: { commands } })
      }
      case '/api/check':
        calls.check.push(data)
        return route.fulfill({ json: { trx: '123.45', usdt: '67.89' } })
      case '/api/cooldown':
        calls.cooldown.push(data)
        return route.fulfill({ json: accountCooldown(data) })
      case '/api/schedule': {
        calls.schedule.push(data)
        if (data.confirmed !== true || data.intervalHours !== 25) {
          return route.fulfill({ status: 409, json: { detail: '未确认每 25 小时循环' } })
        }
        const { network, address, asset, botAccount, below, group } = data
        const remaining = accountCooldown(data)
        const until = Math.max(asset === 'usdt' ? 0 : remaining?.trx ?? 0, asset === 'trx' ? 0 : remaining?.usdt ?? 0)
        const dueAt = data.dueAt ?? until + 60
        if (!Number.isSafeInteger(dueAt) || dueAt <= Date.now() / 1000 || dueAt < until + 60) {
          return route.fulfill({ status: 409, json: { detail: '预约时间无效' } })
        }
        const job: ScheduledJob = {
          id: 'fixture-job-' + (jobs.length + 1), network, address, asset, botAccount, accountId: data.accountId, below, group,
          dueAt, intervalHours: data.intervalHours, stopRequested: false, lastDueAt: null, status: 'pending', result: null,
        }
        jobs.push(job)
        return route.fulfill({ json: { job, jobs } })
      }
      case '/api/schedule/cancel': {
        calls.cancel.push(data)
        const job = jobs.find(item => item.id === data.id)
        if (!job || !['pending', 'running'].includes(job.status) || job.stopRequested) {
          return route.fulfill({ status: 409, json: { detail: '此预约无法取消' } })
        }
        if (job.status === 'pending') job.status = 'cancelled'
        else job.stopRequested = true
        return route.fulfill({ json: { job, jobs } })
      }
      case '/api/preflight':
        calls.preflight.push(data)
        return route.fulfill({ json: { message: data.botAccount === null
          ? '独立账号的本地状态为已登录' : '个人账号 #' + data.botAccount + ' 的本地状态为已登录' } })
      case '/api/history/clear':
        calls.clearHistory.push(data)
        if (data.confirmed !== true || !Array.isArray(data.ids)) {
          return route.fulfill({ status: 422, json: { detail: '请确认清空范围' } })
        }
        entries = entries.filter(entry => !data.ids.includes(entry.id))
        return route.fulfill({ json: { entries } })
      case '/api/claim': {
        calls.claim.push(data)
        const id = calls.claim.length.toString(16).padStart(32, '0')
        const result = { ...outcomes[outcome], status: outcome }
        const { network, address, asset, botAccount, below, group } = data
        entries.unshift({
          id, timestamp: Date.now(), source: 'web', transactions: [], result,
          data: { network, address, asset, botAccount, accountId: data.accountId, below, group },
        })
        return route.fulfill({ json: { ...result, historyId: id } })
      }
      default:
        return route.abort()
    }
  })
  await page.goto('/')
  await expect(page.getByLabel('接收地址', { exact: true })).toHaveValue(addresses[0])
  await expect(page.getByText(/!nile_usdt/).first()).toBeVisible()
  return calls
}

async function openConfirmation(page: Page) {
  await page.getByRole('button', { name: '申请测试币' }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByRole('button', { name: '确认发送' })).toBeEnabled()
  return dialog
}

type NavItem = '水龙头' | '地址簿' | '操作记录' | '定时任务' | 'Telegram 账号'

function navigationLink(page: Page, name: NavItem) {
  return page.getByRole('navigation', { name: '主导航' }).getByRole('link', { name, exact: true })
}

async function openSidebar(page: Page) {
  const button = page.getByRole('button', { name: '打开侧边栏' })
  const compact = await button.isVisible()
  if (compact && await button.getAttribute('aria-expanded') !== 'true') await button.click()
  await expect(page.getByRole('navigation', { name: '主导航' })).toBeVisible()
  return compact
}

async function navigate(page: Page, name: NavItem) {
  const compact = await openSidebar(page)
  const target = navigationLink(page, name)
  await target.click()
  if (compact) await expect(page.getByRole('navigation', { name: '主导航' })).toBeHidden()
  else await expect(target).toHaveAttribute('aria-current', 'page')
}

async function sidebarAction(page: Page, name: '账号登录' | 'API 设置') {
  await openSidebar(page)
  await page.getByRole('button', { name, exact: true }).click()
}

test('网络箭头不拦截点击，主导航和帮助按钮显示装饰图标', async ({ page }) => {
  await openFaucet(page)
  const arrow = page.locator('.network svg.lucide')
  await expect(arrow).toBeVisible()
  await expect(arrow).toHaveCSS('pointer-events', 'none')

  await openSidebar(page)
  const links: NavItem[] = ['水龙头', '地址簿', '操作记录', '定时任务', 'Telegram 账号']
  for (const name of links) {
    await expect(navigationLink(page, name).locator('svg.lucide[aria-hidden="true"]')).toBeVisible()
  }
  const help = page.getByRole('button', { name: '使用说明', exact: true })
  await expect(help.locator('svg.lucide[aria-hidden="true"]')).toBeVisible()
})

test('多账号任务同时存在，刷新后保留首次时间和账号，可单独停止其中一个', async ({ page }) => {
  const until = Math.floor(Date.now() / 1000) + 3600
  const calls = await openFaucet(page, 'failed', {
    configured: true, accounts: [mockAccount(1, addresses[0], until + 120), mockAccount(2, addresses[1], until)],
  })
  await navigate(page, '定时任务')
  const dialog = page.getByRole('dialog')
  await page.getByRole('button', { name: '设置发送账号' }).click()
  await dialog.getByRole('combobox', { name: '账号来源' }).selectOption('standalone')
  await dialog.getByRole('combobox', { name: '独立账号', exact: true }).selectOption('2')
  await dialog.getByRole('button', { name: '保存设置' }).click()
  await expect(page.getByText('每 25 小时', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: '使用最早时间' }).click()
  await page.getByRole('button', { name: '添加定时任务' }).click()
  await expect(dialog).toContainText('首次执行')
  await expect(dialog).toContainText('每 25 小时')
  expect(calls.schedule).toHaveLength(0)
  await dialog.getByRole('button', { name: '确认预约' }).click()
  const tasks = page.getByRole('region', { name: '领取预约' })
  const task = tasks.filter({ hasText: addresses[1] })
  await expect(task).toContainText('待执行')
  await page.reload()
  await expect(task).toContainText('每 25 小时')
  await expect(task).toContainText('下次执行')
  await expect(task).toContainText('#2')
  await expect(task.locator('time')).toHaveAttribute('datetime', new Date((until + 60) * 1000).toISOString())
  expect(calls.schedule).toEqual([expect.objectContaining({
    botAccount: null, accountId: 2, address: addresses[1], dueAt: until + 60, intervalHours: 25, confirmed: true,
  })])
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  await expect(task).toContainText('#002')
  await page.getByRole('button', { name: '设置发送账号' }).click()
  await dialog.getByRole('combobox', { name: '账号来源' }).selectOption('standalone')
  await dialog.getByRole('combobox', { name: '独立账号', exact: true }).selectOption('1')
  await dialog.getByRole('button', { name: '保存设置' }).click()
  await page.getByRole('button', { name: '使用最早时间' }).click()
  await page.getByRole('button', { name: '添加定时任务' }).click()
  await dialog.getByRole('button', { name: '确认预约' }).click()
  await expect(tasks).toHaveCount(2)
  await page.reload()
  await expect(tasks).toHaveCount(2)
  await task.getByRole('button', { name: '停止任务' }).click()
  await expect(dialog).toContainText('后续所有')
  await expect(dialog).toContainText('#2')
  expect(calls.cancel).toHaveLength(0)
  await dialog.getByRole('button', { name: '确认停止' }).click()
  await expect(task).toBeHidden()
  await expect(tasks).toHaveCount(1)
  await expect(tasks).toContainText('#001')
  await expect(tasks).toContainText('独立账号 #1')
  await expect(tasks.getByRole('button', { name: '停止任务' })).toBeEnabled()
  expect(calls.cancel).toEqual([{ id: 'fixture-job-1' }])
  expect(calls.claim).toHaveLength(0)
})

test('无冷却时可指定首次时间，手动停止后在操作记录查看结果', async ({ page }) => {
  const calls = await openFaucet(page)
  const compact = await openSidebar(page)
  const history = navigationLink(page, '操作记录')
  const schedule = navigationLink(page, '定时任务')
  await expect(history).toHaveAttribute('href', '#history')
  await expect(schedule).toHaveAttribute('href', '#schedule')
  await expect(history).toBeInViewport({ ratio: 1 })
  await expect(schedule).toBeInViewport({ ratio: 1 })
  await schedule.click()
  if (compact) await expect(schedule).toBeHidden()
  else await expect(schedule).toHaveAttribute('aria-current', 'page')
  await expect(page.getByText('仅一次')).toHaveCount(0)
  const when = page.locator('input[type="datetime-local"]').and(page.getByLabel('首次执行时间'))
  await expect(when).toBeVisible()
  // 模拟手机和桌面都按浏览器的本地时区填写，不依赖测试进程的时区。
  const target = await page.evaluate(() => {
    const date = new Date()
    date.setDate(date.getDate() + 1)
    date.setHours(11, 25, 0, 0)
    const pad = (n: number) => String(n).padStart(2, '0')
    return {
      local: `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T11:25`,
      dueAt: date.getTime() / 1000,
    }
  })
  await when.fill(target.local)
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
  await page.getByRole('button', { name: '添加定时任务', exact: true }).click()
  const dialog = page.getByRole('dialog')
  await expect(dialog).toContainText('11:25')
  await expect(dialog).toContainText('每 25 小时')
  expect(calls.schedule).toHaveLength(0)
  await dialog.getByRole('button', { name: '确认预约' }).click()
  const scheduled = page.getByRole('region', { name: '领取预约' })
  await expect(scheduled).toContainText('待执行')
  await expect(scheduled.locator('time')).toHaveAttribute('datetime', new Date(target.dueAt * 1000).toISOString())
  expect(calls.schedule).toEqual([expect.objectContaining({
    address: addresses[0], network: 'nile', asset: 'both', dueAt: target.dueAt, intervalHours: 25, confirmed: true,
  })])
  await scheduled.getByRole('button', { name: '停止任务', exact: true }).click()
  expect(calls.cancel).toHaveLength(0)
  await dialog.getByRole('button', { name: '确认停止' }).click()
  await expect(dialog).toBeHidden()
  await navigate(page, '操作记录')
  await page.locator('details.finished-tasks > summary').click()
  const endedTask = page.getByRole('region', { name: '领取预约' })
  await expect(endedTask).toBeVisible()
  await expect(endedTask).toContainText('已停止')
  await expect(endedTask).toContainText(addresses[0])
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
  expect(calls.cancel).toEqual([{ id: 'fixture-job-1' }])
  expect(calls.schedule).toHaveLength(1)
  expect(calls.claim).toHaveLength(0)
})

test('首页快捷入口可以查记录和选最早时间，关闭确认框不创建任务', async ({ page }) => {
  const until = Math.floor(Date.now() / 1000) + 3600
  const calls = await openFaucet(page, 'failed', { cooldowns: { 1: { nile: { trx: until, usdt: until + 120 } } } })
  await page.getByRole('link', { name: '查看操作记录' }).click()
  await expect(page.getByRole('heading', { name: '申请记录' })).toBeVisible()
  await page.getByRole('link', { name: '前往水龙头' }).click()
  await page.getByRole('link', { name: '设置定时任务' }).click()
  await page.getByRole('button', { name: '使用最早时间' }).click()
  const time = await page.getByLabel('首次执行时间').inputValue()
  expect(await page.evaluate(value => new Date(value).getTime() / 1000, time)).toBe(until + 180)
  await page.getByRole('button', { name: '添加定时任务' }).click()
  await page.getByRole('dialog').getByRole('button', { name: '取消' }).click()
  expect(calls.schedule).toHaveLength(0)
  expect(calls.claim).toHaveLength(0)
})

test('双币预览不发送，查询后切换网络清除旧余额并更新指令', async ({ page }) => {
  const calls = await openFaucet(page)
  await expect(page.getByRole('button', { name: '双币领取' })).toHaveAttribute('aria-pressed', 'true')
  const preview = page.locator('section').filter({ has: page.getByRole('heading', { name: '指令预览' }) })
  await expect(preview.getByText('TRX 领取', { exact: true })).toBeVisible()
  await expect(preview.getByText('USDT 领取', { exact: true })).toBeVisible()
  expect(calls.check).toHaveLength(0)
  await page.getByRole('button', { name: '查询余额' }).click()
  await expect(page.getByText(/123\.45/).first()).toBeVisible()
  await expect(page.getByText(/67\.89/).first()).toBeVisible()
  expect(calls.check).toEqual([{ network: 'nile', address: addresses[0] }])
  await page.getByLabel('测试网络').selectOption('shasta')
  await expect(page.getByText(/!shasta_usdt/).first()).toBeVisible()
  await expect(page.getByLabel('接收地址', { exact: true })).toHaveValue(addresses[0])
  await expect(page.getByText(/123\.45/)).toHaveCount(0)
  expect(calls.claim).toHaveLength(0)
})

test('搜索编号切换地址，取消确认不会发出申请', async ({ page }) => {
  const calls = await openFaucet(page)
  await page.getByRole('button', { name: '选择地址' }).click()
  const chooser = page.getByRole('dialog')
  await chooser.getByPlaceholder('搜索编号或地址').fill('002')
  await expect(chooser.getByRole('button', { name: /001/ })).toHaveCount(0)
  await chooser.getByRole('button', { name: /002/ }).click()
  await expect(page.getByLabel('接收地址', { exact: true })).toHaveValue(addresses[1])
  const dialog = await openConfirmation(page)
  expect(calls.preflight).toEqual([expect.objectContaining({ address: addresses[1], asset: 'both' })])
  await dialog.getByRole('button', { name: '取消' }).click()
  await expect(dialog).toBeHidden()
  expect(calls.claim).toHaveLength(0)
})

test('双币冷却按账号与网络独立计算，换地址和刷新后仍保留', async ({ page }) => {
  const until = Math.floor(Date.now() / 1000) + 24 * 60 * 60
  const calls = await openFaucet(page, 'failed', { cooldowns: { 1: { nile: { trx: until, usdt: until } } } })
  const cooling = page.getByRole('button', { name: '当前币种冷却中', exact: true })

  async function expectAccountCooldown(botAccount: number, network: string, address: string) {
    await expect.poll(() => calls.cooldown.at(-1)).toMatchObject({
      botAccount, network, address, asset: 'both',
    })
    if (botAccount === 1 && network === 'nile') {
      await expect(cooling).toBeDisabled()
    } else {
      await expect(page.getByRole('button', { name: '申请测试币' })).toBeEnabled()
    }
  }

  async function selectSender(id: number) {
    await page.getByRole('button', { name: '设置发送账号' }).click()
    const settings = page.getByRole('dialog')
    await settings.getByRole('textbox').fill(String(id))
    await settings.getByRole('button', { name: '保存设置' }).click()
  }

  await expectAccountCooldown(1, 'nile', addresses[0])
  await page.getByLabel('接收地址', { exact: true }).fill(addresses[1])
  await expectAccountCooldown(1, 'nile', addresses[1])
  await page.getByLabel('测试网络').selectOption('shasta')
  await expectAccountCooldown(1, 'shasta', addresses[1])
  await page.getByLabel('测试网络').selectOption('nile')
  await expectAccountCooldown(1, 'nile', addresses[1])
  await selectSender(3)
  await expectAccountCooldown(3, 'nile', addresses[1])
  await selectSender(1)
  await expectAccountCooldown(1, 'nile', addresses[1])
  await page.reload()
  await expectAccountCooldown(1, 'nile', addresses[0])
  expect(calls.preflight).toHaveLength(0)
  expect(calls.claim).toHaveLength(0)
})

test('同一账号的 Nile TRX 冷却时，USDT 和双币模式仍可申请', async ({ page }) => {
  const until = Math.floor(Date.now() / 1000) + 24 * 60 * 60
  const calls = await openFaucet(page, 'failed', { cooldowns: { 1: { nile: { trx: until, usdt: 0 } } } })
  const apply = page.getByRole('button', { name: '申请测试币' })
  await expect(apply).toBeEnabled()
  await page.getByRole('button', { name: 'TRX 领取', exact: true }).click()
  await expect(page.getByRole('button', { name: '当前币种冷却中', exact: true })).toBeDisabled()
  await page.getByRole('button', { name: 'USDT 领取', exact: true }).click()
  await expect(apply).toBeEnabled()
  await page.getByRole('button', { name: '双币领取' }).click()
  await expect(apply).toBeEnabled()
  expect(calls.claim).toHaveLength(0)
})

test('首页冷却后预约按 25 小时循环，保留原群组并支持停止', async ({ page }) => {
  const until = Math.floor(Date.now() / 1000) + 86400
  const calls = await openFaucet(page, 'failed', { cooldowns: { 1: { nile: { trx: until, usdt: until } } } })
  const dialog = page.getByRole('dialog')
  const group = page.getByRole('combobox', { name: '领取群组' })
  await expect(page.getByRole('button', { name: '当前币种冷却中' })).toBeDisabled()
  await group.selectOption('zh1')
  await page.getByRole('button', { name: '冷却后自动领取', exact: true }).click()
  const submit = dialog.getByRole('button', { name: '确认预约' })
  await expect(submit).toBeEnabled()
  await expect(dialog).toContainText(groups[1].name)
  expect(calls.preflight).toEqual([expect.objectContaining({ group: 'zh1' })])
  expect(calls.schedule).toHaveLength(0)
  await submit.click()
  const scheduled = page.getByRole('region', { name: '领取预约' })
  await expect(scheduled).toContainText('待执行')
  await expect(scheduled).toContainText(addresses[0])
  await expect(scheduled).toContainText('个人账号 #1')
  await expect(scheduled).toContainText('Nile · TRX + USDT')
  await expect(scheduled).toContainText('每 25 小时')
  await expect(scheduled.locator('time')).toHaveAttribute('datetime', new Date((until + 60) * 1000).toISOString())
  await group.selectOption('zh2')
  await expect(scheduled).toContainText(groups[1].name)
  await page.reload()
  await expect(scheduled).toContainText('待执行')
  await expect(scheduled).toContainText(groups[1].name)
  expect(calls.schedule).toEqual([expect.objectContaining({
    network: 'nile', address: addresses[0], asset: 'both', botAccount: 1, group: 'zh1', confirmed: true,
  })])
  expect(calls.schedule[0]).toMatchObject({ intervalHours: 25, dueAt: until + 60 })
  const cancel = scheduled.getByRole('button', { name: '停止任务', exact: true })
  await cancel.click()
  await dialog.getByRole('button', { name: '返回' }).click()
  await expect(cancel).toBeVisible()
  expect(calls.cancel).toHaveLength(0)
  await cancel.click()
  await dialog.getByRole('button', { name: '确认停止' }).click()
  await expect(scheduled).toBeHidden()
  expect(calls.cancel).toEqual([{ id: 'fixture-job-1' }])
  expect(calls.claim).toHaveLength(0)
})

test('双币申请经确认只提交一次，并显示 Telegram 的拒绝信息', async ({ page }) => {
  const calls = await openFaucet(page)
  const dialog = await openConfirmation(page)
  expect(calls.claim).toHaveLength(0)
  await dialog.getByRole('button', { name: '确认发送' }).click()
  await expect(page.getByText(denied, { exact: false }).first()).toBeVisible()
  await expect(page.getByText(/账号公开群发言受限/)).toHaveCount(0)
  expect(calls.claim).toEqual([expect.objectContaining({
    network: 'nile', address: addresses[0], asset: 'both', botAccount: 1, group: 'en', confirmed: true,
  })])
})

test('切换中文领取群同步预览并只向确认的群申请，重置后记录仍指向原群', async ({ page }) => {
  const calls = await openFaucet(page, 'group_muted')
  const group = page.getByRole('combobox', { name: '领取群组' })
  const preview = page.locator('section').filter({ has: page.getByRole('heading', { name: '指令预览' }) })
  await expect(group).toHaveValue('en')
  for (const target of groups.slice(1)) {
    await group.selectOption({ label: target.name })
    await expect(preview.getByRole('link')).toHaveAttribute('href', target.url)
    await expect.poll(() => calls.preview.at(-1)).toMatchObject({ group: target.id, asset: 'both' })
    await expect.poll(() => calls.cooldown.at(-1)).toMatchObject({ group: target.id, botAccount: 1 })
  }
  expect(calls.preflight).toHaveLength(0)
  const dialog = await openConfirmation(page)
  await expect(dialog).toContainText(groups[2].name)
  expect(calls.preflight).toEqual([expect.objectContaining({ group: 'zh2' })])
  expect(calls.claim).toHaveLength(0)
  await dialog.getByRole('button', { name: '确认发送' }).click()
  const link = page.getByRole('link', { name: '打开目标群组' })
  await expect(link).toHaveAttribute('href', groups[2].url)
  expect(calls.claim).toEqual([expect.objectContaining({ group: 'zh2', confirmed: true })])
  await page.getByRole('button', { name: '重置' }).click()
  await expect(group).toHaveValue('en')
  await expect(preview.getByRole('link')).toHaveAttribute('href', groups[0].url)
  await navigate(page, '操作记录')
  await page.reload()
  await page.getByText('当前群组发言受限', { exact: true }).click()
  await expect(page.getByText(groups[2].name, { exact: false })).toBeVisible()
  await expect(link).toHaveAttribute('href', groups[2].url)
})

test('公开群发言限制在结果和本次会话记录里独立显示', async ({ page }) => {
  const calls = await openFaucet(page, 'restricted')
  const dialog = await openConfirmation(page)
  await dialog.getByRole('button', {name: '确认发送'}).click()
  await expect(page.getByText('账号公开群发言受限')).toBeVisible()
  await expect(page.getByText(restricted)).toBeVisible()
  await expect(page.getByRole('link', {name: '查看限制详情'})).toHaveAttribute('href', 'https://t.me/SpamBot')
  await navigate(page, '操作记录')
  await page.getByText('账号公开群发言受限').click()
  await expect(page.getByText(restricted)).toBeVisible()
  await expect(page.getByRole('link', {name: '查看限制详情'})).toBeVisible()
  expect(calls.claim).toHaveLength(1)
})

for (const [status, title] of [
  ['username_required', '需要设置 Telegram 用户名'],
  ['group_muted', '当前群组发言受限'],
] as const) {
  test(`${title}时，主页和操作记录均保留各币种结果并引导返回目标群组`, async ({ page }) => {
    const calls = await openFaucet(page, status)
    const dialog = await openConfirmation(page)
    await expect(dialog).toContainText('用户名')
    await dialog.getByRole('button', { name: '确认发送' }).click()

    async function expectGroupResult() {
      await expect(page.getByText(title, { exact: true })).toBeVisible()
      for (const line of outcomes[status].lines) {
        await expect(page.getByText(line, { exact: true })).toBeVisible()
      }
      const link = page.getByRole('link', { name: '打开目标群组' })
      await expect(link).toBeVisible()
      await expect(link).toHaveAttribute('href', 'https://t.me/TronOfficialDevelopersGroupEn')
      await expect(page.getByRole('link', { name: '查看限制详情' })).toHaveCount(0)
      await expect(page.locator('a[href="https://t.me/SpamBot"]')).toHaveCount(0)
    }

    await expectGroupResult()
    await navigate(page, '操作记录')
    await expect(page.getByRole('heading', { name: '申请记录' })).toBeVisible()
    await page.getByText(title, { exact: true }).click()
    await expectGroupResult()
    expect(calls.claim).toHaveLength(1)
  })
}

test('单币选择同步更新预览和申请，结果显示余额变化', async ({ page }) => {
  const calls = await openFaucet(page, 'increased')
  const trx = page.getByRole('button', { name: 'TRX 领取', exact: true })
  await trx.click()
  await expect(trx).toHaveAttribute('aria-pressed', 'true')
  await expect(page.getByText(/!nile_usdt/)).toHaveCount(0)
  await expect(page.getByText(/!nile/).first()).toBeVisible()
  const dialog = await openConfirmation(page)
  await dialog.getByRole('button', { name: '确认发送' }).click()
  await expect(page.getByText(increased, { exact: false }).first()).toBeVisible()
  expect(calls.claim).toEqual([expect.objectContaining({ asset: 'trx', confirmed: true })])
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
})

test('设置个人账号和余额阈值，申请记录跨标签页共享，确认后按编号清空', async ({ page }) => {
  const calls = await openFaucet(page)
  await page.getByRole('button', { name: '设置发送账号' }).click()
  const settings = page.getByRole('dialog')
  await settings.getByRole('textbox').fill('0')
  await expect(settings.getByRole('button', {name: '保存设置'})).toBeDisabled()
  await settings.getByRole('textbox').fill('3')
  await settings.getByRole('button', {name: '保存设置'}).click()
  await page.getByRole('button', {name: 'USDT 领取', exact: true}).click()
  await page.getByPlaceholder('不限制余额').fill('12.5')
  const dialog = await openConfirmation(page)
  await expect(dialog.getByText('余额低于 12.5 USDT')).toBeVisible()
  await dialog.getByRole('button', {name: '确认发送'}).click()
  await expect(page.getByText(denied)).toBeVisible()
  expect(calls.claim).toEqual([expect.objectContaining({botAccount: 3, below: '12.5', asset: 'usdt'})])
  await navigate(page, '操作记录')
  await expect(page.getByText('申请失败', { exact: true })).toHaveCount(1)
  await page.reload()
  await page.getByText('申请失败').click()
  await expect(page.getByText(denied)).toBeVisible()
  const other = await page.context().newPage()
  await other.goto('http://127.0.0.1:2250/#history')
  await expect(other.getByText('申请失败', { exact: true })).toBeVisible()
  await page.getByRole('button', {name: '清空记录'}).click()
  expect(calls.clearHistory).toHaveLength(0)
  await page.getByRole('button', {name: '确认清空'}).click()
  await expect(page.getByText(/暂无申请记录/)).toBeVisible()
  expect(calls.clearHistory).toEqual([{ confirmed: true, ids: ['1'.padStart(32, '0')] }])
  await other.reload()
  await expect(other.getByText(/暂无申请记录/)).toBeVisible()
  await other.close()
})

async function mockClipboard(page: Page) {
  await page.addInitScript(() => {
    Object.defineProperty(navigator, 'clipboard', {value: {
      writeText: async (text: string) => { document.body.dataset.copied = text },
    }})
  })
}

test('双币补录直接显示来源、两笔链上到账和可复制的交易哈希', async ({ page }) => {
  await mockClipboard(page)
  const timestamp = Date.UTC(2026, 0, 1, 5, 20)
  const transactions = (['trx', 'usdt'] as const).map((asset, i) => ({
    asset, txid: (i ? 'cd' : 'ab').repeat(32), amount: '2000', timestamp: timestamp + (i + 1) * 15000,
  }))
  const calls = await openFaucet(page, 'failed', { entries: [{
    id: 'f'.repeat(32), timestamp, source: 'backfill', transactions,
    data: { network: 'nile', address: addresses[1], asset: 'both', botAccount: null, group: 'en', below: null },
    result: { code: 0, status: 'increased', lines: [] },
  }] })
  await navigate(page, '操作记录')
  const main = page.getByRole('main')
  for (const label of ['命令行', '补录', '链上已确认', addresses[1]]) {
    await expect(main).toContainText(label)
  }
  for (const tx of transactions) {
    const symbol = tx.asset.toUpperCase()
    await expect(main.getByText('2,000 ' + symbol)).toBeVisible()
    await expect(main.locator('time[datetime="' + new Date(tx.timestamp).toISOString() + '"]')).toBeVisible()
    const link = main.locator('a[href="https://nile.tronscan.org/#/transaction/' + tx.txid + '"]')
    await expect(link).toBeVisible()
    await expect(link).toContainText(tx.txid)
    await main.getByRole('button', { name: '复制 ' + symbol + ' 交易哈希' }).click()
    await expect(page.locator('body')).toHaveAttribute('data-copied', tx.txid)
  }
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
  expect(calls.claim).toHaveLength(0)
  expect(calls.schedule).toHaveLength(0)
})

test('地址簿选择并复制完整指令，手动输入无效地址时禁用发送', async ({ page }) => {
  await mockClipboard(page)
  const calls = await openFaucet(page)
  await navigate(page, '地址簿')
  await page.getByRole('button', {name: /#002/}).click()
  await expect(page.getByLabel('接收地址', {exact: true})).toHaveValue(addresses[1])
  await page.getByRole('button', {name:'复制 !nile_usdt 指令'}).click()
  await expect(page.locator('body')).toHaveAttribute('data-copied', '!nile_usdt ' + addresses[1])
  await page.getByLabel('接收地址', {exact: true}).fill('无效地址')
  await expect(page.getByRole('button', {name:'申请测试币'})).toBeDisabled()
  await expect(page.getByRole('alert')).toContainText('公开地址')
  await page.getByRole('button', {name:'重置'}).click()
  await expect(page.getByLabel('接收地址', {exact: true})).toHaveValue(addresses[0])
  expect(calls.claim).toHaveLength(0)
  expect(calls.preflight).toHaveLength(0)
})

async function expectNoAccountStorage(page: Page) {
  const stored = await page.evaluate(() => JSON.stringify([sessionStorage, localStorage]))
  for (const value of Object.values(account)) expect(stored).not.toContain(value)
}

test('首次登录可补充 API 设置，完成两步验证后明确切换为独立账号', async ({ page }) => {
  const calls = await openFaucet(page)
  const dialog = page.getByRole('dialog')
  const sender = page.getByRole('button', { name: '设置发送账号' })
  await expect(sender).toContainText('个人账号 #1')
  await page.getByRole('combobox', { name: '领取群组' }).selectOption('zh1')
  await sidebarAction(page, '账号登录')
  await dialog.getByRole('button', { name: '去设置 API' }).click()
  await dialog.getByLabel('API ID').fill(account.apiId)
  await dialog.getByLabel('API Hash').fill(account.apiHash)
  await dialog.getByRole('button', { name: '保存设置' }).click()
  await dialog.getByLabel('手机号').fill(account.phone)
  await expect(dialog.getByRole('button', { name: '发送验证码' })).toBeDisabled()
  await dialog.getByLabel('账号备注').fill('测试号')
  await dialog.getByLabel('固定领币地址').fill(addresses[1])
  await dialog.getByRole('button', { name: '发送验证码' }).click()
  await dialog.getByLabel('验证码').fill(account.code)
  await dialog.getByRole('button', { name: '下一步' }).click()
  await dialog.getByLabel('两步验证密码').fill(account.password)
  await expectNoAccountStorage(page)
  await dialog.getByRole('button', { name: '确认登录' }).click()
  await expect(dialog.getByText(/登录成功/).first()).toBeVisible()
  expect(calls.telegram).toEqual([
    { action: 'settings', data: { apiId: account.apiId, apiHash: account.apiHash } },
    { action: 'start', data: { phone: account.phone, replace: false, address: addresses[1], label: '测试号' } },
    { action: 'verify', data: { flow: account.flow, code: account.code } },
    { action: 'password', data: { flow: account.flow, password: account.password } },
  ])
  await dialog.getByRole('button', { name: '使用独立账号' }).click()
  await expect(page.getByLabel('接收地址', { exact: true })).toHaveValue(addresses[1])
  await expect(page.getByLabel('接收地址', { exact: true })).not.toBeEditable()
  const confirm = await openConfirmation(page)
  await expect(confirm).toContainText(addresses[1])
  await expect(confirm).toContainText(groups[1].name)
  await confirm.getByRole('button', { name: '取消' }).click()
  await expect(confirm).toBeHidden()
  expect(calls.preflight).toEqual([expect.objectContaining({ botAccount: null, accountId: 1, address: addresses[1], group: 'zh1' })])
  expect(calls.claim).toHaveLength(0)
  await expectNoAccountStorage(page)
})

test('侧边栏 API 设置不回填密钥，关闭验证码窗口取消流程并保留原发送账号', async ({ page }) => {
  const calls = await openFaucet(page, 'failed', { configured: true })
  const dialog = page.getByRole('dialog')
  await sidebarAction(page, 'API 设置')
  await expect(dialog.getByLabel('API Hash')).toHaveValue('')
  await dialog.getByRole('button', { name: '关闭', exact: true }).click()
  await sidebarAction(page, '账号登录')
  await dialog.getByLabel('手机号').fill(account.phone)
  await expect(dialog.getByRole('button', { name: '发送验证码' })).toBeDisabled()
  await dialog.getByLabel('账号备注').fill('测试号')
  await dialog.getByLabel('固定领币地址').fill(addresses[1])
  await dialog.getByRole('button', { name: '发送验证码' }).click()
  await dialog.getByLabel('验证码').fill(account.code)
  await dialog.getByRole('button', { name: '关闭', exact: true }).click()
  await expect(dialog).toBeHidden()
  await expect.poll(() => calls.telegram).toEqual([
    { action: 'start', data: { phone: account.phone, replace: false, address: addresses[1], label: '测试号' } },
    { action: 'cancel', data: { flow: account.flow } },
  ])
  await expect(page.getByRole('button', { name: '设置发送账号' })).toContainText('个人账号 #1')
  await expectNoAccountStorage(page)
  expect(calls.claim).toHaveLength(0)
  expect(calls.preflight).toHaveLength(0)
})

test('侧栏按纵向排列，窄屏点击后自动关闭，账号入口不遮挡页面', async ({ page, isMobile }) => {
  const calls = await openFaucet(page)
  const compact = await openSidebar(page)
  expect(compact).toBe(isMobile)
  const links = ['水龙头', '地址簿', '定时任务', '操作记录', 'Telegram 账号'] as const
  const positions = []
  for (const name of links) {
    const item = navigationLink(page, name)
    await expect(item).toBeInViewport({ ratio: 1 })
    positions.push((await item.boundingBox())!.y)
  }
  expect(new Set(positions).size).toBe(links.length)
  const accounts = navigationLink(page, 'Telegram 账号')
  await expect(accounts).toHaveAttribute('href', '#accounts')
  await accounts.click()
  await expect(page.getByRole('button', { name: '添加账号', exact: true })).toBeVisible()
  if (compact) await expect(accounts).toBeHidden()
  else await expect(accounts).toHaveAttribute('aria-current', 'page')
  await navigate(page, '水龙头')
  await expect(page.getByLabel('接收地址', { exact: true })).toBeVisible()
  expect(calls.telegram).toEqual([])
  expect(calls.claim).toEqual([])
})

test('切换独立账号时锁定各自的收款地址，冷却状态和预约请求随所选账号变化', async ({ page }) => {
  const until = Math.floor(Date.now() / 1000) + 3600
  const calls = await openFaucet(page, 'failed', {
    configured: true, accounts: [mockAccount(1, addresses[0], until), mockAccount(2, addresses[1])],
  })
  const address = page.getByLabel('接收地址', { exact: true })
  const dialog = page.getByRole('dialog')
  async function pick(id: number) {
    await page.getByRole('button', { name: '设置发送账号' }).click()
    await dialog.getByRole('combobox', { name: '账号来源' }).selectOption('standalone')
    await dialog.getByRole('combobox', { name: '独立账号', exact: true }).selectOption(String(id))
    await dialog.getByRole('button', { name: '保存设置' }).click()
    await expect(address).toHaveValue(addresses[id - 1])
    await expect(address).not.toBeEditable()
    await expect.poll(() => calls.cooldown.at(-1)).toMatchObject({
      network: 'nile', asset: 'both', botAccount: null, accountId: id, address: addresses[id - 1],
    })
  }
  await pick(1)
  await expect(page.getByRole('button', { name: '当前币种冷却中' })).toBeDisabled()
  await pick(2)
  const confirm = await openConfirmation(page)
  await expect(confirm).toContainText(addresses[1])
  expect(calls.preflight).toEqual([expect.objectContaining({ accountId: 2, botAccount: null, address: addresses[1] })])
  await confirm.getByRole('button', { name: '取消' }).click()
  await pick(1)
  await page.getByRole('button', { name: '冷却后自动领取' }).click()
  await expect(dialog).toContainText(addresses[0])
  await dialog.getByRole('button', { name: '确认预约' }).click()
  await expect(page.getByRole('region', { name: '领取预约' })).toContainText(addresses[0])
  expect(calls.schedule).toEqual([expect.objectContaining({
    accountId: 1, botAccount: null, address: addresses[0], confirmed: true,
  })])
  await pick(2)
  await expect(page.getByRole('region', { name: '领取预约' })).toContainText(addresses[0])
  expect(calls.claim).toEqual([])
})

test('新增独立账号必须手选地址，原账号及其绑定不被覆盖', async ({ page }) => {
  const calls = await openFaucet(page, 'failed', { configured: true, accounts: [mockAccount(1, addresses[0])] })
  await navigate(page, 'Telegram 账号')
  await page.getByRole('button', { name: '添加账号', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '添加 Telegram 账号' })
  await dialog.getByLabel('手机号').fill(account.phone)
  await dialog.getByLabel('账号备注').fill('测试号 2')
  await expect(dialog.getByLabel('固定领币地址')).toHaveValue('')
  await expect(dialog.getByRole('button', { name: '发送验证码' })).toBeDisabled()
  await dialog.getByRole('button', { name: '选择地址' }).click()
  await page.getByPlaceholder('搜索编号或地址').fill('002')
  await page.getByRole('button', { name: /002/ }).click()
  await expect(dialog.getByLabel('固定领币地址')).toHaveValue(addresses[1])
  await dialog.getByRole('button', { name: '发送验证码' }).click()
  await dialog.getByLabel('验证码').fill(account.code)
  await dialog.getByRole('button', { name: '下一步' }).click()
  await dialog.getByLabel('两步验证密码').fill(account.password)
  await dialog.getByRole('button', { name: '确认登录' }).click()
  await dialog.getByRole('button', { name: '使用独立账号' }).click()
  await expect(page.getByLabel('接收地址', { exact: true })).toHaveValue(addresses[1])
  await expect.poll(() => calls.cooldown.at(-1)).toMatchObject({ botAccount: null, accountId: 2 })
  expect(calls.telegram[0]).toEqual({
    action: 'start', data: { phone: account.phone, replace: false, label: '测试号 2', address: addresses[1] },
  })
  await navigate(page, 'Telegram 账号')
  await expect(page.locator('article[data-account-id]')).toHaveCount(2)
  await expect(page.locator('[data-account-id="1"]')).toContainText(addresses[0])
  await expect(page.locator('[data-account-id="2"]')).toContainText(addresses[1])
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
  await expectNoAccountStorage(page)
  expect(calls.claim).toEqual([])
})

test('绑定修改需二次确认，重新登录只指定当前账号且不改绑', async ({ page }) => {
  const calls = await openFaucet(page, 'failed', { configured: true, accounts: [mockAccount(1, addresses[0])] })
  await navigate(page, 'Telegram 账号')
  const row = page.locator('article[data-account-id="1"]')
  await row.getByRole('button', { name: '编辑绑定' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel('固定领币地址').fill(addresses[1])
  await dialog.getByLabel('账号备注').fill('新备注')
  await dialog.getByRole('button', { name: '核对绑定' }).click()
  expect(calls.telegram).toHaveLength(0)
  await expect(dialog).toContainText(addresses[1])
  await dialog.getByRole('button', { name: '确认绑定' }).click()
  await expect(row).toContainText(addresses[1])
  await expect(row).toContainText('新备注')
  expect(calls.telegram).toEqual([{
    action: 'bind', data: {
      accountId: 1, address: addresses[1], label: '新备注',
      expectedAddress: addresses[0], expectedLabel: '测试号 1', confirmed: true,
    },
  }])
  await row.getByRole('button', { name: '重新登录' }).click()
  await dialog.getByLabel('手机号').fill(account.phone)
  await dialog.getByRole('button', { name: '发送验证码' }).click()
  await dialog.getByLabel('验证码').fill(account.code)
  await dialog.getByRole('button', { name: '下一步' }).click()
  await dialog.getByLabel('两步验证密码').fill(account.password)
  await dialog.getByRole('button', { name: '确认登录' }).click()
  await dialog.getByRole('button', { name: '使用独立账号' }).click()
  await expect(page.getByLabel('接收地址', { exact: true })).toHaveValue(addresses[1])
  expect(calls.telegram[1]).toEqual({ action: 'start', data: { phone: account.phone, replace: true, accountId: 1 } })
  await navigate(page, 'Telegram 账号')
  await expect(page.locator('article[data-account-id]')).toHaveCount(1)
  await expect(row).toContainText('新备注')
  await expectNoAccountStorage(page)
  expect(calls.claim).toEqual([])
})

test('改绑当前使用账号后，刷新会切换固定地址和预览', async ({ page }) => {
  const calls = await openFaucet(page, 'failed', { accounts: [mockAccount(1, addresses[0])] })
  await navigate(page, '水龙头')
  await page.getByRole('button', { name: '设置发送账号' }).click()
  const settings = page.getByRole('dialog')
  await settings.getByRole('combobox', { name: '账号来源' }).selectOption('standalone')
  await settings.getByRole('combobox', { name: '独立账号', exact: true }).selectOption('1')
  await settings.getByRole('button', { name: '保存设置' }).click()
  const address = page.getByLabel('接收地址', { exact: true })
  await expect(address).toHaveValue(addresses[0])
  await expect(address).not.toBeEditable()
  await navigate(page, 'Telegram 账号')
  const row = page.locator('article[data-account-id="1"]')
  await row.getByRole('button', { name: '编辑绑定' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel('固定领币地址').fill(addresses[1])
  await dialog.getByRole('button', { name: '核对绑定' }).click()
  await dialog.getByRole('button', { name: '确认绑定' }).click()
  await navigate(page, '水龙头')
  await expect(address).toHaveValue(addresses[1])
  await expect(address).not.toBeEditable()
  await expect.poll(() => calls.preview.at(-1)).toMatchObject({
    accountId: 1, botAccount: null, address: addresses[1],
  })
  expect(calls.claim).toEqual([])
})

test('操作记录显示实际使用的独立账号编号与备注', async ({ page }) => {
  const recorded: HistoryEntry = {
    id: 'c'.repeat(32),
    source: 'web',
    timestamp: Date.now(),
    data: {
      network: 'nile', address: addresses[1], asset: 'trx', botAccount: null,
      accountId: 2, below: null, group: 'en',
    },
    result: { code: 1, status: 'failed', lines: ['本次失败'] },
    transactions: [],
  }
  await openFaucet(page, 'failed', {
    accounts: [mockAccount(1, addresses[0]), mockAccount(2, addresses[1])],
    entries: [recorded],
  })
  await navigate(page, '操作记录')
  const row = page.locator('article').filter({ hasText: addresses[1] })
  await expect(row).toContainText('测试号 2 #2')
  await expect(row).not.toContainText('独立账号 #1')
})

test('低矮手机视口可滚动侧栏并打开底部账号设置', async ({ page }) => {
  await openFaucet(page)
  await page.setViewportSize({ width: 390, height: 375 })
  await page.getByRole('button', { name: '打开侧边栏' }).click()
  const sidebar = page.locator('#app-sidebar')
  await expect(sidebar).toBeVisible()
  expect(await sidebar.evaluate(node => node.scrollHeight > node.clientHeight)).toBe(true)
  const settings = sidebar.getByRole('button', { name: 'API 设置' })
  await sidebar.evaluate(node => node.scrollTo({ top: node.scrollHeight }))
  await expect(settings).toBeInViewport()
  await settings.click()
  await expect(page.getByRole('dialog', { name: 'API 设置' })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
})

test('旧预约和循环任务分别展示，运行中可以停止后续轮次', async ({ page }) => {
  const dueAt = Math.floor(Date.now() / 1000)
  const common = {
    network: 'nile', group: 'en', asset: 'both', below: null, botAccount: null,
    accountId: 1, address: addresses[0], dueAt, stopRequested: false, lastDueAt: null, result: null,
  } as const
  const calls = await openFaucet(page, 'failed', { jobs: [
    { ...common, id: 'new', status: 'running', intervalHours: 25, lastDueAt: dueAt - 90000,
      result: { code: 3, status: 'uncertain', lines: ['上轮未确认'] } },
    { ...common, id: 'old', status: 'pending', intervalHours: null, dueAt: dueAt + 123 },
  ] })
  await navigate(page, '定时任务')
  const cards = page.getByRole('region', { name: '领取预约' })
  const running = cards.filter({ hasText: '每 25 小时' })
  await expect(running).toContainText('上轮未确认')
  await expect(cards.filter({ hasText: '旧预约' })).toContainText('执行后结束')
  await running.getByRole('button', { name: '停止任务' }).click()
  await page.getByRole('dialog').getByRole('button', { name: '确认停止' }).click()
  await expect(running).toContainText('本轮结束后停止')
  await expect(running.getByRole('button', { name: '停止任务' })).toBeHidden()
  await expect(cards.getByRole('button', { name: '取消旧预约' })).toBeEnabled()
  expect(calls.cancel).toEqual([{ id: 'new' }])
  expect(calls.claim).toHaveLength(0)
})
