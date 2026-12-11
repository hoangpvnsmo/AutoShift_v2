<script setup lang="ts">
import { computed, ref, watch } from "vue";
import {
  ArrowUpRight,
  CalendarDays,
  Check,
  CirclePlus,
  Equal,
  Play,
  RefreshCw,
  Trash2,
  Users,
} from "lucide-vue-next";
import { api } from "../api";
import {
  admin,
  dateText,
  fail,
  navigate,
  notify,
  refreshJobs,
  selectMonth,
  state,
  statuses,
  workflowNames,
} from "../state";
import type {
  Job,
  MonthState,
  MonthView,
  Statistics,
  Workflow,
  YearSummary,
} from "../types";
import Modal from "../components/Modal.vue";
import ScheduleGrid from "../components/ScheduleGrid.vue";
import StatisticsTable from "../components/StatisticsTable.vue";
const summary = ref<YearSummary | null>(null);
const statistics = ref<Statistics[]>([]);
const dialog = ref<Workflow | "clear" | "new" | null>(null);
const busy = ref(false);
const startMonth = ref(2);
const effectiveFrom = ref(`${state.year}-05-01`);
const confirmation = ref("");
const newYear = ref(state.year + 1);
const result = ref<Job | null>(null);
const preview = ref<MonthView | null>(null);
let requestId = 0;
async function load() {
  const id = ++requestId;
  try {
    const [a, b] = await Promise.all([
      api<YearSummary>(`/years/${state.year}`),
      api<Statistics[]>(`/years/${state.year}/statistics`),
    ]);
    if (id !== requestId) return;
    summary.value = a;
    statistics.value = b;
    if (state.resultJobId)
      result.value = await api<Job>(`/jobs/${state.resultJobId}`);
    else result.value = null;
  } catch (e) {
    fail(e);
  }
}
watch(() => [state.year, state.refresh, state.resultJobId], load, {
  immediate: true,
});
const counts = computed(() => ({
  planned: summary.value?.months.filter((m) => m.planned).length || 0,
  approved: summary.value?.months.filter((m) => m.approved_id).length || 0,
  executing:
    summary.value?.months.filter((m) => m.official_record_id).length || 0,
}));
function monthStatus(month: MonthState) {
  if (!month.planned) return "Chưa có lịch";
  if (month.official_record_id) return "Có lịch chính thức";
  if (month.visible_id)
    return statuses[month.visible_status] || month.visible_status;
  if (month.draft_id) return "Có bản repair nháp";
  if (month.registration_count) return "Đang nhận đăng ký";
  return "Đã có lịch năm";
}
function openWorkflow(workflow: Workflow) {
  dialog.value = workflow;
  startMonth.value = Math.max(2, Number(state.month.slice(5)));
  effectiveFrom.value = `${state.month}-01`;
}
async function run() {
  busy.value = true;
  try {
    const job = await api<{ id: number }>("/jobs", "POST", {
      workflow: dialog.value,
      year: state.year,
      ...(dialog.value === "year_balance"
        ? { start_month: startMonth.value }
        : {}),
      ...(dialog.value === "replan"
        ? { effective_from: effectiveFrom.value }
        : {}),
    });
    dialog.value = null;
    await refreshJobs();
    notify(`Đã bắt đầu tác vụ #${job.id}. Theo dõi ở thanh phía trên.`);
  } catch (e) {
    fail(e);
  } finally {
    busy.value = false;
  }
}
async function clearYear() {
  busy.value = true;
  try {
    await api(`/years/${state.year}/clear`, "POST", {
      confirmation: confirmation.value,
    });
    dialog.value = null;
    state.resultJobId = null;
    state.refresh++;
    notify("Đã xóa lịch của năm. Giữ nhân sự, quy tắc và nhật ký chạy.");
  } catch (e) {
    fail(e);
  } finally {
    busy.value = false;
  }
}
async function createYear() {
  busy.value = true;
  try {
    await api("/years", "POST", { year: newYear.value });
    const b = await api<{ years: { year: number; demo: boolean }[] }>(
      "/bootstrap",
    );
    state.years = b.years;
    state.year = newYear.value;
    state.month = `${newYear.value}-01`;
    dialog.value = null;
    notify("Đã khởi tạo năm từ CSDL đầu vào.");
  } catch (e) {
    fail(e);
  } finally {
    busy.value = false;
  }
}
async function apply() {
  if (!result.value) return;
  busy.value = true;
  try {
    await api(`/jobs/${result.value.id}/apply`, "POST");
    state.resultJobId = null;
    state.refresh++;
    await refreshJobs();
    notify("Đã áp dụng kế hoạch năm. Lịch base ban đầu được giữ nguyên.");
  } catch (e) {
    fail(e);
  } finally {
    busy.value = false;
  }
}
async function inspect(month: string) {
  if (!result.value) return;
  try {
    preview.value = await api<MonthView>(
      `/months/${month}?job_id=${result.value.id}`,
    );
  } catch (e) {
    fail(e);
  }
}
</script>
<template>
  <section class="page">
    <div class="panel annual-overview">
      <div class="panel-toolbar">
        <div>
          <h2>Lịch nền & tiến độ các tháng</h2>
          <p class="muted small-text">
            Base #{{ summary?.base_revision_id || "—" }} · Kế hoạch đang dùng
            #{{ summary?.current_revision_id || "—" }}
          </p>
        </div>
        <div v-if="admin" class="actions push-right">
          <button class="button" @click="dialog = 'new'">
            <CirclePlus :size="15" />Thêm năm
          </button>
          <button class="button" @click="openWorkflow('annual')">
            <CalendarDays :size="16" />Lập kế hoạch năm</button
          ><button
            class="button primary"
            :disabled="!summary?.current_revision_id"
            @click="openWorkflow('year_balance')"
          >
            <Equal :size="16" />Cân bằng năm</button
          ><button
            class="button primary"
            :disabled="!summary?.current_revision_id"
            @click="openWorkflow('replan')"
          >
            <RefreshCw :size="16" />Lập lại kế hoạch năm
          </button>
          <button
            class="button danger subtle"
            @click="
              dialog = 'clear';
              confirmation = '';
            "
            title="Xóa lịch trong năm đã chọn"
          >
            <Trash2 :size="16" />Xóa năm
          </button>
        </div>
      </div>
      <div class="overview-line">
        <span
          ><strong>{{ counts.planned }}/12</strong> tháng có kế hoạch</span
        ><span
          ><strong>{{ counts.approved }}</strong> tháng đã chốt</span
        ><span
          ><strong>{{ counts.executing }}</strong> tháng có lịch chính
          thức</span
        >
      </div>
      <div class="months-grid">
        <button
          v-for="month in summary?.months"
          :key="month.month"
          class="month-card"
          :class="{
            unplanned: !month.planned,
            'has-operation': month.visible_id,
            'selected-month': month.month === state.month,
          }"
          @click="
            selectMonth(month.month);
            navigate('monthly');
          "
        >
          <div class="month-card-header">
            <strong>Tháng {{ month.month.slice(5) }}</strong
            ><ArrowUpRight :size="16" />
          </div>
          <span class="month-card-status" :class="month.visible_status">{{
            monthStatus(month)
          }}</span
          ><span class="muted small-text"
            >{{ month.registration_count || 0 }} đăng ký chờ
            <template v-if="month.repair_status === 'reopened'"
              >· Đã mở lại</template
            ></span
          >
        </button>
      </div>
    </div>
    <div v-if="result" class="panel candidate-panel">
      <div class="panel-toolbar">
        <div>
          <h2>Phương án {{ workflowNames[result.workflow] }}</h2>
          <p class="muted small-text">
            Lần chạy #{{ result.id }} · {{ dateText(result.finished_at) }} ·
            Chưa thay lịch đang dùng
          </p>
        </div>
        <button
          v-if="!result.applied"
          class="button primary push-right"
          :disabled="busy"
          @click="apply"
        >
          <Check :size="16" />Áp dụng phương án</button
        ><span v-else class="badge approved push-right">Đã áp dụng</span>
      </div>
      <div class="candidate-content">
        <span class="badge succeeded">Kiểm định hợp lệ</span
        ><span>{{ result.report?.changed_cells || 0 }} ô thay đổi</span>
        <div class="actions">
          <button
            v-for="month in result.report?.changed_months || []"
            :key="month"
            class="button small"
            @click="inspect(month)"
          >
            Xem {{ month.slice(5) }}/{{ state.year }}
          </button>
        </div>
      </div>
    </div>
    <div class="panel">
      <div class="panel-toolbar">
        <div>
          <h2>Tổng hợp công năm {{ state.year }}</h2>
          <p class="muted small-text">
            Lịch công bố mới nhất từng tháng; tháng chưa công bố dùng kế hoạch
            năm. Công lễ là phần nằm trong công cơ bản.
          </p>
        </div>
      </div>
      <StatisticsTable :rows="statistics" />
      <footer class="panel-footer">
        Q = công cơ bản + (OT ca + OT ngoài giờ đã xác nhận) / 480 phút. “Lịch
        đã qua” tính theo ngày lịch, không phải dữ liệu chấm công.
      </footer>
    </div>
    <div v-if="summary?.revisions.length" class="panel">
      <div class="panel-toolbar"><h2>Các kế hoạch năm đã lưu</h2></div>
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>Phiên bản</th>
              <th>Tên</th>
              <th>Người tạo</th>
              <th>Thời gian</th>
              <th>Vai trò</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="revision in summary.revisions" :key="revision.id">
              <td>#{{ revision.id }}</td>
              <td>{{ revision.name }}</td>
              <td>{{ revision.created_by }}</td>
              <td>{{ dateText(revision.created_at) }}</td>
              <td>
                <span
                  v-if="revision.id === summary.base_revision_id"
                  class="badge planned"
                  >Base</span
                >
                <span
                  v-if="revision.id === summary.current_revision_id"
                  class="badge approved"
                  >Đang dùng</span
                >
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
    <Modal
      v-if="dialog && !['clear', 'new'].includes(dialog)"
      :title="workflowNames[dialog] || ''"
      @close="dialog = null"
      ><p>
        {{
          dialog === "annual"
            ? "Giải đủ 12 tháng, kiểm định và lưu thành phương án năm mới. Lịch đang dùng chỉ đổi sau khi bạn chọn áp dụng."
            : dialog === "year_balance"
              ? "Cân công và đêm theo thời gian tham gia của từng người từ lịch hiện tại, kể cả sau REPLAN thêm người. Giữ nguyên phần đã qua. Thay đổi nhân sự đang chờ cần REPLAN và áp dụng trước."
              : "Áp dụng các thay đổi đang chờ trong tab Nhân sự và lập lại phần tương lai."
        }}
      </p>
      <label v-if="dialog === 'year_balance'"
        >Bắt đầu cân từ tháng<select v-model.number="startMonth">
          <option v-for="n in 11" :key="n" :value="n + 1">
            Tháng {{ n + 1 }} / {{ state.year }}
          </option>
        </select></label
      ><label v-if="dialog === 'replan'"
        >Ngày hiệu lực<input
          v-model="effectiveFrom"
          type="date"
          required
        /><span class="form-hint"
          >Chọn ngày đầu tháng. Các thay đổi nhân sự có ngày hiệu lực từ thời
          điểm này trở đi.</span
        ></label
      >
      <p class="form-hint">
        Thông số chạy lấy từ Cấu hình & quy tắc. Không tự ghi đè lịch tháng đã
        công bố.
      </p>
      <div class="dialog-footer">
        <button class="button" @click="dialog = null">Để sau</button
        ><button class="button primary" :disabled="busy" @click="run">
          <Play :size="15" />Bắt đầu
        </button>
      </div></Modal
    >
    <Modal
      v-if="dialog === 'clear'"
      :title="`Xóa lịch năm ${state.year}`"
      @close="dialog = null"
      ><div class="inline-note warning-note">
        Xóa lịch năm, lịch repair, lịch chính thức, đăng ký và công việc ngoài
        giờ của năm {{ state.year }}. Giữ nhân sự, quy tắc và nhật ký chạy.
        Không thể hoàn tác từ giao diện.
      </div>
      <label
        >Nhập <strong>XOA {{ state.year }}</strong> để xác nhận<input
          v-model="confirmation"
          autocomplete="off"
          :placeholder="`XOA ${state.year}`"
      /></label>
      <div class="dialog-footer">
        <button class="button" @click="dialog = null">Hủy</button
        ><button
          class="button danger"
          :disabled="busy || confirmation !== `XOA ${state.year}`"
          @click="clearYear"
        >
          Xóa lịch năm
        </button>
      </div></Modal
    >
    <Modal v-if="dialog === 'new'" title="Khởi tạo năm" @close="dialog = null"
      ><p>
        Đọc nhân sự, định biên, giờ ca và lịch sử biên từ DATABASE trong
        settings.py. Dữ liệu mẫu chỉ hỗ trợ 2027.
      </p>
      <label
        >Năm<input v-model.number="newYear" type="number" min="2000" max="2100"
      /></label>
      <div class="dialog-footer">
        <button class="button primary" :disabled="busy" @click="createYear">
          Khởi tạo năm
        </button>
      </div></Modal
    >
    <Modal
      v-if="preview"
      :title="`So sánh phương án · ${preview.month}`"
      wide
      @close="preview = null"
      ><p class="form-hint">
        Ô thay đổi: lịch nguồn ở trên, phương án mới ở dưới.
      </p>
      <ScheduleGrid :data="preview" compare
    /></Modal>
  </section>
</template>
