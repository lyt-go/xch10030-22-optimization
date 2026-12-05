import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type { ActionResult, EntryRow, Handover, OverviewResult, PageResult } from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters)
  query.set('size', '200')
  const items: EntryRow[] = []
  for (let page = 1; ; page++) {
    query.set('page', String(page))
    const response = await request(`/api/${key}?${query}`)
    if (!response.ok) throw new Error('业务数据读取失败')
    const result: PageResult = await response.json()
    items.push(...result.items)
    if (!result.items.length || items.length >= result.total) {
      return { ...result, items, total: items.length }
    }
  }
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

/** 修订接班单：新版待办 + 历史实施证据，均带版本号。 */
export async function loadHandover(artifact: string, planId?: number): Promise<Handover> {
  const query = new URLSearchParams({ artifact })
  // 指定 planId 时读该方案自己的接班单；不传则跟进最新版，供修复实施领取。
  const path = planId
    ? `/api/restore-plan/${planId}/handover`
    : `/api/restore-process/handover?${query}`
  const response = await request(path)
  if (response.status === 404) throw new Error(`找不到「${artifact}」的修复方案`)
  if (!response.ok) throw new Error('接班单读取失败')
  return await response.json()
}

export async function claimStep(payload: {
  artifact: string
  step_no?: number
  step?: string
  operator?: string
}): Promise<ActionResult> {
  const response = await request('/api/restore-process/claim', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
  return await response.json()
}

export async function submitReceipt(payload: Record<string, unknown>): Promise<ActionResult> {
  const response = await request('/api/restore-process/receipts', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
  return await response.json()
}

export async function publishRevision(
  planId: number,
  payload: {
    reason: string
    cancel_steps?: string[]
    add_steps?: Record<string, unknown>[]
    modify_steps?: Record<string, unknown>[]
  },
): Promise<ActionResult> {
  const response = await request(`/api/restore-plan/${planId}/revisions`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
  return await response.json()
}
