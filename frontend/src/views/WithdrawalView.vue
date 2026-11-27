<template>
  <section class="page" data-module="withdrawal-flow">
    <header class="page-head">
      <div>
        <h2>监理撤回签认流程</h2>
        <p class="page-desc">
          监理撤回已签认的变更签证，撤回结果同步到施工排期待处理清单；排期主管凭回执恢复未执行窗口，
          已开工部分登记后续处理；班组开工冲突时答复受理结果与下一班时段。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn" type="button" data-testid="refresh" @click="reload">刷新清单</button>
      </div>
    </header>

    <p v-if="message" class="error-text" :data-testid="`message-${messageType}`">{{ message }}</p>

    <div class="stat-row">
      <article class="stat-card">
        <span class="stat-label">待处理窗口</span>
        <strong class="stat-value" data-testid="stat-pending">{{ pending.length }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">可直接恢复</span>
        <strong class="stat-value" data-testid="stat-restorable">
          {{ pending.filter((i) => i.窗口可恢复).length }}
        </strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">已开工待处理</span>
        <strong class="stat-value" data-testid="stat-started">
          {{ pending.filter((i) => !i.窗口可恢复).length }}
        </strong>
      </article>
    </div>

    <!-- 1. 监理撤回 -->
    <article class="panel" data-testid="panel-withdraw">
      <h3>① 监理撤回签认</h3>
      <form class="analysis-form" @submit.prevent="doWithdraw">
        <label class="filter-item">
          <span>变更签证 id</span>
          <input v-model="withdrawForm.changeId" data-testid="withdraw-id" required placeholder="已签认签证 id" />
        </label>
        <label class="filter-item">
          <span>撤回人</span>
          <input v-model="withdrawForm.撤回人" data-testid="withdraw-user" placeholder="监理姓名" />
        </label>
        <label class="filter-item">
          <span>撤回原因</span>
          <input v-model="withdrawForm.撤回原因" data-testid="withdraw-reason" required placeholder="撤回依据" />
        </label>
        <button class="btn primary" data-testid="withdraw-submit" type="submit">撤回签认</button>
      </form>
    </article>

    <!-- 2. 排期待处理清单 + 回执办理 -->
    <article class="panel" data-testid="panel-pending">
      <h3>② 施工排期待处理清单（凭回执办理）</h3>
      <table class="data-table">
        <thead>
          <tr>
            <th>回执编号</th><th>施工窗口</th><th>窗口处置</th><th>能否恢复</th>
            <th>恢复状态</th><th>撤回原因</th><th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in pending" :key="item.回执编号" :data-testid="`pending-${item.回执编号}`">
            <td>{{ item.回执编号 }}</td>
            <td>{{ item.施工窗口 }}</td>
            <td>{{ item.窗口处置 }}</td>
            <td>{{ item.窗口可恢复 ? '可恢复' : '已开工不可直接恢复' }}</td>
            <td>{{ item.恢复状态 }}</td>
            <td>{{ item.撤回原因 }}</td>
            <td class="row-actions">
              <button
                v-if="item.窗口可恢复"
                class="link" type="button"
                :data-testid="`restore-${item.回执编号}`"
                @click="doRestore(item.回执编号)"
              >凭回执恢复</button>
              <button
                v-else
                class="link" type="button"
                :data-testid="`followup-${item.回执编号}`"
                @click="openFollowUp(item.回执编号)"
              >登记后续处理</button>
            </td>
          </tr>
          <tr v-if="!pending.length">
            <td colspan="7" class="empty-state">暂无撤回待处理窗口</td>
          </tr>
        </tbody>
      </table>
    </article>

    <!-- 3. 窗口可恢复性（监理查询） -->
    <article class="panel" data-testid="panel-recoverability">
      <h3>③ 窗口可恢复性查询（监理）</h3>
      <form class="analysis-form" @submit.prevent="doRecoverability">
        <label class="filter-item">
          <span>计划工序</span>
          <input v-model="recoverForm.process" data-testid="recover-process" required />
        </label>
        <label class="filter-item">
          <span>施工时段</span>
          <input v-model="recoverForm.slot" data-testid="recover-slot" placeholder="如 上午 / 下午" />
        </label>
        <button class="btn" data-testid="recover-submit" type="submit">查询能否恢复</button>
      </form>
      <div v-if="recoverability" class="analysis-summary" data-testid="recover-result">
        <span>窗口：{{ recoverability.计划工序 }} {{ recoverability.施工时段 }}</span>
        <span>能否直接恢复：<strong>{{ recoverability.能否直接恢复 ? '是' : '否' }}</strong></span>
        <span>处置：{{ recoverability.窗口处置 || '—' }}</span>
        <span>下一班时段：{{ recoverability.下一班时段 }}</span>
        <span>回执：{{ recoverability.回执编号 || '—' }}</span>
      </div>
    </article>

    <!-- 4. 班组在途开工请求 -->
    <article class="panel" data-testid="panel-crew">
      <h3>④ 班组在途开工请求</h3>
      <form class="analysis-form" @submit.prevent="doCrewStart">
        <label class="filter-item">
          <span>班组编号</span>
          <input v-model="crewForm.班组编号" data-testid="crew-no" required />
        </label>
        <label class="filter-item">
          <span>计划工序</span>
          <input v-model="crewForm.计划工序" data-testid="crew-process" required />
        </label>
        <label class="filter-item">
          <span>施工时段</span>
          <input v-model="crewForm.施工时段" data-testid="crew-slot" placeholder="如 上午 / 下午" />
        </label>
        <button class="btn primary" data-testid="crew-submit" type="submit">提交开工请求</button>
      </form>
      <table v-if="crewReplies.length" class="data-table">
        <thead>
          <tr><th>班组</th><th>工序</th><th>本次是否受理</th><th>下一班时段</th><th>回执</th><th>说明</th></tr>
        </thead>
        <tbody>
          <tr v-for="(reply, idx) in crewReplies" :key="idx" :data-testid="`crew-reply-${idx}`">
            <td>{{ reply.班组编号 }}</td>
            <td>{{ reply.计划工序 }}</td>
            <td>{{ reply.本次开工是否受理 }}</td>
            <td>{{ reply.下一班时段 }}</td>
            <td>{{ reply.回执编号 || '—' }}</td>
            <td>{{ reply.说明 }}</td>
          </tr>
        </tbody>
      </table>
    </article>

    <!-- 后续处理弹窗 -->
    <div v-if="followUpVisible" class="modal-backdrop" data-testid="followup-modal">
      <form class="modal" @submit.prevent="doFollowUp">
        <h3>登记后续处理（回执 {{ followUpForm.回执编号 }}）</h3>
        <label class="create-field">
          <span>处理结论</span>
          <textarea v-model="followUpForm.处理结论" data-testid="followup-conclusion" required rows="3" />
        </label>
        <label class="create-field">
          <span>处理人</span>
          <input v-model="followUpForm.处理人" data-testid="followup-user" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="followUpVisible = false">取消</button>
          <button class="btn primary" data-testid="followup-submit" type="submit">确认登记</button>
        </div>
      </form>
    </div>
  </section>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import {
  fetchRecoverability,
  fetchWithdrawalPending,
  registerFollowUp,
  restoreWindow,
  submitCrewStart,
  withdrawChange,
  type CrewStartReply,
  type Recoverability,
  type WithdrawPendingItem,
} from '@/api/backend-service'

const pending = ref<WithdrawPendingItem[]>([])
const message = ref('')
const messageType = ref<'ok' | 'err'>('ok')
const recoverability = ref<Recoverability | null>(null)
const crewReplies = ref<CrewStartReply[]>([])

const withdrawForm = reactive({ changeId: '', 撤回人: '', 撤回原因: '' })
const recoverForm = reactive({ process: '', slot: '' })
const crewForm = reactive({ 班组编号: '', 计划工序: '', 施工时段: '' })
const followUpVisible = ref(false)
const followUpForm = reactive({ 回执编号: '', 处理结论: '', 处理人: '' })

function notify(text: string, type: 'ok' | 'err' = 'ok') {
  message.value = text
  messageType.value = type
}

async function reload() {
  try {
    const data = await fetchWithdrawalPending()
    pending.value = data.items
  } catch (e) {
    notify(e instanceof Error ? e.message : '待处理清单读取失败', 'err')
  }
}

async function doWithdraw() {
  try {
    const r = await withdrawChange(Number(withdrawForm.changeId), {
      撤回人: withdrawForm.撤回人 || undefined,
      撤回原因: withdrawForm.撤回原因,
    })
    if (!r.ok) throw new Error(r.message)
    notify(r.message, 'ok')
    withdrawForm.changeId = ''
    withdrawForm.撤回原因 = ''
    await reload()
  } catch (e) {
    notify(e instanceof Error ? e.message : '撤回失败', 'err')
  }
}

async function doRestore(receipt: string) {
  try {
    const r = await restoreWindow({ 回执编号: receipt, 操作人: '排期主管' })
    if (!r.ok) throw new Error(r.message)
    notify(r.message, 'ok')
    await reload()
  } catch (e) {
    notify(e instanceof Error ? e.message : '恢复失败', 'err')
  }
}

function openFollowUp(receipt: string) {
  followUpForm.回执编号 = receipt
  followUpForm.处理结论 = ''
  followUpVisible.value = true
}

async function doFollowUp() {
  try {
    const r = await registerFollowUp({
      回执编号: followUpForm.回执编号,
      处理结论: followUpForm.处理结论,
      处理人: followUpForm.处理人 || '排期主管',
    })
    if (!r.ok) throw new Error(r.message)
    followUpVisible.value = false
    notify(r.message, 'ok')
    await reload()
  } catch (e) {
    notify(e instanceof Error ? e.message : '后续处理登记失败', 'err')
  }
}

async function doRecoverability() {
  try {
    recoverability.value = await fetchRecoverability(
      recoverForm.process,
      recoverForm.slot || undefined,
    )
  } catch (e) {
    notify(e instanceof Error ? e.message : '可恢复性查询失败', 'err')
  }
}

async function doCrewStart() {
  try {
    const reply = await submitCrewStart({
      班组编号: crewForm.班组编号,
      计划工序: crewForm.计划工序,
      施工时段: crewForm.施工时段 || undefined,
    })
    crewReplies.value.unshift(reply)
    notify(reply.说明, 'ok')
    await reload()
  } catch (e) {
    notify(e instanceof Error ? e.message : '开工请求失败', 'err')
  }
}

onMounted(reload)
</script>

<style scoped>
.panel {
  background: #fff;
  border: 1px solid var(--border-color, #e2e8f0);
  border-radius: 8px;
  padding: 16px;
  margin-bottom: 18px;
}
.panel h3 { margin: 0 0 12px; font-size: 15px; }
.analysis-summary {
  display: flex;
  flex-wrap: wrap;
  gap: 16px;
  margin-top: 12px;
  font-size: 13px;
}
textarea {
  width: 100%;
  padding: 6px 8px;
  border: 1px solid var(--border-color, #e2e8f0);
  border-radius: 4px;
  font-size: 13px;
}
</style>
