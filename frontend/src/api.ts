export type Network = 'nile' | 'shasta'
export type Coin = 'trx' | 'usdt'
export type Asset = Coin | 'both'
export type Balances = Record<Coin, string>
export type GroupId = 'en' | 'zh1' | 'zh2'
export interface FaucetGroup {
  id: GroupId
  name: string
  url: string
}
export interface TelegramAccount {
  id: number
  label: string
  address: string | null
  cooldowns: Record<Network, Record<Coin, number>>
}
export interface State {
  addresses: string[]
  cooldowns: Record<Network, Record<Coin, number>>
  groups: FaucetGroup[]
  standalone: boolean
  accounts: TelegramAccount[]
}
export interface RequestData {
  network: Network
  group: GroupId
  address: string
  asset: Asset
  below: string | null
  botAccount: number | null
  accountId?: number | null
}
export interface Result {
  status: 'skipped' | 'increased' | 'failed' | 'uncertain' | 'restricted' | 'username_required' | 'group_muted'
  code: 0 | 1 | 3
  lines: string[]
}
export interface HistoryTransaction {
  asset: Coin
  txid: string
  amount: string
  timestamp: number
}
export interface HistoryEntry {
  id: string
  source: 'web' | 'cli' | 'scheduled' | 'backfill'
  timestamp: number
  data: RequestData
  result: Result
  transactions: HistoryTransaction[]
}
export interface ScheduledJob extends RequestData {
  id: string
  dueAt: number
  intervalHours: 25 | null
  lastDueAt: number | null
  stopRequested: boolean
  status: 'pending' | 'running' | 'cancelled' | 'finished' | 'expired'
  result: Result | null
}

export const networks = { nile: 'Nile', shasta: 'Shasta' }
export const assets = { trx: 'TRX', usdt: 'USDT', both: 'TRX + USDT' }
export const claimLabels = { trx: 'TRX 领取', usdt: 'USDT 领取', both: '双币领取' }
export function commandCoin(command: string): Coin {
  return command.split(' ')[0].endsWith('_usdt') ? 'usdt' : 'trx'
}
export const coins = ['trx', 'usdt'] as const
export const statuses = {
  skipped: '已跳过',
  increased: '观察到余额增加',
  failed: '申请失败',
  restricted: '账号公开群发言受限',
  username_required: '需要设置 Telegram 用户名',
  group_muted: '当前群组发言受限',
  uncertain: '结果待确认',
}

export function sender(id: number | null, accountId?: number | null, label?: string) {
  if (id != null) return '个人账号 #' + id
  return (label || '独立账号') + ' #' + (accountId ?? 1)
}

export function message(error: unknown) {
  return error instanceof Error ? error.message : '请求未完成，请检查本地服务。'
}

export class RequestError extends Error {
  constructor(public readonly status: number, detail: string) {
    super(detail)
  }
}

export interface AdminSession {
  required: boolean
  authenticated: boolean
  username: string | null
  expiresAt: number | null
}

export const admin = {
  session: () => request<AdminSession>('auth/session'),
  login: (username: string, password: string) => request<AdminSession>('auth/login', { username, password }),
  logout: () => request<AdminSession>('auth/logout', {}),
}

async function request<T>(path: string, data?: object, signal?: AbortSignal): Promise<T> {
  const response = await fetch('/api/' + path, {
    method: data ? 'POST' : 'GET',
    headers: { 'X-Nile-Client': 'web', ...(data ? { 'Content-Type': 'application/json' } : {}) },
    body: data ? JSON.stringify(data) : undefined,
    cache: 'no-store',
    signal,
  }).catch((error) => {
    if (signal?.aborted) throw error
    throw new Error('无法连接服务，请检查网络后重试。')
  })
  if (response.status === 401 && !path.startsWith('auth/')) {
    window.dispatchEvent(new Event('nile:unauthorized'))
  }
  const payload = await response.json().catch(() => null)
  if (!response.ok || !payload) {
    throw new RequestError(response.status, typeof payload?.detail === 'string' ? payload.detail : '本地服务未返回有效结果。')
  }
  return payload as T
}

export type AccountPanel = 'login' | 'settings'
export interface TelegramStatus {
  configured: boolean
  loggedIn: boolean
  apiIdHint: string | null
}

export const telegram = {
  status: () => request<TelegramStatus>('telegram/status'),
  save: (apiId: string, apiHash: string) =>
    request<TelegramStatus>('telegram/settings', { apiId, apiHash }),
  bind: (accountId: number, address: string, label: string, expectedAddress: string | null, expectedLabel: string) =>
    request<Pick<TelegramAccount, 'id' | 'address' | 'label'>>('telegram/bind',
      { accountId, address, label, expectedAddress, expectedLabel, confirmed: true }),
  start: (phone: string, replace: boolean, address: string, label: string, accountId?: number) =>
    request<{ flow: string; step: 'code' }>('telegram/start', replace
      ? { phone, replace, accountId } : { phone, replace, address, label }),
  verify: (flow: string, code: string) =>
    request<{ step: 'password' } | { step: 'done'; accountId: number }>('telegram/verify', { flow, code }),
  password: (flow: string, password: string) =>
    request<{ step: 'done'; accountId: number }>('telegram/password', { flow, password }),
  cancel: (flow: string) => request<{ ok: true }>('telegram/cancel', { flow }),
}

export const api = {
  state: () => request<State>('state'),
  history: (signal: AbortSignal) => request<{ entries: HistoryEntry[] }>('history', undefined, signal),
  clearHistory: (ids: string[]) =>
    request<{ entries: HistoryEntry[] }>('history/clear', { confirmed: true, ids }),
  schedule: () => request<{ jobs: ScheduledJob[] }>('schedule'),
  reserve: (data: RequestData, dueAt: number) =>
    request<{ job: ScheduledJob; jobs: ScheduledJob[] }>('schedule', { ...data, dueAt, intervalHours: 25, confirmed: true }),
  cancelSchedule: (id: string) => request<{ job: ScheduledJob; jobs: ScheduledJob[] }>('schedule/cancel', { id }),
  preview: (data: RequestData, signal: AbortSignal) =>
    request<{ commands: string[] }>('preview', data, signal),
  cooldown: (data: RequestData, signal: AbortSignal) =>
    request<Record<Coin, number>>('cooldown', data, signal),
  check: (data: Pick<RequestData, 'address' | 'network'>, signal: AbortSignal) =>
    request<Balances>('check', data, signal),
  preflight: (data: RequestData) => request<{ message: string }>('preflight', data),
  claim: (data: RequestData) =>
    request<Result & { historyId: string | null }>('claim', { ...data, confirmed: true }),
}
