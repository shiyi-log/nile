import { expect, test, type Page } from '@playwright/test'

const credentials = { username: 'nile_admin', password: 'fixture-only-password' }

async function mockAdmin(page: Page, authenticated = false) {
  const calls = { login: [] as unknown[], logout: [] as unknown[], business: [] as string[] }
  const session = () => ({
    required: true, authenticated,
    username: authenticated ? credentials.username : null,
    expiresAt: authenticated ? Math.floor(Date.now() / 1000) + 3600 : null,
  })
  // 登录用例只加载本次构建的静态文件和模拟接口，禁止回落到本机或外部服务。
  await page.context().route('**/*', async route => {
    const req = route.request()
    const { origin, pathname, search } = new URL(req.url())
    if (origin !== 'http://127.0.0.1:2250') return route.abort()
    if (!pathname.startsWith('/api/')) {
      if (req.method() !== 'GET') return route.abort()
      if (pathname === '/') return route.fulfill({ path: 'dist/index.html' })
      if (pathname === '/drop.svg' || /^\/assets\/[\w.-]+$/.test(pathname)) {
        return route.fulfill({ path: 'dist' + pathname })
      }
      return route.abort()
    }
    if (pathname === '/api/auth/session' && req.method() === 'GET') {
      return route.fulfill({ json: session() })
    }
    if (pathname.startsWith('/api/auth/')) {
      if (req.method() !== 'POST' || search || req.headers()['x-nile-client'] !== 'web' ||
          !req.headers()['content-type']?.startsWith('application/json')) {
        return route.fulfill({ status: 403, json: { detail: '登录请求无效' } })
      }
      const body = req.postDataJSON()
      if (pathname === '/api/auth/login') {
        calls.login.push(body)
        if (body.username !== credentials.username || body.password !== credentials.password) {
          return route.fulfill({ status: 401, json: { detail: '用户名或密码错误。' } })
        }
        authenticated = true
        return route.fulfill({ json: session() })
      }
      if (pathname === '/api/auth/logout') {
        calls.logout.push(body)
        authenticated = false
        return route.fulfill({ json: session() })
      }
      return route.abort()
    }
    calls.business.push(pathname)
    if (!authenticated) return route.fulfill({ status: 401, json: { detail: '登录已过期，请重新登录。' } })
    if (req.method() !== 'GET') return route.abort()
    if (pathname === '/api/state') {
      const cooldown = { trx: 0, usdt: 0 }
      return route.fulfill({ json: {
        addresses: [], groups: [], accounts: [], standalone: false,
        cooldowns: { nile: cooldown, shasta: cooldown },
      } })
    }
    if (pathname === '/api/history') return route.fulfill({ json: { entries: [] } })
    if (pathname === '/api/schedule') return route.fulfill({ json: { jobs: [] } })
    return route.abort()
  })
  return { calls, expire: () => { authenticated = false } }
}

function signInHeading(page: Page) {
  return page.getByRole('heading', { name: '管理员登录', level: 1 })
}

async function expectGuarded(page: Page) {
  await expect(signInHeading(page)).toBeVisible()
  await expect(page.locator('#app-sidebar')).toHaveCount(0)
  await expect(page.getByRole('heading', { name: '申请记录' })).toHaveCount(0)
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
}

test('登录前隔离业务数据，支持显隐密码、错误反馈和回车登录，退出后重新检查会话', async ({ page }) => {
  const { calls } = await mockAdmin(page)
  await page.goto('/#history')
  await expectGuarded(page)
  expect(calls.business).toEqual([])
  const user = page.getByLabel('用户名', { exact: true })
  const password = page.getByLabel('密码', { exact: true })
  await user.fill(credentials.username)
  await password.fill('fixture-wrong')
  await expect(password).toHaveAttribute('type', 'password')
  const show = page.getByRole('button', { name: '显示密码', exact: true })
  await expect(show.locator('svg.lucide-eye[aria-hidden="true"]')).toBeVisible()
  await show.click()
  await expect(password).toHaveAttribute('type', 'text')
  const hide = page.getByRole('button', { name: '隐藏密码', exact: true })
  await expect(hide.locator('svg.lucide-eye-off[aria-hidden="true"]')).toBeVisible()
  await hide.click()
  await expect(password).toHaveAttribute('type', 'password')
  expect(calls.login).toEqual([])
  await page.getByRole('button', { name: '登录', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText(/用户名|密码/)
  expect(calls.login).toEqual([{ username: credentials.username, password: 'fixture-wrong' }])
  expect(calls.business).toEqual([])
  await user.fill(credentials.username)
  await password.fill(credentials.password)
  await password.press('Enter')
  await expect(page.getByRole('heading', { name: '申请记录' })).toBeVisible()
  await expect(page).toHaveURL(/#history$/)
  await expect(signInHeading(page)).toHaveCount(0)
  expect(calls.login).toHaveLength(2)
  expect(calls.login[1]).toEqual(credentials)
  expect(calls.business).toContain('/api/history')
  const stored = await page.evaluate(() => JSON.stringify([sessionStorage, localStorage]))
  expect(stored).not.toContain(credentials.password)
  expect(page.url()).not.toContain(credentials.password)

  await page.reload()
  await expect(page.getByRole('heading', { name: '申请记录' })).toBeVisible()
  const menu = page.getByRole('button', { name: '打开侧边栏' })
  if (await menu.isVisible()) await menu.click()
  await page.getByRole('button', { name: '退出登录', exact: true }).click()
  await expectGuarded(page)
  expect(calls.logout).toEqual([{}])
  const count = calls.business.length
  await page.reload()
  await expectGuarded(page)
  expect(calls.business).toHaveLength(count)
})

test('会话失效后请求返回 401，立即收起管理界面并允许重新登录', async ({ page }) => {
  const { calls, expire } = await mockAdmin(page, true)
  await page.goto('/#history')
  const refresh = page.getByRole('button', { name: '刷新', exact: true })
  await expect(refresh).toBeEnabled()
  expire()
  await refresh.click()
  await expectGuarded(page)
  expect(calls.login).toEqual([])
  expect(calls.business.filter(path => path === '/api/history')).toHaveLength(2)
  await page.getByLabel('用户名', { exact: true }).fill(credentials.username)
  await page.getByLabel('密码', { exact: true }).fill(credentials.password)
  await page.getByRole('button', { name: '登录', exact: true }).click()
  await expect(page.getByRole('heading', { name: '申请记录' })).toBeVisible()
  expect(calls.login).toEqual([credentials])
})
