/** 客户端动作编号：发请求前生成，响应超时/迟到后还能找回同一份回执。 */
let counter = 0

export function newClientActionId(module: string, action: string): string {
  counter += 1
  const random = Math.random().toString(36).slice(2, 8)
  return `${module}-${action}-${Date.now().toString(36)}-${counter}-${random}`
}

const STORAGE_KEY = 'workbench:client-actions'

type StoredAction = {
  module: string
  action: string
  clientActionId: string
  entryId?: number
  receiptRef?: string
  createdAt: number
}


function readAll(): Record<string, StoredAction> {
  try {
    const raw = sessionStorage.getItem(STORAGE_KEY)
    return raw ? (JSON.parse(raw) as Record<string, StoredAction>) : {}
  } catch {
    return {}
  }
}

function writeAll(items: Record<string, StoredAction>) {
  try {
    sessionStorage.setItem(STORAGE_KEY, JSON.stringify(items))
  } catch {
    // 浏览器禁用存储时退化为内存记忆，不影响当前页面。
  }
}

/** 只记住“还没拿到回执”的动作，切页后用它去后端查回执或补办理。 */
export function rememberPendingAction(item: Omit<StoredAction, 'createdAt'>) {
  const all = readAll()
  all[item.clientActionId] = { ...item, createdAt: Date.now() }
  writeAll(all)
}

export function resolvePendingAction(clientActionId: string, receiptRef?: string) {
  const all = readAll()
  if (receiptRef) {
    all[clientActionId] = { ...all[clientActionId], receiptRef }
    writeAll(all)
  }
  return all[clientActionId]
}

export function forgetPendingAction(clientActionId: string) {
  const all = readAll()
  delete all[clientActionId]
  writeAll(all)
}

export function pendingActions(module: string): StoredAction[] {
  return Object.values(readAll()).filter((item) => item.module === module)
}
