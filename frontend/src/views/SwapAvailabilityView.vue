<template>
  <section class="page">
    <header class="page-head">
      <div>
        <h2>可换入展位</h2>
        <p class="page-desc">
          场馆规划只给总余量；这里按签字齐全的当次生效测绘扣除既有展位占用，发放换位预留。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn" data-testid="refresh-swap" type="button" @click="refresh">刷新</button>
      </div>
    </header>

    <p v-if="errorMessage" class="error-text">{{ errorMessage }}</p>
    <p v-if="noticeMessage" class="notice-text">{{ noticeMessage }}</p>

    <!-- 容量口径 -->
    <section class="board-card">
      <h4>换入余量口径</h4>
      <div v-if="capacities.length" class="capacity-grid">
        <article
          v-for="item in capacities"
          :key="`${item.场馆名称}-${item.展期}`"
          class="capacity-item"
          :class="item.available_for_swap !== null && item.available_for_swap > 0 ? 'capacity-ok' : 'capacity-warn'"
        >
          <div class="capacity-head">
            <strong>{{ item.场馆名称 }}</strong>
            <span class="badge">{{ item.展期 }}</span>
          </div>
          <dl class="capacity-stats">
            <div>
              <dt>生效测绘</dt>
              <dd>
                <template v-if="item.effective_survey">
                  {{ item.effective_survey.测绘编号 }}（{{ item.effective_survey.版本 }}）
                  {{ item.survey_area }}㎡
                </template>
                <template v-else>缺少签字齐全的生效测绘</template>
              </dd>
            </div>
            <div>
              <dt>既有展位占用</dt>
              <dd>{{ item.existing_occupancy.total }}㎡（{{ item.existing_occupancy.booths.length }} 个展位）</dd>
            </div>
            <div>
              <dt>测绘余量</dt>
              <dd>{{ item.measured_remaining ?? '—' }}㎡</dd>
            </div>
            <div>
              <dt>已确认换位</dt>
              <dd>{{ item.confirmed_area }}㎡ ／ 待确认 {{ item.pending_area }}㎡</dd>
            </div>
            <div>
              <dt>当前可换入</dt>
              <dd class="capacity-strong">{{ item.available_for_swap ?? '—' }}㎡</dd>
            </div>
            <div>
              <dt>场馆登记总余量（仅供参考）</dt>
              <dd>{{ item.venue_total_remaining ?? '—' }}㎡</dd>
            </div>
          </dl>
        </article>
      </div>
      <p v-else class="empty-state">暂无场馆展期数据</p>
    </section>

    <!-- 测绘口径对比 -->
    <section v-if="compare" class="board-card">
      <h4>测绘版本口径</h4>
      <table class="data-table">
        <thead>
          <tr>
            <th>测绘编号</th><th>版本</th><th>测绘可用面积</th><th>签字齐全</th><th>状态</th><th>口径结论</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="survey in compare.items"
            :key="survey.id"
            :data-testid="`survey-${survey.id}`"
            :class="survey.is_effective ? 'row-effective' : ''"
          >
            <td>{{ survey.测绘编号 }}</td>
            <td>{{ survey.版本 }}</td>
            <td>{{ survey.测绘可用面积 }}㎡</td>
            <td>{{ survey.签字齐全 ? '是' : '否' }}</td>
            <td>{{ survey.status }}</td>
            <td>{{ survey.口径说明 }}</td>
          </tr>
        </tbody>
      </table>
    </section>

    <!-- 换位单对照 -->
    <section class="board-card">
      <h4>换位单（{{ board?.total ?? 0 }} 张，可确认 {{ board?.confirmable_count ?? 0 }} 张）</h4>
      <table v-if="board?.items?.length" class="data-table">
        <thead>
          <tr>
            <th>受理编号</th><th>申请人</th><th>原展位</th><th>换入面积</th>
            <th>关联测绘</th><th>生效测绘</th><th>状态</th><th>裁决</th><th>保留展位</th><th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="item in board.items"
            :key="item.reservation.id"
            :data-testid="`reservation-${item.reservation.id}`"
            :data-status="item.status"
          >
            <td>{{ item.受理编号 }}</td>
            <td>{{ item.reservation.申请人 }}</td>
            <td>{{ item.reservation.原展位 }}</td>
            <td>{{ item.reservation.换入面积 }}㎡</td>
            <td>
              {{ item.linked_survey?.测绘编号 || '—' }}
              <span v-if="item.linked_survey && !item.linked_survey_effective" class="text-warn">（已被替代）</span>
            </td>
            <td>
              {{ item.effective_survey?.测绘编号 || '—' }}
              <span class="text-muted">（{{ item.effective_survey?.版本 || '无' }}）</span>
            </td>
            <td>{{ item.status }}</td>
            <td :class="item.status === '已确认' ? 'text-success' : item.can_confirm ? 'text-success' : 'text-danger'">
              <template v-if="item.status === '已确认'">{{ item.decision_reason }}</template>
              <template v-else-if="item.can_confirm">可确认：{{ item.decision_reason }}</template>
              <template v-else>{{ item.decision_reason }}</template>
            </td>
            <td>{{ item.retained_booth?.展位编号 || '—' }}</td>
            <td class="row-actions">
              <button
                v-if="item.can_confirm && item.status === '待确认'"
                class="link"
                :data-testid="`confirm-${item.reservation.id}`"
                type="button"
                @click="confirm(item.reservation.id)"
              >
                确认换入
              </button>
              <button
                v-if="item.status === '待确认' || item.status === '已确认'"
                class="link"
                :data-testid="`abandon-${item.reservation.id}`"
                type="button"
                @click="abandon(item.reservation.id)"
              >
                放弃换位
              </button>
            </td>
          </tr>
        </tbody>
      </table>
      <p v-else class="empty-state">暂无换位预留</p>
    </section>

    <!-- 新申请 -->
    <section class="board-card">
      <h4>提交换入申请</h4>
      <form class="filter-bar" @submit.prevent="submit">
        <label class="filter-item">
          <span>场馆名称</span>
          <input v-model="form.场馆名称" data-testid="swap-venue" required />
        </label>
        <label class="filter-item">
          <span>展期</span>
          <input v-model="form.展期" data-testid="swap-period" required />
        </label>
        <label class="filter-item">
          <span>申请人</span>
          <input v-model="form.申请人" data-testid="swap-applicant" required />
        </label>
        <label class="filter-item">
          <span>原展位</span>
          <input v-model="form.原展位" data-testid="swap-booth" required />
        </label>
        <label class="filter-item">
          <span>换入面积（㎡）</span>
          <input v-model.number="form.换入面积" data-testid="swap-area" min="1" step="1" type="number" required />
        </label>
        <button class="btn primary" data-testid="swap-submit" type="submit" :disabled="submitting">
          {{ submitting ? '提交中…' : '提交换入申请' }}
        </button>
      </form>
      <p v-if="lastReceipt" class="receipt">
        受理编号 <strong>{{ lastReceipt.受理编号 }}</strong>
        <span class="text-muted">
          （{{ lastReceipt.reused ? '断线重投已沿用原预留' : '已受理，尚无确认回执' }}）
        </span>
      </p>
    </section>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  abandonReservation,
  confirmReservation,
  fetchAvailability,
  fetchSurveyCompare,
  fetchSwapBoard,
  issueReservation,
} from '@/api/swap-client'
import type { CapacitySnapshot, SurveyCompare, SwapBoard } from '@/data/swap-types'

const VENUE = 'A馆主展厅'
const PERIOD = '2026秋季科技文化博览会'

const availability = ref<CapacitySnapshot[]>([])
const board = ref<SwapBoard | null>(null)
const compare = ref<SurveyCompare | null>(null)
const errorMessage = ref('')
const noticeMessage = ref('')
const submitting = ref(false)
const lastReceipt = ref<{ 受理编号: string; reused: boolean } | null>(null)

const form = ref({
  场馆名称: VENUE,
  展期: PERIOD,
  申请人: '',
  原展位: '',
  换入面积: 12,
  client_request_id: '',
})

const capacities = computed(() => availability.value)

function newRequestId(): string {
  const suffix = `${Date.now()}-${Math.floor(Math.random() * 10000)}`
  return `req-${suffix}`
}

async function refresh() {
  errorMessage.value = ''
  try {
    const [avail, boardResult, compareResult] = await Promise.all([
      fetchAvailability(),
      fetchSwapBoard(),
      fetchSurveyCompare(VENUE, PERIOD),
    ])
    availability.value = avail.items
    board.value = boardResult
    compare.value = compareResult
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '换位数据加载失败'
  }
}

async function confirm(id: number) {
  errorMessage.value = ''
  noticeMessage.value = ''
  try {
    const result = await confirmReservation(id)
    noticeMessage.value = result.reason ?? result.message ?? '已确认'
    await refresh()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '确认失败'
  }
}

async function abandon(id: number) {
  errorMessage.value = ''
  noticeMessage.value = ''
  try {
    const result = await abandonReservation(id)
    noticeMessage.value = result.reason ?? result.message ?? '已放弃'
    await refresh()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '放弃失败'
  }
}

async function submit() {
  errorMessage.value = ''
  noticeMessage.value = ''
  submitting.value = true
  try {
    if (!form.value.client_request_id) form.value.client_request_id = newRequestId()
    const result = await issueReservation({ ...form.value })
    if (!result.ok) throw new Error(result.message || '申请被拒绝')
    lastReceipt.value = {
      受理编号: result.entry?.受理编号 ?? '',
      reused: Boolean(result.reused),
    }
    await refresh()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '提交失败'
  } finally {
    submitting.value = false
  }
}

onMounted(refresh)
</script>

<style scoped>
.board-card {
  background: #f8f9fa;
  border-radius: 8px;
  padding: 16px;
  margin-bottom: 16px;
}
.board-card h4 { margin: 0 0 12px; color: #333; }
.capacity-grid { display: grid; gap: 12px; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); }
.capacity-item { border-radius: 8px; padding: 12px; background: #fff; border: 1px solid #e5e7eb; }
.capacity-item.capacity-ok { border-left: 4px solid #52c41a; }
.capacity-item.capacity-warn { border-left: 4px solid #fa8c16; }
.capacity-head { display: flex; align-items: center; gap: 8px; margin-bottom: 8px; }
.badge { font-size: 11px; padding: 2px 8px; border-radius: 10px; background: #e8f4ff; color: #1890ff; }
.capacity-stats { margin: 0; display: grid; gap: 6px; }
.capacity-stats div { display: flex; justify-content: space-between; gap: 12px; font-size: 13px; }
.capacity-stats dt { color: #64748b; }
.capacity-stats dd { margin: 0; }
.capacity-strong { font-weight: 700; color: #1f6feb; }
.row-effective { background: #f6ffed; }
.text-success { color: #52c41a; }
.text-danger { color: #f5222d; }
.text-warn { color: #fa8c16; }
.text-muted { color: #94a3b8; font-size: 12px; }
.notice-text { color: #1f6feb; }
.receipt { margin: 8px 0 0; font-size: 13px; }
</style>
