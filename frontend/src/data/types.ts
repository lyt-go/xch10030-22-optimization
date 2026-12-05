/** 工作台的记录、分页结果与操作回执。 */

export type EntryRow = {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  [field: string]: string | number | boolean
}

export type ModuleMeta = {
  key: string
  name: string
  entity: string
  desc: string
  fields: string[]
  statuses: string[]
  actions: string[]
  actionTargets: Record<string, string>
  hold?: { action: string; source: string; match_field: string; source_status: string; message: string } | null
  metrics: string[]
}

export type PageResult = {
  items: EntryRow[]
  total: number
  page: number
  size: number
}

export type ActionResult = {
  ok: boolean
  message: string
  entry?: EntryRow | null
  code?: string | null
  duplicate?: boolean
  counted?: boolean | null
}

export type HandoverStep = {
  版本: number
  方案ID: number
  序号: number
  工序: string
  工艺: string
  材料: string
  前置条件: string
  前置工序: number[]
  状态: string
  已完成: boolean
  已领取: boolean
  条件满足: boolean
  阻塞工序: number[]
  证据: Record<string, unknown>[]
  承接自版本: number | null
  需要领取: boolean
  当前可领取: boolean
}

export type Handover = {
  artifact: string
  artifact_code: string
  plan: {
    id: number
    方案标识: string
    版本: number
    修订自: number | null
    修订说明: string
    状态: string
  }
  versions: {
    id: number
    版本: number
    状态: string
    当前版本: boolean
    修订编号: string
    修订说明: string
    已完成数: number
    待办数: number
    步骤: HandoverStep[]
  }[]
  steps: HandoverStep[]
  待办: { 版本: number; 序号: number; 工序: string; 状态: string; 前置条件: string; 阻塞工序: number[]; 当前可领取: boolean }[]
  下一道待领工序: HandoverStep | null
  历史实施证据: Record<string, unknown>[]
  显微检查: {
    版本: number
    序号: number
    工序: string
    状态: string
    已完成: boolean
    已领取: boolean
    需要领取: boolean
    当前可领取: boolean
    阻塞工序: number[]
    证据: Record<string, unknown>[]
  } | null
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}
