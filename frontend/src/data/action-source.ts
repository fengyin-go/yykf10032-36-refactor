/** 动作来源判断：巡检审核 → 故障继续处置共用一套动作归属。
 *
 * 页面只从这里问“这个动作由谁发起、切换页面后要不要接续回执”，
 * 不再各自写一份判断。
 */
import type { ActionReceipt } from './types'

export type ActionKind = 'review' | 'review_withdraw' | 'fault_confirm' | 'generic'

export type ActionSource = {
  module: string
  action: string
  kind: ActionKind
  targetModule?: string
  allowedOrigins: string[]
  acceptsReceipt: boolean
  producesReceipt: boolean
}

const ACTION_ALIASES: Record<string, string> = {
  撤回: '撤回审核',
  撤回审核结果: '撤回审核',
  撤销审核: '撤回审核',
  撤销审核结果: '撤回审核',
  撤回巡检审核: '撤回审核',
  审核: '审核结果',
  审核通过: '审核结果',
  确认: '确认故障',
}

const ACTION_SOURCES: Record<string, ActionSource> = {
  'check_result|审核结果': {
    module: 'check_result',
    action: '审核结果',
    kind: 'review',
    targetModule: 'fault_report',
    allowedOrigins: ['check_result'],
    acceptsReceipt: false,
    producesReceipt: true,
  },
  'check_result|撤回审核': {
    module: 'check_result',
    action: '撤回审核',
    kind: 'review_withdraw',
    targetModule: 'fault_report',
    // 原经手人可以在巡检记录里撤回，也可以在故障上报页面接续回执后撤回。
    allowedOrigins: ['check_result', 'fault_report'],
    acceptsReceipt: true,
    producesReceipt: true,
  },
  'fault_report|确认故障': {
    module: 'fault_report',
    action: '确认故障',
    kind: 'fault_confirm',
    targetModule: 'repair_order',
    allowedOrigins: ['fault_report', 'check_result'],
    acceptsReceipt: true,
    producesReceipt: false,
  },
}

export function normalizeAction(action: string): string {
  const text = (action || '').trim()
  return ACTION_ALIASES[text] ?? text
}

export function actionSource(module: string, action: string): ActionSource | undefined {
  return ACTION_SOURCES[`${module}|${normalizeAction(action)}`]
}

export function actionKind(module: string, action: string): ActionKind {
  return actionSource(module, action)?.kind ?? 'generic'
}

export function isReceiptAction(module: string, action: string): boolean {
  const source = actionSource(module, action)
  return Boolean(source && (source.producesReceipt || source.acceptsReceipt))
}

/** 回执在工作台上用什么措辞展示，保证两个工作台看到同一套处理结果。 */
export function receiptStatusLabel(receipt: ActionReceipt | null | undefined): string {
  if (!receipt) return ''
  const outcome = receipt.outcome || receipt.withdraw_outcome
  if (receipt.kind === 'review_withdraw') {
    if (outcome === 'dispatch_retained') return '撤回未生效，维修处理保留'
    if (outcome === 'withdrawn_before_write') return '撤回先生效，未写草稿'
    if (outcome === 'withdrawn') return '已撤回，班组可重检'
    if (outcome === 'review_failed') return '审核写入失败，无可撤回草稿'
  }
  switch (receipt.status) {
    case 'pending': return '待写入'
    case 'committed': return receipt.confirmable ? '草稿已写入，可确认' : '审核已办理'
    case 'dispatched': return '已确认，维修单已派出'
    case 'withdrawn': return '已撤回'
    case 'failed': return '写入失败，无可确认草稿'
    default: return receipt.status
  }
}
