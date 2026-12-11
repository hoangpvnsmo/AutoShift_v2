<script setup lang="ts">
import { ref, watch } from "vue";
import { Download, CalendarDays, Menu } from "lucide-vue-next";
import { api, downloadExcel } from "../api";
import { fail, state, statuses } from "../state";
import type { MonthView } from "../types";
import MonthPicker from "../components/MonthPicker.vue";
import ScheduleGrid from "../components/ScheduleGrid.vue";
import ShiftLegend from "../components/ShiftLegend.vue";
const emit = defineEmits<{ openMenu: [] }>();
const data = ref<MonthView | null>(null);
const loading = ref(false);
const view = ref("display");
let requestId = 0;
watch(
  () => [state.month, state.refresh, view.value],
  async () => {
    const id = ++requestId;
    loading.value = true;
    try {
      const result = await api<MonthView>(
        `/months/${state.month}?view=${view.value}`,
      );
      if (id === requestId) data.value = result;
    } catch (e) {
      if (id === requestId) {
        data.value = null;
        fail(e);
      }
    } finally {
      if (id === requestId) loading.value = false;
    }
  },
  { immediate: true },
);
async function exportExcel() {
  try {
    await downloadExcel(state.month, view.value);
  } catch (e) {
    fail(e);
  }
}
</script>
<template>
  <section class="schedule-page" aria-label="Lịch trực">
    <div class="panel schedule-panel">
      <div class="panel-toolbar">
        <button
          class="icon-button mobile-menu-button"
          aria-label="Mở menu"
          @click="emit('openMenu')"
        >
          <Menu :size="21" />
        </button>
        <MonthPicker all-years />
        <select v-model="view" aria-label="Loại lịch hiển thị">
          <option value="display">Lịch chính thức</option>
          <option value="approved">Lịch chốt</option></select
        ><span v-if="data?.version_id" class="badge" :class="data.status">{{
          data.kind === "official"
            ? "Chính thức"
            : statuses[data.status] || data.status
        }}</span
        ><span v-if="data?.version_id" class="muted version-label"
          >{{
            {
              year: "Lịch năm",
              repair: "Lịch repair",
              execution: "Lịch thực hiện",
              official: "Lịch chính thức",
            }[data.kind]
          }}
          · #{{ data.version_id }}</span
        >
        <button
          class="button push-right"
          :disabled="!data?.version_id"
          @click="exportExcel"
        >
          <Download :size="16" />Xuất Excel
        </button>
      </div>
      <div v-if="data?.display_fallback" class="inline-note warning-note">
        Chưa có lịch chính thức. Đang hiển thị
        {{
          data.status === "approved"
            ? "lịch chốt"
            : data.status === "published"
              ? "lịch công bố tạm"
              : "lịch năm"
        }}.
      </div>
      <div
        v-else-if="view === 'approved' && data?.status !== 'approved'"
        class="inline-note warning-note"
      >
        Chưa có lịch chốt. Đang hiển thị
        {{ data?.status === "published" ? "lịch công bố tạm" : "lịch năm" }}.
      </div>
      <div
        v-if="data?.official"
        class="inline-note"
        :class="{ 'warning-note': !data.official.based_on_current_approved }"
      >
        <span
          >Nhập bởi {{ data.official.created_by }} ·
          {{ new Date(data.official.created_at).toLocaleString("vi-VN") }}.
          <template v-if="!data.official.based_on_current_approved">
            Lịch chốt đã thay đổi sau lần nhập này; lịch chính thức vẫn được giữ
            để anh em đi ca.</template
          ></span
        >
      </div>
      <div class="table-toolbar">
        <span class="muted"
          >{{ data?.employees.length || 0 }} nhân sự<span v-if="data?.demo">
            · Dữ liệu mẫu</span
          ></span
        ><ShiftLegend />
      </div>
      <div v-if="loading" class="loading-bar" aria-label="Đang tải lịch"></div>
      <ScheduleGrid v-if="data?.version_id" :data="data" />
      <div v-else-if="!loading" class="empty-state">
        <CalendarDays :size="36" />
        <h3>Tháng này chưa có lịch</h3>
        <p>Người quản lý lập kế hoạch năm để bắt đầu.</p>
      </div>
      <footer v-if="data?.status === 'published'" class="panel-footer">
        Lịch công bố tạm để anh em xem trước; có thể được điều chỉnh trước khi
        chốt.
      </footer>
    </div>
  </section>
</template>
