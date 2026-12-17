import { computed, onBeforeUnmount, shallowRef } from 'vue'
import { api, message, type HistoryEntry, type RequestData, type Result } from './api'

type SessionEntry = Pick<HistoryEntry, 'data' | 'result' | 'timestamp'> & { source: 'session'; id?: never; transactions?: never }
export type Entry = HistoryEntry | SessionEntry
const historyStorageName = 'nile.operations.v1'
const limit = 50

function readSession(): SessionEntry[] {
  try {
    const saved = JSON.parse(sessionStorage.getItem(historyStorageName) || '[]')
    if (Array.isArray(saved)) {
      // 旧记录默认发往英文群。标签页缓存不能提供共享记录编号或链上凭据。
      return saved.filter(item => item?.data && Array.isArray(item?.result?.lines) && Number.isFinite(item.timestamp))
        .slice(0, limit).map(({ timestamp, data, result }) => ({
          timestamp, data: { group: 'en', ...data }, result, source: 'session',
        }))
    }
  } catch { /* 浏览器禁用存储时只保留当前页面内的记录。 */ }
  return []
}

export function useOperationHistory() {
  const session = shallowRef(readSession())
  const shared = shallowRef<HistoryEntry[]>([])
  const history = computed(() => [...shared.value, ...session.value].sort((a, b) => b.timestamp - a.timestamp).slice(0, limit))
  const latest = shallowRef<Entry>()
  const historyIssue = shallowRef('')
  const loadingHistory = shallowRef(false)
  const clearingHistory = shallowRef(false)
  let controller: AbortController | undefined

  function saveSession(entries: SessionEntry[]) {
    session.value = entries
    try { sessionStorage.setItem(historyStorageName, JSON.stringify(entries)) } catch { /* 保留内存中的记录。 */ }
  }

  function sameSessionEntry(left: Entry, right: Entry) {
    return left.source === 'session' && left.timestamp === right.timestamp &&
      left.data.network === right.data.network && left.data.address === right.data.address &&
      left.data.asset === right.data.asset && left.data.botAccount === right.data.botAccount &&
      left.data.below === right.data.below && left.data.group === right.data.group &&
      left.result.code === right.result.code && left.result.status === right.result.status &&
      JSON.stringify(left.result.lines) === JSON.stringify(right.result.lines)
  }

  function stopReading() {
    controller?.abort()
    loadingHistory.value = false
  }
  onBeforeUnmount(stopReading)

  async function refreshHistory() {
    if (clearingHistory.value) return
    stopReading()
    controller = new AbortController()
    const { signal } = controller
    loadingHistory.value = true
    try {
      const response = await api.history(signal)
      if (signal.aborted) return
      if (!Array.isArray(response.entries)) throw new Error('本机申请记录格式无效。')
      shared.value = response.entries
      historyIssue.value = ''
    } catch (error) {
      if (!signal.aborted) historyIssue.value = '无法更新本机申请记录。' + message(error)
    } finally {
      if (!signal.aborted) loadingHistory.value = false
    }
  }

  function record(data: RequestData, result: Result, id: string | null) {
    const entry = { data, result, timestamp: Date.now() }
    if (id) {
      // 共享记录只在服务端持久化。先显示本次结果，随后按编号从服务器刷新。
      const row: HistoryEntry = { ...entry, id, source: 'web', transactions: [] }
      latest.value = row
      shared.value = [row, ...shared.value.filter(item => item.id !== id)].slice(0, limit)
    } else {
      const row: SessionEntry = { ...entry, source: 'session' }
      latest.value = row
      saveSession([row, ...session.value].slice(0, limit))
    }
  }

  async function clearHistory(snapshot: Entry[] = history.value) {
    if (clearingHistory.value || !snapshot.length) return
    const ids = snapshot.flatMap(entry => entry.id ? [entry.id] : [])
    // 仅清除打开确认框时看到的记录，清除期间的旧查询不能覆盖操作结果。
    stopReading()
    clearingHistory.value = true
    try {
      if (ids.length) {
        const response = await api.clearHistory(ids)
        if (!Array.isArray(response.entries)) throw new Error('请刷新后核对。')
        shared.value = response.entries
        historyIssue.value = ''
      }
      const current = latest.value
      const clearsLatest = !!current && (current.id
        ? ids.includes(current.id)
        : snapshot.some(entry => sameSessionEntry(entry, current)))
      saveSession(session.value.filter(item => !snapshot.some(entry => sameSessionEntry(entry, item))))
      if (clearsLatest) latest.value = undefined
    } catch (error) {
      historyIssue.value = '清空结果未确认。' + message(error)
    } finally {
      clearingHistory.value = false
    }
  }

  return { history, latest, historyIssue, loadingHistory, clearingHistory, refreshHistory, record, clearHistory }
}
