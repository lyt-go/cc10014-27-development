import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type { ActionResult, EntryRow, OverviewResult, PageResult } from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}?${query}`)
  if (!response.ok) throw new Error('业务数据读取失败')
  return await response.json()
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  })
  return await response.json()
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}

export type DependentStatus = {
  module: string
  entry_id: number
  entry: Record<string, unknown>
  upstream: { module: string; id: number; name: string; status: string }[]
  downstream: { module: string; id: number; name: string; status: string }[]
}

export async function fetchDependentStatus(
  moduleKey: string,
  entryId: number,
): Promise<DependentStatus> {
  const response = await request(`/api/cross-module/dependent-status/${moduleKey}/${entryId}`)
  if (!response.ok) throw new Error('跨模块状态查询失败')
  return await response.json()
}

export async function fetchDependencyGraph(): Promise<{ nodes: unknown[]; edges: unknown[] }> {
  const response = await request('/api/cross-module/dependency-graph')
  if (!response.ok) throw new Error('依赖图加载失败')
  return await response.json()
}

// ── 监理撤回签认流程 ──

export type WithdrawPendingItem = {
  回执编号: string
  来源签证: number
  影响工序: string
  窗口id: number
  施工窗口: string
  窗口处置: string
  窗口可恢复: boolean
  恢复状态: string
  撤回时间: string
  撤回人: string
  撤回原因: string
}

export type CrewStartReply = {
  请求id: number
  班组编号: string
  计划工序: string
  本次开工是否受理: string
  下一班时段: string
  回执编号: string
  窗口可恢复: boolean
  说明: string
}

export type Recoverability = {
  计划工序: string
  施工时段: string
  窗口id?: number
  存在: boolean
  撤回中: boolean
  能否直接恢复: boolean
  窗口处置: string
  恢复状态: string
  回执编号: string
  下一班时段: string
  说明: string
}

async function postJson<T>(path: string, payload: Record<string, unknown>): Promise<T> {
  const response = await request(path, { method: 'POST', body: JSON.stringify(payload) })
  return (await response.json()) as T
}

export async function withdrawChange(
  id: number,
  payload: { 撤回人?: string; 撤回原因?: string; 备注?: string },
): Promise<ActionResult> {
  return postJson(`/api/withdrawals/change-orders/${id}/withdraw`, payload)
}

export async function fetchWithdrawalPending(): Promise<{ items: WithdrawPendingItem[]; total: number }> {
  const response = await request('/api/withdrawals/schedule/pending')
  if (!response.ok) throw new Error('撤回待处理清单读取失败')
  return await response.json()
}

export async function restoreWindow(
  payload: { 回执编号: string; 操作人?: string },
): Promise<ActionResult> {
  return postJson('/api/withdrawals/schedule/restore', payload)
}

export async function registerFollowUp(
  payload: { 回执编号: string; 处理结论: string; 处理人?: string },
): Promise<ActionResult> {
  return postJson('/api/withdrawals/schedule/follow-up', payload)
}

export async function fetchRecoverability(process: string, slot?: string): Promise<Recoverability> {
  const query = new URLSearchParams({ process })
  if (slot) query.set('slot', slot)
  const response = await request(`/api/withdrawals/schedule/recoverability?${query.toString()}`)
  if (!response.ok) throw new Error('窗口可恢复性查询失败')
  return await response.json()
}

export async function submitCrewStart(
  payload: { 班组编号: string; 计划工序: string; 施工时段?: string; 备注?: string },
): Promise<CrewStartReply> {
  return postJson('/api/withdrawals/crew/start-request', payload)
}
