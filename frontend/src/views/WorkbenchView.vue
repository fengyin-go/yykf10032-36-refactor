<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload()">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <!-- 跨工作台动作回执：切页后按回执继续办理待处理动作 -->
    <section v-if="receiptActions.length || activeReceipt" class="receipt-panel" data-testid="receipt-panel">
      <header class="receipt-head">
        <strong>动作回执</strong>
        <span class="receipt-hint">{{ receiptHint }}</span>
      </header>
      <ul class="receipt-list">
        <li v-for="item in receiptActions" :key="`${item.action}-${item.receipt?.ref ?? 'none'}`" class="receipt-item">
          <span class="receipt-action">{{ item.action }}</span>
          <span class="receipt-status" :data-receipt-status="item.receipt?.status ?? 'none'">
            {{ item.receipt ? receiptStatusLabel(item.receipt) : item.hint }}
          </span>
          <button
            class="link"
            type="button"
            :data-testid="`receipt-${item.action}`"
            @click="openReceiptPanel(item)"
          >
            {{ item.receipt ? `接续回执 ${item.receipt.ref}` : '查找回执' }}
          </button>
        </li>
      </ul>

      <div v-if="activeReceipt" class="receipt-detail" data-testid="receipt-detail">
        <dl>
          <div><dt>回执编号</dt><dd data-testid="receipt-ref">{{ activeReceipt.ref }}</dd></div>
          <div><dt>来源工作台</dt><dd>{{ activeReceipt.origin }}</dd></div>
          <div><dt>处理状态</dt><dd data-testid="receipt-state">{{ receiptStatusLabel(activeReceipt) }}</dd></div>
          <div><dt>故障草稿</dt><dd>{{ activeReceipt.fault_entry_id ?? '—' }}</dd></div>
          <div v-if="activeReceipt.repair_entry_id"><dt>维修单</dt><dd data-testid="receipt-repair">{{ activeReceipt.repair_entry_id }}</dd></div>
          <div v-if="activeReceipt.retained_repair_entry_id">
            <dt>保留的维修处理</dt><dd data-testid="receipt-retained">{{ activeReceipt.retained_repair_entry_id }}</dd>
          </div>
        </dl>
        <p class="receipt-message">{{ activeReceipt.message }}</p>
        <div class="page-actions">
          <button
            v-if="canConfirmFromReceipt"
            class="btn primary"
            type="button"
            data-testid="receipt-confirm"
            @click="confirmFromReceipt"
          >
            确认故障草稿
          </button>
          <button
            v-if="canWithdrawFromReceipt"
            class="btn"
            type="button"
            data-testid="receipt-withdraw"
            @click="withdrawFromReceipt"
          >
            撤回原审核
          </button>
          <button class="btn ghost" type="button" data-testid="receipt-close" @click="activeReceipt = null">
            关闭回执
          </button>
        </div>
      </div>
    </section>

    <table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
            <button
              v-for="action in rowActions(row)"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" required />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <!-- 跨模块数据流联动展示 -->
    <details v-if="dataFlows.length" class="data-flow-panel">
      <summary>
        跨模块数据流联动
        <span class="flow-badge">{{ dataFlows.length }}条</span>
      </summary>
      <ul class="flow-list">
        <li v-for="flow in dataFlows" :key="flow.key" class="flow-item">
          <span class="flow-direction">
            {{ flow.sourceLabel }} &#10132; {{ flow.targetLabel }}
          </span>
          <span class="flow-desc">{{ flow.desc }}</span>
        </li>
      </ul>
    </details>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'

import {
  createEntry,
  downloadEntries,
  fetchReceipt,
  fetchReceipts,
  listEntries,
  moduleMeta,
  openReceipt,
  runAction as applyAction,
} from '@/api/backend-service'
import {
  actionSource,
  isReceiptAction,
  receiptStatusLabel,
} from '@/data/action-source'
import {
  forgetPendingAction,
  newClientActionId,
  pendingActions,
  rememberPendingAction,
  resolvePendingAction,
} from '@/data/action-store'
import { MODULES } from '@/data/modules'
import type { ActionReceipt, EntryRow } from '@/data/types'

// 跨模块数据流定义
const DATA_FLOW_DEFS: Record<string, { key: string, name: string, desc: string, source: string, target: string }> = {
  'check_result_to_fault_report': { key: 'check_result_to_fault_report', name: '巡检记录→故障上报', desc: '审核通过且异常时自动创建故障上报草稿', source: 'check_result', target: 'fault_report' },
  'fault_to_repair_order': { key: 'fault_to_repair_order', name: '故障上报→维修派单', desc: '确认故障后自动生成维修派单草稿', source: 'fault_report', target: 'repair_order' },
  'repair_to_spare_part': { key: 'repair_to_spare_part', name: '维修派单→配件管理', desc: '完工时自动扣减配件数量', source: 'repair_order', target: 'spare_part' },
  'meter_to_energy_alarm': { key: 'meter_to_energy_alarm', name: '仪表抄录→能耗分析', desc: '异常标记自动联动能耗分析报警', source: 'meter_reading', target: 'energy_usage' },
  'safety_to_maintain_task': { key: 'safety_to_maintain_task', name: '安全检查→保养记录', desc: '隐患确认后自动创建整修保养任务', source: 'safety_check', target: 'maintain_record' },
  'calibration_to_maintain_status': { key: 'calibration_to_maintain_status', name: '设备校准→保养记录', desc: '校准过期时自动更新保养状态', source: 'calibration', target: 'maintain_record' },
  'check_result_to_patrol_task': { key: 'check_result_to_patrol_task', name: '巡检记录→巡检任务', desc: '审核通过后更新关联任务为已完成', source: 'check_result', target: 'patrol_task' },
  'repair_to_fault_fixed': { key: 'repair_to_fault_fixed', name: '维修派单→故障上报', desc: '完工后标记关联故障为已修复', source: 'repair_order', target: 'fault_report' },
}

const MODULE_NAME_MAP: Record<string, string> = Object.fromEntries(
  MODULES.map((m) => [m.key, m.name])
)

const props = defineProps<{ moduleKey: string }>()
// 模块元数据随路由切换重新计算：整套工作台共享同一个组件实例。
const meta = computed(() => moduleMeta(props.moduleKey))
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const filters = ref<Record<string, string>>({})
// 切页时递增：晚到的列表响应只有仍属于当前工作台且仍是最近一次请求才写入。
let workbenchToken = 0
const filterFields = computed(() => meta.value.fields.slice(0, 3))
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})

const receiptList = ref<ActionReceipt[]>([])
const activeReceipt = ref<ActionReceipt | null>(null)
function localPendingFor(moduleKey: string) {
  if (moduleKey === 'fault_report') {
    // 故障上报同时要看住刚发出的巡检审核：审核还没回执时也能切页接续。
    return [...pendingActions('check_result'), ...pendingActions('fault_report')]
  }
  return pendingActions(moduleKey)
}

const pendingLocal = ref(localPendingFor(props.moduleKey))

const stats = computed(() => {
  const statuses = meta.value.statuses
  return [
    { label: meta.value.metrics[0], value: total.value },
    {
      label: meta.value.metrics[1],
      value: rows.value.filter((row) => row.status === statuses[1]).length,
    },
    {
      label: meta.value.metrics[2],
      value: rows.value.filter((row) => row.status === statuses[statuses.length - 1]).length,
    },
  ]
})
const statusSummary = computed(() =>
  meta.value.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)
const dataFlows = computed(() =>
  Object.values(DATA_FLOW_DEFS)
    .filter((f) => f.source === meta.value.key || f.target === meta.value.key)
    .map((f) => ({
      ...f,
      sourceLabel: MODULE_NAME_MAP[f.source] || f.source,
      targetLabel: MODULE_NAME_MAP[f.target] || f.target,
    })),
)

// 这份工作台上真正有待处理含义的回执：动作归属由共享的来源判断决定。
// 故障上报接的是巡检审核写下的回执，巡检记录接的是本模块审核/撤回回执；
// 已经派单或撤回、结论已定的回执只留在明细里，不再占用待处理列表。
function visibleReceipts(): ActionReceipt[] {
  const moduleKey = meta.value.key
  const sorted = [...receiptList.value].sort((a, b) =>
    String(a.created_at).localeCompare(String(b.created_at)))
  if (moduleKey === 'fault_report') {
    return sorted.filter((item) => item.kind === 'review')
  }
  if (moduleKey === 'check_result') {
    // 撤回回执也要留着：切回来源工作台靠它核对原审核的最终处理结果。
    return sorted.filter((item) => item.kind === 'review' || item.kind === 'review_withdraw')
  }
  return []
}

const receiptActions = computed(() => {
  const items = visibleReceipts()
  const list: { action: string, receipt: ActionReceipt | null, hint: string }[] =
    items.slice(-5).reverse().map((receipt) => ({
      action: receipt.kind === 'review_withdraw' ? '撤回审核' : receipt.action,
      receipt,
      hint: receiptStatusLabel(receipt),
    }))
  // 还没拿到任何回执，但本机记得发出过审核请求：留一个“查找回执”入口。
  if (!list.length) {
    for (const local of pendingLocal.value) {
      const source = actionSource(local.module, local.action)
      if (source?.producesReceipt) {
        list.push({
          action: local.action,
          receipt: null,
          hint: `已发出 ${local.clientActionId.slice(0, 18)}…，点此按回执找回`,
        })
      }
    }
  }
  return list
})

const receiptHint = computed(() => {
  if (meta.value.key === 'fault_report') return '巡检审核写入的故障草稿可在这里接续确认或撤回'
  if (meta.value.key === 'check_result') return '审核响应迟到时可从这里找回原审核回执'
  return ''
})

const canConfirmFromReceipt = computed(() => {
  const receipt = activeReceipt.value
  if (!receipt) return false
  return meta.value.key === 'fault_report'
    && receipt.kind === 'review'
    && receipt.status === 'committed'
    && Boolean(receipt.confirmable)
    && Boolean(receipt.fault_entry_id)
})

const canWithdrawFromReceipt = computed(() => {
  const receipt = activeReceipt.value
  if (!receipt) return false
  return receipt.kind === 'review'
    && ['pending', 'committed', 'dispatched'].includes(receipt.status)
    && Boolean(receipt.withdrawable || receipt.status === 'pending' || receipt.status === 'dispatched')
})

function rowActions(row: EntryRow): string[] {
  const actions = meta.value.actions
  // 已撤回的故障草稿不再给出确认入口；其余行保持原有动作集合。
  if (meta.value.key === 'fault_report' && (row.withdrawn || row.status === '已撤回')) {
    return actions.filter((action) => action !== '确认故障')
  }
  return actions
}

function resetFilters() {
  filters.value = {}
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.value.key, filters.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.value.fields.map((field) => [field, '']))
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await createEntry(meta.value.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

// 行内动作只带“属于这一行”的回执，避免把别的草稿回执套到当前行上。
function receiptForRow(action: string, row: EntryRow): string | undefined {
  const receipt = activeReceipt.value
  if (!receipt) return undefined
  if (action === '确认故障') {
    return receipt.kind === 'review' && receipt.fault_entry_id === Number(row.id)
      ? receipt.ref
      : undefined
  }
  if (action === '撤回审核') {
    if (receipt.kind === 'review' && receipt.source_entry_id === Number(row.id)) return receipt.ref
    if (receipt.kind === 'review_withdraw' && receipt.source_entry_id === Number(row.id)) {
      return receipt.linked_review_ref ?? undefined
    }
    return undefined
  }
  return undefined
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  const moduleKey = meta.value.key
  const needsReceipt = isReceiptAction(moduleKey, action)
  const clientActionId = needsReceipt ? newClientActionId(moduleKey, action) : undefined
  if (clientActionId) {
    rememberPendingAction({ module: moduleKey, action, clientActionId, entryId: Number(row.id) })
  }
  try {
    const result = await applyAction(moduleKey, Number(row.id), action, {
      origin: moduleKey,
      clientActionId,
      receipt: receiptForRow(action, row),
    })
    if (!result.ok) {
      // 撤回被已派单的结果挡住时，仍把最终回执展示出来供核对。
      if (result.receipt?.ref && moduleKey === meta.value.key) {
        activeReceipt.value = result.receipt
        await loadReceipts(moduleKey)
      }
      throw new Error(result.message)
    }
    // 迟到响应：已经切到别的工作台时，不把来源模块的列表刷进来；
    // 只收拢回执，并让当前工作台按自己的数据刷新一次。
    if (moduleKey !== meta.value.key) {
      if (clientActionId) resolvePendingAction(clientActionId, result.receipt?.ref)
      if (result.receipt?.ref) {
        await loadReceipts(meta.value.key, meta.value.key === 'fault_report')
        await reload()
      }
      return
    }
    if (result.receipt?.ref) {
      activeReceipt.value = result.receipt
      if (clientActionId) resolvePendingAction(clientActionId, result.receipt.ref)
    }
    await reload(moduleKey)
    await loadReceipts(moduleKey)
    if (activeReceipt.value?.ref) {
      const latest = await fetchReceipt(activeReceipt.value.ref)
      if (latest && moduleKey === meta.value.key) activeReceipt.value = latest
    }
  } catch (error) {
    if (moduleKey === meta.value.key) {
      errorMessage.value = error instanceof Error ? error.message : '操作失败'
    }
  } finally {
    if (clientActionId) forgetPendingAction(clientActionId)
  }
}

async function openReceiptPanel(item: { action: string, receipt: ActionReceipt | null }) {
  errorMessage.value = ''
  try {
    if (item.receipt?.ref) {
      const latest = await fetchReceipt(item.receipt.ref)
      activeReceipt.value = latest ?? item.receipt
    } else {
      const local = pendingLocal.value.find((entry) => entry.action === item.action)
      if (!local) throw new Error('本机没有记下这次动作，请先在来源工作台发起')
      const opened = await openReceipt({
        module: local.module,
        action: local.action,
        origin: local.module,
        sourceEntryId: local.entryId,
        clientActionId: local.clientActionId,
      })
      if (!opened.ok) throw new Error(opened.message)
      activeReceipt.value = opened.receipt ?? null
      if (opened.receipt?.ref) resolvePendingAction(local.clientActionId, opened.receipt.ref)
    }
    await loadReceipts()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '回执读取失败'
  }
}

async function confirmFromReceipt() {
  const receipt = activeReceipt.value
  if (!receipt?.fault_entry_id) return
  errorMessage.value = ''
  const clientActionId = newClientActionId('fault_report', '确认故障')
  rememberPendingAction({
    module: 'fault_report',
    action: '确认故障',
    clientActionId,
    entryId: receipt.fault_entry_id,
  })
  try {
    const result = await applyAction('fault_report', receipt.fault_entry_id, '确认故障', {
      origin: 'fault_report',
      receipt: receipt.ref,
      clientActionId,
    })
    if (!result.ok) {
      if (result.receipt) activeReceipt.value = result.receipt
      throw new Error(result.message)
    }
    if (result.receipt) activeReceipt.value = result.receipt
    resolvePendingAction(clientActionId, result.receipt?.ref ?? receipt.ref)
    await reload()
    await loadReceipts()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '确认失败'
  } finally {
    forgetPendingAction(clientActionId)
  }
}

async function withdrawFromReceipt() {
  const receipt = activeReceipt.value
  if (!receipt) return
  errorMessage.value = ''
  const clientActionId = newClientActionId('check_result', '撤回审核')
  try {
    // 撤回落在原审核记录上，并带上审核回执，服务端按回执裁决先后。
    const result = await applyAction('check_result', Number(receipt.source_entry_id ?? 0), '撤回审核', {
      origin: meta.value.key,
      receipt: receipt.ref,
      clientActionId,
    })
    if (!result.ok) {
      // 撤回先生效/已派单时把撤回回执留在面板上，切回来源工作台按它对账。
      if (result.receipt) activeReceipt.value = result.receipt
      throw new Error(result.message)
    }
    if (result.receipt) activeReceipt.value = result.receipt
    await reload()
    await loadReceipts()
    if (meta.value.key === 'fault_report') {
      // 撤回改的是巡检审核侧的数据，故障上报只补充回执，不换成审核列表。
      await loadReceipts('check_result', true)
    }
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '撤回失败'
  }
}

async function loadReceipts(moduleKey = meta.value.key, merge = false) {
  try {
    const payload = await fetchReceipts(moduleKey)
    if (merge) {
      // 故障上报同时收拢巡检审核回执：按 ref 去重合并。
      if (meta.value.key !== 'fault_report') return
      const seen = new Set(receiptList.value.map((item) => item.ref))
      receiptList.value = [...receiptList.value, ...payload.filter((item) => !seen.has(item.ref))]
      return
    }
    // 切页后的迟到响应不能覆盖当前工作台的回执列表。
    if (moduleKey !== meta.value.key) return
    receiptList.value = payload
  } catch {
    if (moduleKey === meta.value.key && !merge) receiptList.value = []
  }
}

async function reload(moduleKey = meta.value.key) {
  const token = workbenchToken
  try {
    const payload = await listEntries(moduleKey, filters.value)
    // 原巡检请求超时/迟到时，审核结果不能刷新进故障上报的列表。
    if (moduleKey !== meta.value.key || token !== workbenchToken) return
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    if (moduleKey !== meta.value.key || token !== workbenchToken) return
    errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

async function refreshWorkbench() {
  // 切页/重新进入都先清掉上个模块的列表，避免把旧结果刷进新工作台。
  workbenchToken += 1
  const moduleKey = meta.value.key
  rows.value = []
  total.value = 0
  activeReceipt.value = null
  errorMessage.value = ''
  pendingLocal.value = localPendingFor(moduleKey)
  await Promise.all([reload(moduleKey), loadReceipts(moduleKey)])
  if (moduleKey === 'fault_report') await loadReceipts('check_result', true)
}

watch(
  () => props.moduleKey,
  () => {
    // 换了业务模块，上一页的筛选条件不再适用，清掉后再刷新。
    filters.value = {}
    showCreate.value = false
    void refreshWorkbench()
  },
)

onMounted(refreshWorkbench)

// 页面重新可见时收拢一次：迟到响应不会把审核结果刷进刚切到的工作台。
function handleVisibility() {
  if (document.visibilityState === 'visible') {
    void refreshWorkbench()
  }
}
onMounted(() => document.addEventListener('visibilitychange', handleVisibility))
onBeforeUnmount(() => document.removeEventListener('visibilitychange', handleVisibility))
</script>
