import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type { ActionResult, ActionReceipt, EntryRow, OverviewResult, PageResult } from '@/data/types'

export { moduleMeta }

export type ActionOptions = {
  origin?: string
  receipt?: string
  clientActionId?: string
  simulateWriteFailure?: boolean
}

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
  options: ActionOptions = {},
): Promise<ActionResult> {
  const body = {
    action,
    origin: options.origin,
    receipt: options.receipt || undefined,
    client_action_id: options.clientActionId,
    simulate_write_failure: options.simulateWriteFailure || undefined,
  }
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify(body),
  })
  return await response.json()
}

/** 切页后先查回执，查不到再开一份；审批类动作的“待处理”由回执收口。 */
export async function openReceipt(input: {
  module: string
  action: string
  origin: string
  sourceEntryId?: number
  clientActionId?: string
}): Promise<{ ok: boolean, message: string, receipt?: ActionReceipt }> {
  const response = await request('/api/action-receipts/open', {
    method: 'POST',
    body: JSON.stringify({
      module: input.module,
      action: input.action,
      origin: input.origin,
      source_entry_id: input.sourceEntryId,
      client_action_id: input.clientActionId,
    }),
  })
  return await response.json()
}

export async function fetchReceipts(module: string): Promise<ActionReceipt[]> {
  const response = await request(`/api/action-receipts?module=${encodeURIComponent(module)}`)
  if (!response.ok) throw new Error('动作回执读取失败')
  return await response.json()
}

export async function fetchReceipt(ref: string): Promise<ActionReceipt | null> {
  const response = await request(`/api/action-receipts/${encodeURIComponent(ref)}`)
  if (response.status === 404) return null
  if (!response.ok) throw new Error(`动作回执 ${ref} 读取失败`)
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
