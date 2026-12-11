<script setup lang="ts">
import { computed, ref, watch } from "vue";
import {
  Download,
  Eye,
  Play,
  RotateCcw,
  Send,
  FileUp,
  LockKeyhole,
  CalendarDays,
  Info,
} from "lucide-vue-next";
import { api, downloadExcel } from "../api";
import {
  admin,
  codeLabels,
  codeText,
  fail,
  notify,
  refreshJobs,
  state,
  statuses,
} from "../state";
import type { Job, MonthView, Person } from "../types";
import Modal from "../components/Modal.vue";
import MonthPicker from "../components/MonthPicker.vue";
import ScheduleGrid from "../components/ScheduleGrid.vue";
import ShiftLegend from "../components/ShiftLegend.vue";
import OfficialPanel from "../components/OfficialPanel.vue";
const data = ref<MonthView | null>(null);
const busy = ref(false);
const loading = ref(false);
const selected = ref<{ person: Person; day: string; code?: string } | null>(
  null,
);
const repairDialog = ref(false);
const coreRepair = ref(false);
const job = ref<Job | null>(null);
const mode = computed(() => state.monthlyMode);
const view = computed(() => (mode.value === "result" ? "repair" : "approved"));
let requestId = 0;
async function load() {
  const id = ++requestId;
  selected.value = null;
  if (mode.value === "official") {
    loading.value = false;
    return;
  }
  loading.value = true;
  const query = new URLSearchParams({ view: view.value });
  if (state.resultJobId && mode.value === "result")
    query.set("job_id", String(state.resultJobId));
  try {
    const result = await api<MonthView>(`/months/${state.month}?${query}`);
    if (id !== requestId) return;
    data.value = result;
    if (admin.value && result.state.draft_job_id)
      job.value = await api<Job>(`/jobs/${result.state.draft_job_id}`);
    else job.value = null;
  } catch (e) {
    if (id === requestId) {
      data.value = null;
      fail(e);
    }
  } finally {
    if (id === requestId) loading.value = false;
  }
}
watch(() => [state.month, state.refresh, mode.value, state.resultJobId], load, {
  immediate: true,
});
const overlay = computed(() =>
  mode.value === "registration"
    ? Object.fromEntries(
        data.value?.registrations.map((r) => [
          `${r.day}:${r.employee_id}`,
          r.code,
        ]) || [],
      )
    : undefined,
);
const canEdit = computed(
  () =>
    !!data.value?.version_id &&
    mode.value === "registration" &&
    state.user?.role !== "viewer" &&
    data.value.state.repair_status !== "approved",
);
const isLatestResult = computed(
  () =>
    !state.resultJobId || state.resultJobId === data.value?.state.draft_job_id,
);
function selectCell(person: Person, day: string, code?: string) {
  if (!admin.value && state.user?.employee_id !== person.id) {
    notify("Bạn chỉ được đăng ký cho chính mình.", true);
    return;
  }
  selected.value = { person, day, code };
}
async function register(code: string) {
  if (!selected.value) return;
  busy.value = true;
  try {
    await api(`/months/${state.month}/registrations`, "POST", {
      day: selected.value.day,
      employee_id: selected.value.person.id,
      code,
    });
    selected.value = null;
    await load();
    notify("Đã lưu đăng ký. Lịch công bố chưa thay đổi.");
  } catch (e) {
    fail(e);
  } finally {
    busy.value = false;
  }
}
async function action(name: string) {
  busy.value = true;
  try {
    await api(`/months/${state.month}/action`, "POST", {
      action: name,
      expected_job_id:
        state.resultJobId || data.value?.state.draft_job_id || null,
      expected_version: data.value?.state.approved_id || null,
    });
    notify(
      {
        preview: "Đã công bố tạm lịch repair.",
        approve: "Đã chốt lịch tháng.",
        reopen: "Đã mở lại để nhận đăng ký bổ sung.",
      }[name] || "Đã lưu.",
    );
    state.refresh++;
    state.resultJobId = null;
    if (name === "reopen") state.monthlyMode = "registration";
  } catch (e) {
    fail(e);
  } finally {
    busy.value = false;
  }
}
async function startRepair() {
  busy.value = true;
  try {
    const result = await api<{ id: number }>("/jobs", "POST", {
      workflow: coreRepair.value ? "tet_repair" : "repair",
      year: state.year,
      month: state.month,
    });
    await refreshJobs();
    repairDialog.value = false;
    notify(`Đã bắt đầu repair #${result.id}. Theo dõi tiến trình ở phía trên.`);
  } catch (e) {
    fail(e);
  } finally {
    busy.value = false;
  }
}
async function exportExcel() {
  try {
    await downloadExcel(
      state.month,
      view.value,
      state.resultJobId || undefined,
    );
  } catch (e) {
    fail(e);
  }
}
</script>
<template>
  <section class="page">
    <div class="panel schedule-panel">
      <div class="panel-toolbar">
        <MonthPicker /><span
          v-if="data && mode !== 'official'"
          class="badge"
          :class="data.state.repair_status"
          >{{ statuses[data.state.repair_status] }}</span
        >
        <div v-if="mode !== 'official'" class="actions push-right">
          <button
            class="button"
            :disabled="!data?.version_id"
            @click="exportExcel"
          >
            <Download :size="16" />Xuất Excel
          </button>
          <template v-if="admin">
            <button
              v-if="data?.state.repair_status === 'approved'"
              class="button"
              :disabled="busy"
              @click="action('reopen')"
            >
              <RotateCcw :size="15" />Mở lại
            </button>
            <button
              v-else
              class="button primary"
              :disabled="busy || !data?.version_id"
              @click="repairDialog = true"
            >
              <Play :size="15" />Chạy repair
            </button>
            <template v-if="mode === 'result' && data?.state.draft_id">
              <button
                class="button"
                :disabled="
                  busy ||
                  !isLatestResult ||
                  !data.draft_ready ||
                  data.state.repair_status === 'approved'
                "
                @click="action('preview')"
              >
                <Send :size="15" />Công bố tạm
              </button>
              <button
                class="button primary"
                :disabled="
                  busy ||
                  !isLatestResult ||
                  !data.draft_ready ||
                  data.state.repair_status === 'approved'
                "
                @click="action('approve')"
              >
                <LockKeyhole :size="15" />Chốt lịch
              </button>
            </template>
          </template>
        </div>
      </div>
      <div class="tab-bar">
        <button
          :class="{ active: mode === 'registration' }"
          @click="
            state.monthlyMode = 'registration';
            state.resultJobId = null;
          "
        >
          Đăng ký
          <span v-if="data?.registrations.length" class="count">{{
            data.registrations.length
          }}</span></button
        ><button
          :class="{ active: mode === 'result' }"
          @click="state.monthlyMode = 'result'"
        >
          <Eye :size="15" />Kết quả repair</button
        ><button
          :class="{ active: mode === 'official' }"
          @click="
            state.monthlyMode = 'official';
            state.resultJobId = null;
          "
        >
          <FileUp :size="15" />Lịch chính thức
        </button>
      </div>
      <OfficialPanel
        v-if="mode === 'official'"
        :key="state.month"
        :month="state.month"
      />
      <template v-else>
        <div
          class="inline-note"
          :class="{
            'warning-note':
              data?.state.repair_status === 'approved' &&
              mode === 'registration',
          }"
        >
          <Info :size="15" /><span>{{
            mode === "registration"
              ? data?.state.repair_status === "approved"
                ? "Tháng đã chốt. Người quản lý mở lại để nhận thay đổi đột xuất."
                : "Bấm ô lịch để đăng ký BKĐ, CT, ĐT. Chỉ ô thay đổi mới chia đôi: lịch nguồn ở trên, đăng ký ở dưới."
              : "Ô thay đổi hiển thị lịch trước ở trên, kết quả repair ở dưới. Kết quả chưa tự công bố."
          }}</span>
        </div>
        <div class="table-toolbar">
          <span class="muted"
            >{{ data?.employees.length || 0 }} nhân sự
            <template v-if="data?.version_id"
              >· Bản #{{ data.version_id }}</template
            ></span
          ><ShiftLegend />
        </div>
        <div
          v-if="mode === 'result' && job?.report"
          class="inline-note"
          :class="{
            'warning-note': job.report.solver_status === 'RESIDUAL_REMAINS',
          }"
        >
          <Info :size="15" /><span
            >Kiểm định hợp lệ · {{ job.report.changed_cells || 0 }} ô thay đổi ·
            {{
              job.report.solver_status === "RESIDUAL_REMAINS"
                ? "Còn chênh lệch công/đêm; xem kết quả trước khi chốt."
                : `Trạng thái bộ giải: ${job.report.solver_status}`
            }}</span
          >
        </div>
        <div v-if="loading" class="loading-bar"></div>
        <ScheduleGrid
          v-if="data?.version_id"
          :data="data"
          :editable="canEdit"
          :overlay="overlay"
          :compare="mode === 'result'"
          @cell="selectCell"
        />
        <div v-else-if="!loading" class="empty-state">
          <CalendarDays :size="36" />
          <h3>Chưa có lịch cho tháng này</h3>
          <p>Lập kế hoạch năm trước khi đăng ký và repair.</p>
        </div>
        <footer
          v-if="mode === 'result' && admin && data?.state.draft_id"
          class="panel-footer action-footer"
        >
          <span class="muted">{{
            !data.draft_ready && data.state.repair_status !== "approved"
              ? "Đăng ký hoặc nguồn lịch đã đổi. Chạy repair để tạo bản điều chỉnh mới."
              : job?.applied
                ? "Bản repair đã được công bố/áp dụng."
                : "Bản repair được lưu trong CSDL, chưa hiển thị ở Lịch trực."
          }}</span>
        </footer>
        <footer v-if="data?.statistics_warning" class="panel-footer">
          {{ data.statistics_warning }}
        </footer>
      </template>
    </div>
    <Modal
      v-if="selected"
      :title="`Đăng ký · ${selected.person.name}`"
      @close="selected = null"
    >
      <div class="selected-cell-info">
        <span
          >Ngày
          <strong>{{
            selected.day.split("-").reverse().join("/")
          }}</strong></span
        ><span
          >Lịch nguồn
          <strong
            >{{ codeText(selected.code) || "OFF" }} ·
            {{ codeLabels[selected.code || "OFF"] }}</strong
          ></span
        >
      </div>
      <div>
        <div class="registration-options">
          <button
            v-for="code in ['BKD', 'CT', 'DT', 'OFF']"
            :key="code"
            class="registration-option"
            :class="`shift-${code}`"
            :disabled="busy"
            @click="register(code)"
          >
            <strong>{{ codeText(code) || "OFF" }}</strong
            ><span>{{ codeLabels[code] }}</span>
          </button>
        </div>
        <div class="dialog-footer">
          <button
            v-if="['CT', 'DT', 'BKD'].includes(selected.code || '')"
            class="button"
            :disabled="busy"
            @click="register('CANCEL')"
          >
            Hủy công đặc biệt cũ</button
          ><button class="button" :disabled="busy" @click="register('DELETE')">
            Xóa đăng ký mới
          </button>
        </div>
      </div>
    </Modal>
    <Modal
      v-if="repairDialog"
      title="Chạy repair tháng"
      @close="repairDialog = false"
    >
      <p>
        Repair <strong>{{ state.month }}</strong> với
        <strong>{{ data?.registrations.length || 0 }} đăng ký</strong>. Lịch
        công bố hiện tại được giữ trong lúc chạy.
      </p>
      <label class="checkbox-line"
        ><input v-model="coreRepair" type="checkbox" />Cân ngày lõi lễ đã khai
        báo</label
      >
      <p class="form-hint">
        Thông số chạy và thứ tự mục tiêu lấy từ tab Cấu hình & quy tắc. Thời
        gian đã qua và các ô khóa được backend bảo vệ.
      </p>
      <div class="dialog-footer">
        <button class="button" @click="repairDialog = false">Để sau</button
        ><button class="button primary" :disabled="busy" @click="startRepair">
          <Play :size="15" />Bắt đầu repair
        </button>
      </div>
    </Modal>
  </section>
</template>
