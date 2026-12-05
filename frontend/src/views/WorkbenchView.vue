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

    <!-- 修复方案的版本与修订接班单：已开工后的变更也留给下一位修复师。 -->
    <section v-if="meta.key === 'restore_plan'" class="handover-panel" data-testid="plan-handover">
      <div class="handover-head">
        <h3>版本与修订接班单</h3>
        <div class="page-actions">
          <label class="handover-picker">
            方案
            <select v-model.number="selectedPlanId" data-testid="handover-plan-select" @change="onPlanChange">
              <option v-for="row in planOptions" :key="row.id" :value="Number(row.id)">
                {{ row['关联藏品'] }} · 第{{ row['版本'] ?? 1 }}版{{ row['当前版本'] ? '（当前）' : '' }}
              </option>
            </select>
          </label>
          <button class="btn" type="button" data-testid="open-revision" :disabled="!selectedPlanId" @click="openRevision">
            发布修订
          </button>
        </div>
      </div>
      <div v-if="handoverState === 'loading'" role="status">正在读取接班单…</div>
      <div v-else-if="handoverState === 'error'" role="alert" class="error-text">{{ errorMessage }}</div>
      <template v-else-if="handover">
        <div class="handover-summary">
          <span class="tag">当前第 {{ handover.plan.版本 }} 版</span>
          <span class="tag muted-tag">修订自 {{ handover.plan.修订自 ?? '—' }}</span>
          <span class="muted">{{ handover.plan.修订说明 }}</span>
        </div>
        <div class="handover-grid">
          <div>
            <h4>新版待办</h4>
            <div v-if="handover.待办.length === 0" class="muted">本版工序已全部完成</div>
            <div v-for="item in handover.待办" :key="`${item.版本}-${item.序号}`" class="handover-step" :data-testid="`todo-${item.序号}`">
              <span class="step-index">{{ item.序号 }}</span>
              <div>
                <strong>{{ item.工序 }}</strong>
                <small class="muted"> 第{{ item.版本 }}版 · {{ item.状态 }}</small>
                <p v-if="item.阻塞工序.length" class="step-blocked">
                  未满条件，等待第 {{ item.阻塞工序.join('、') }} 道
                </p>
              </div>
            </div>
          </div>
          <div>
            <h4>历史实施证据</h4>
            <div v-if="handover.历史实施证据.length === 0" class="muted">暂无跨版本实施证据</div>
            <div v-for="item in handover.历史实施证据" :key="String(item.id)" class="handover-step" :data-testid="`history-${item.id}`">
              <span class="step-index">V{{ item.版本 }}</span>
              <div>
                <strong>{{ item.工序 }}</strong>
                <small class="muted"> {{ item.回执状态 }} · {{ item.操作人 }}</small>
                <p class="step-blocked">{{ item.实际完成工序 }}</p>
                <small class="muted">{{ item.回执编号 }}</small>
              </div>
            </div>
          </div>
        </div>
        <div v-if="handover.显微检查" class="micro-card" data-testid="micro-check">
          <strong>显微检查</strong>
          <span>第{{ handover.显微检查.版本 }}版 · {{ handover.显微检查.状态 }}</span>
          <span :class="handover.显微检查.需要领取 ? 'text-warning' : 'text-success'">
            {{ handover.显微检查.已完成 ? '已完成' : handover.显微检查.需要领取 ? '还需要领取' : '已领取' }}
          </span>
          <span v-if="handover.显微检查.当前可领取" class="tag">当前可领取</span>
        </div>
      </template>
    </section>

    <!-- 修复实施的修订接班单：按版本领取后续工序，并提交完成回执。 -->
    <section v-if="meta.key === 'restore_process'" class="handover-panel" data-testid="process-handover">
      <div class="handover-head">
        <h3>按修订接班单领取工序</h3>
        <div class="page-actions">
          <label class="handover-picker">
            藏品
            <input v-model="claimArtifact" data-testid="claim-artifact" placeholder="如 青花瓷瓶" />
          </label>
          <button class="btn" type="button" data-testid="load-claim-list" @click="loadProcessHandover">
            读取接班单
          </button>
          <button
            class="btn primary"
            type="button"
            data-testid="claim-next"
            :disabled="!handover?.下一道待领工序"
            @click="claimNext"
          >
            领取下一道工序
          </button>
          <button class="btn" type="button" data-testid="open-receipt" @click="openReceipt">
            提交完成回执
          </button>
        </div>
      </div>
      <div v-if="handoverState === 'loading'" role="status">正在读取接班单…</div>
      <div v-else-if="handoverState === 'error'" role="alert" class="error-text">{{ errorMessage }}</div>
      <template v-else-if="handover">
        <div class="handover-summary">
          <span class="tag">当前第 {{ handover.plan.版本 }} 版</span>
          <span class="muted">下一道：{{ handover.下一道待领工序?.工序 ?? '暂无（待条件满足）' }}</span>
        </div>
        <div class="handover-grid">
          <div>
            <h4>新版待办</h4>
            <div v-if="handover.待办.length === 0" class="muted">本版工序已全部完成</div>
            <div v-for="item in handover.待办" :key="`${item.版本}-${item.序号}`" class="handover-step">
              <span class="step-index">{{ item.序号 }}</span>
              <div>
                <strong>{{ item.工序 }}</strong>
                <small class="muted"> 第{{ item.版本 }}版 · {{ item.状态 }}</small>
                <p v-if="item.阻塞工序.length" class="step-blocked">
                  未满条件，等待第 {{ item.阻塞工序.join('、') }} 道
                </p>
              </div>
            </div>
          </div>
          <div>
            <h4>历史实施证据（跨修订）</h4>
            <div v-if="handover.历史实施证据.length === 0" class="muted">暂无跨版本实施证据</div>
            <div v-for="item in handover.历史实施证据" :key="String(item.id)" class="handover-step">
              <span class="step-index">V{{ item.版本 }}</span>
              <div>
                <strong>{{ item.工序 }}</strong>
                <small class="muted"> {{ item.回执状态 }}</small>
                <p class="step-blocked">{{ item.实际完成工序 }}</p>
              </div>
            </div>
          </div>
        </div>
        <div v-if="handover.显微检查" class="micro-card" data-testid="micro-check">
          <strong>显微检查</strong>
          <span>第{{ handover.显微检查.版本 }}版 · {{ handover.显微检查.状态 }}</span>
          <span :class="handover.显微检查.需要领取 ? 'text-warning' : 'text-success'">
            {{ handover.显微检查.已完成 ? '已完成' : handover.显微检查.需要领取 ? '还需要领取' : '已领取' }}
          </span>
        </div>
      </template>
    </section>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <div class="table-scroll"><table class="data-table">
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
              v-for="action in meta.actions"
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
    </table></div>

    <!-- 登记弹窗 -->
    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" :required="meta.fields.slice(0, 3).includes(field)" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <!-- 发布修订弹窗：取消补色/新增工序留给下一位修复师。 -->
    <div v-if="showRevision" class="modal-backdrop" data-testid="revision-modal">
      <form class="modal" @submit.prevent="submitRevision">
        <h3>发布方案修订</h3>
        <p class="muted">旧版保留，已完成工序按原工艺、原材料和经办回执承接；新版未满条件的新工序留在待办。</p>
        <label class="create-field">
          <span>修订说明</span>
          <input v-model="revisionForm.reason" data-testid="revision-reason" required placeholder="如 取消表面补色，增加显微检查" />
        </label>
        <label class="create-field">
          <span>取消工序（每行一个，可留空）</span>
          <textarea v-model="revisionForm.cancel" data-testid="revision-cancel" rows="2" placeholder="表面补色"></textarea>
        </label>
        <label class="create-field">
          <span>新增工序名称</span>
          <input v-model="revisionForm.addName" data-testid="revision-add-name" placeholder="显微检查" />
        </label>
        <label class="create-field">
          <span>新增工序工艺</span>
          <input v-model="revisionForm.addProcess" data-testid="revision-add-process" placeholder="显微检查" />
        </label>
        <label class="create-field">
          <span>新增工序材料</span>
          <input v-model="revisionForm.addMaterial" data-testid="revision-add-material" placeholder="体视显微镜" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showRevision = false">取消</button>
          <button class="btn primary" data-testid="submit-revision" type="submit" :disabled="submitting">
            {{ submitting ? '发布中…' : '确认发布' }}
          </button>
        </div>
      </form>
    </div>

    <!-- 完成回执弹窗：标明回执实际完成的方案版本。 -->
    <div v-if="showReceipt" class="modal-backdrop" data-testid="receipt-modal">
      <form class="modal" @submit.prevent="submitReceiptForm">
        <h3>提交完成回执</h3>
        <p class="muted">回执按提交时的方案版本落账；同一回执重投只承认一次。</p>
        <label class="create-field">
          <span>回执编号</span>
          <input v-model="receiptForm.receipt_no" data-testid="receipt-no" required placeholder="RCPT-青花瓷瓶-V1-S2" />
        </label>
        <label class="create-field">
          <span>方案版本</span>
          <input v-model.number="receiptForm.version" data-testid="receipt-version" type="number" min="1" />
        </label>
        <label class="create-field">
          <span>工序序号</span>
          <input v-model.number="receiptForm.step_no" data-testid="receipt-step-no" type="number" min="1" />
        </label>
        <label class="create-field">
          <span>工序名称</span>
          <input v-model="receiptForm.step" data-testid="receipt-step" placeholder="环氧树脂灌注" />
        </label>
        <label class="create-field">
          <span>经办人</span>
          <input v-model="receiptForm.operator" data-testid="receipt-operator" placeholder="徐志强" />
        </label>
        <label class="create-field">
          <span>使用材料</span>
          <input v-model="receiptForm.materials" data-testid="receipt-materials" placeholder="Hxtal NYL-1环氧树脂" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showReceipt = false">取消</button>
          <button class="btn primary" data-testid="submit-receipt" type="submit" :disabled="submitting">
            {{ submitting ? '提交中…' : '确认回执' }}
          </button>
        </div>
      </form>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  claimStep,
  createEntry,
  downloadEntries,
  listEntries,
  loadHandover,
  moduleMeta,
  publishRevision,
  runAction as applyAction,
  submitReceipt,
} from '@/api/backend-service'
import type { EntryRow, Handover } from '@/data/types'

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})

// ── 修订接班单、领取与回执 ───────────────────────────────────────
const handover = ref<Handover | null>(null)
const handoverState = ref<'idle' | 'loading' | 'ready' | 'error'>('idle')
const selectedPlanId = ref(0)
const claimArtifact = ref('')
const showRevision = ref(false)
const showReceipt = ref(false)
const submitting = ref(false)
const revisionForm = ref({ reason: '', cancel: '', addName: '', addProcess: '', addMaterial: '' })
const receiptForm = ref({
  receipt_no: '', version: 1, step_no: 1, step: '', operator: '', materials: '',
})

const planOptions = computed(() =>
  meta.key === 'restore_plan' ? rows.value.filter((row) => row['关联藏品']) : [],
)

async function refreshPlanHandover() {
  if (meta.key !== 'restore_plan') return
  const row = planOptions.value.find((item) => Number(item.id) === selectedPlanId.value)
  if (!row) return
  handoverState.value = 'loading'
  errorMessage.value = ''
  try {
    // 指定方案时展示该版本自己的接班单；修复实施页会跟进最新版。
    handover.value = await loadHandover(
      String(row['关联藏品'] ?? ''),
      Number(row.id),
    )
    handoverState.value = 'ready'
  } catch (error) {
    handoverState.value = 'error'
    errorMessage.value = error instanceof Error ? error.message : '接班单读取失败'
  }
}

async function onPlanChange() {
  await refreshPlanHandover()
}

async function loadProcessHandover() {
  if (!claimArtifact.value.trim()) {
    errorMessage.value = '请先填写藏品名称'
    return
  }
  handoverState.value = 'loading'
  errorMessage.value = ''
  try {
    handover.value = await loadHandover(claimArtifact.value.trim())
    handoverState.value = 'ready'
  } catch (error) {
    handoverState.value = 'error'
    errorMessage.value = error instanceof Error ? error.message : '接班单读取失败'
  }
}

async function claimNext() {
  submitting.value = true
  errorMessage.value = ''
  try {
    const result = await claimStep({ artifact: claimArtifact.value.trim() })
    if (!result.ok) throw new Error(result.message)
    await loadProcessHandover()
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '领取工序失败'
  } finally {
    submitting.value = false
  }
}

function openRevision() {
  revisionForm.value = { reason: '', cancel: '', addName: '', addProcess: '', addMaterial: '' }
  errorMessage.value = ''
  showRevision.value = true
}

async function submitRevision() {
  submitting.value = true
  errorMessage.value = ''
  try {
    const addSteps = revisionForm.value.addName.trim()
      ? [{
          工序: revisionForm.value.addName.trim(),
          工艺: revisionForm.value.addProcess.trim(),
          材料: revisionForm.value.addMaterial.trim(),
        }]
      : []
    const cancelSteps = revisionForm.value.cancel
      .split(/[\n,，]+/)
      .map((item) => item.trim())
      .filter(Boolean)
    const result = await publishRevision(selectedPlanId.value, {
      reason: revisionForm.value.reason,
      cancel_steps: cancelSteps,
      add_steps: addSteps,
    })
    if (!result.ok) throw new Error(result.message)
    showRevision.value = false
    await reload()
    await refreshPlanHandover()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '发布修订失败'
  } finally {
    submitting.value = false
  }
}

function openReceipt() {
  receiptForm.value = {
    receipt_no: '', version: handover.value?.plan.版本 ?? 1, step_no: 1,
    step: '', operator: '', materials: '',
  }
  errorMessage.value = ''
  showReceipt.value = true
}

async function submitReceiptForm() {
  submitting.value = true
  errorMessage.value = ''
  try {
    const result = await submitReceipt({
      receipt_no: receiptForm.value.receipt_no,
      artifact: claimArtifact.value.trim() || handover.value?.artifact || undefined,
      version: receiptForm.value.version,
      step_no: receiptForm.value.step_no,
      step: receiptForm.value.step,
      operator: receiptForm.value.operator,
      materials: receiptForm.value.materials,
    })
    if (!result.ok) throw new Error(result.message)
    showReceipt.value = false
    await loadProcessHandover()
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '提交回执失败'
  } finally {
    submitting.value = false
  }
}

const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
  {
    label: meta.metrics[2],
    value: rows.value.filter((row) => row.status === (meta.statuses.includes('已确认') ? '已确认' : meta.statuses[meta.statuses.length - 1])).length,
  },
])
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

function resetFilters() {
  filters.value = {}
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, filters.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  try {
    const result = await applyAction(meta.key, Number(row.id), action)
    if (!result.ok) throw new Error(result.message)
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

let requestNumber = 0
async function reload() {
  const current = ++requestNumber
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    if (current !== requestNumber) return
    rows.value = payload.items
    total.value = payload.total
    if (meta.key === 'restore_plan') {
      if (!planOptions.value.some((row) => Number(row.id) === selectedPlanId.value)) {
        selectedPlanId.value = Number(planOptions.value[0]?.id ?? 0)
      }
      await refreshPlanHandover()
    }
  } catch (error) {
    if (current === requestNumber) errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(reload)
</script>

<style scoped>
.handover-panel {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 14px 16px;
  margin-bottom: 16px;
}
.handover-head { display: flex; justify-content: space-between; align-items: center; gap: 12px; }
.handover-head h3 { margin: 0; font-size: 15px; }
.handover-picker { display: flex; flex-direction: column; font-size: 12px; color: var(--muted); gap: 2px; }
.handover-picker select, .handover-picker input { padding: 5px 8px; border: 1px solid var(--border); border-radius: 6px; }
.handover-summary { display: flex; align-items: center; gap: 8px; margin: 10px 0; font-size: 13px; }
.handover-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
.handover-grid h4 { margin: 0 0 6px; font-size: 13px; color: var(--muted); }
.handover-step {
  display: flex; gap: 8px; padding: 6px 0; border-bottom: 1px solid #f0f2f5; font-size: 13px;
}
.step-index {
  flex: 0 0 auto; min-width: 28px; height: 22px; line-height: 22px; text-align: center;
  border-radius: 11px; background: #eef3ef; font-size: 11px; color: #34584b;
}
.step-blocked { margin: 2px 0 0; font-size: 12px; color: #b45309; }
.micro-card {
  display: flex; align-items: center; gap: 10px; margin-top: 12px; padding: 8px 12px;
  background: #f7faf6; border: 1px dashed var(--border); border-radius: 8px; font-size: 13px;
}
.tag { font-size: 11px; padding: 2px 8px; border-radius: 10px; background: #dbeafe; color: #1d4ed8; }
.muted-tag { background: #f0f2f5; color: #64748b; }
.text-warning { color: #b45309; }
.text-success { color: #15803d; }
</style>
