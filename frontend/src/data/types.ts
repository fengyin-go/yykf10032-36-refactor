/** 纯前端数据层的公共类型：与全栈版后端返回的结构保持一致，换回后端时页面不用改。 */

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
  entry?: EntryRow
  receipt?: ActionReceipt
}

/** 跨工作台动作回执：切页后靠它接续待处理动作。 */
export type ActionReceipt = {
  ref: string
  client_action_id?: string | null
  module: string
  action: string
  kind: 'review' | 'review_withdraw' | 'fault_confirm'
  action_stage?: string | null
  origin?: string | null
  target_module?: string | null
  source_entry_id?: number | null
  status: 'pending' | 'committed' | 'dispatched' | 'withdrawn' | 'failed'
  fault_entry_id?: number | null
  fault_draft_written?: boolean
  repair_entry_id?: number | null
  confirmable?: boolean
  withdrawable?: boolean
  dispatchable?: boolean
  withdraw_outcome?: string | null
  outcome?: string | null
  effective?: boolean | null
  linked_review_ref?: string | null
  retained_repair_entry_id?: number | null
  message?: string
  created_at?: string
  updated_at?: string
  events?: { at: string, event: string }[]
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}
