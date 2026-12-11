<script setup lang="ts">
import { ref, watch } from "vue";
import { Download, FileUp, CalendarDays } from "lucide-vue-next";
import { api, downloadExcel, uploadExcel } from "../api";
import { admin, fail, notify, state } from "../state";
import type { MonthRecord, MonthView, OfficialPreview } from "../types";
import Modal from "./Modal.vue";
import ScheduleGrid from "./ScheduleGrid.vue";
import ShiftLegend from "./ShiftLegend.vue";

const props = defineProps<{ month: string }>();
const data = ref<MonthView | null>(null);
const records = ref<MonthRecord[]>([]);
const selectedRecord = ref<number | null>(null);
const preview = ref<OfficialPreview | null>(null);
const file = ref<File | null>(null);
const input = ref<HTMLInputElement>();
const busy = ref(false);
const loading = ref(false);
let requestId = 0;

async function load() {
  const id = ++requestId;
  loading.value = true;
  const query = new URLSearchParams({ view: "official" });
  if (selectedRecord.value)
    query.set("record_id", String(selectedRecord.value));
  try {
    const [result, history] = await Promise.all([
      api<MonthView>(`/months/${props.month}?${query}`),
      api<MonthRecord[]>(`/months/${props.month}/records`),
    ]);
    if (id !== requestId) return;
    data.value = result;
    records.value = history;
  } catch (e) {
    if (id === requestId) {
      data.value = null;
      fail(e);
    }
  } finally {
    if (id === requestId) loading.value = false;
  }
}
watch(() => [state.refresh, selectedRecord.value], load, { immediate: true });

async function chooseFile(event: Event) {
  const picked = (event.target as HTMLInputElement).files?.[0];
  if (input.value) input.value.value = "";
  if (!picked) return;
  if (
    !picked.name.toLowerCase().endsWith(".xlsx") ||
    picked.size > 5 * 1024 * 1024
  ) {
    notify("Chọn file .xlsx tối đa 5 MB đã xuất từ web.", true);
    return;
  }
  busy.value = true;
  try {
    const query = new URLSearchParams({ filename: picked.name });
    preview.value = await uploadExcel<OfficialPreview>(
      `/months/${props.month}/official/preview?${query}`,
      picked,
    );
    file.value = picked;
  } catch (e) {
    fail(e);
  } finally {
    busy.value = false;
  }
}
async function apply() {
  if (!file.value || !preview.value) return;
  busy.value = true;
  try {
    const query = new URLSearchParams({
      filename: file.value.name,
      expected_approved_id: String(preview.value.source_approved_id),
    });
    if (preview.value.expected_record_id !== null)
      query.set("expected_record_id", String(preview.value.expected_record_id));
    await uploadExcel(`/months/${props.month}/official?${query}`, file.value);
    preview.value = null;
    file.value = null;
    selectedRecord.value = null;
    state.refresh++;
    notify(
      "Đã lưu lịch chính thức. Trang Lịch trực sẽ mặc định hiển thị bản này.",
    );
  } catch (e) {
    fail(e);
  } finally {
    busy.value = false;
  }
}
async function exportExcel() {
  try {
    await downloadExcel(
      props.month,
      "official",
      undefined,
      selectedRecord.value || undefined,
    );
  } catch (e) {
    fail(e);
  }
}
function closePreview() {
  if (!busy.value) {
    preview.value = null;
    file.value = null;
  }
}
function time(value: string) {
  return new Date(value).toLocaleString("vi-VN");
}
</script>

<template>
  <div class="inline-note">
    Lịch chính thức là lịch anh em đi ca sau khi đổi ca bên ngoài. Lịch chốt sau
    repair tiếp tục dùng để tính công, OT, repair và cân lịch năm.
  </div>
  <div class="panel-toolbar official-toolbar">
    <label class="record-picker"
      >Bản đang xem
      <select v-model="selectedRecord" :disabled="loading || busy">
        <option :value="null">Lịch chính thức hiện tại</option>
        <option v-for="record in records" :key="record.id" :value="record.id">
          {{ record.kind === "official" ? "Chính thức" : "Chốt" }} #{{
            record.id
          }}
          · {{ time(record.created_at)
          }}{{ record.current ? " · Đang dùng" : "" }}
        </option>
      </select>
    </label>
    <div class="actions push-right">
      <button
        class="button"
        :disabled="loading || !data?.version_id"
        @click="exportExcel"
      >
        <Download :size="16" />{{
          data?.kind === "official" ? "Tải Excel gốc" : "Xuất Excel"
        }}
      </button>
      <template v-if="admin">
        <input
          ref="input"
          class="official-file-input"
          type="file"
          accept=".xlsx"
          aria-label="File lịch chính thức"
          @change="chooseFile"
        />
        <button
          class="button primary"
          :disabled="busy || loading || !data?.state.approved_id"
          @click="input?.click()"
        >
          <FileUp :size="16" />{{
            busy ? "Đang đọc file…" : "Tải lên lịch chính thức"
          }}
        </button>
      </template>
    </div>
  </div>
  <div
    v-if="!data?.state.approved_id && !loading"
    class="inline-note warning-note"
  >
    Chốt lịch repair trước khi tải lên lịch chính thức.
  </div>
  <div v-if="selectedRecord" class="inline-note">
    Đang xem bản đã lưu #{{ selectedRecord }}. Việc xem lịch sử không thay đổi
    lịch đang dùng.
    <span v-if="records.find((r) => r.id === selectedRecord)?.note">{{
      records.find((r) => r.id === selectedRecord)?.note
    }}</span>
  </div>
  <div
    v-if="data?.official"
    class="inline-note"
    :class="{ 'warning-note': !data.official.based_on_current_approved }"
  >
    <span
      >{{ data.official.filename }} · {{ data.official.created_by }} ·
      {{ time(data.official.created_at) }} · từ bản chốt #{{
        data.official.approved_version_id
      }}.
      <template v-if="!data.official.based_on_current_approved">
        Lịch chốt đã thay đổi sau lần nhập này; lịch chính thức vẫn được
        giữ.</template
      >
    </span>
  </div>
  <div v-if="loading" class="loading-bar"></div>
  <div v-if="data?.version_id" class="table-toolbar">
    <span class="muted"
      >{{ data.employees.length }} nhân sự ·
      {{ data.kind === "official" ? "Lịch chính thức" : "Lịch chốt" }} #{{
        data.version_id
      }}</span
    ><ShiftLegend />
  </div>
  <ScheduleGrid v-if="data?.version_id" :data="data" />
  <div v-else-if="!loading" class="empty-state">
    <CalendarDays :size="36" />
    <h3>Chưa có lịch chính thức</h3>
    <p>Tải file Excel đã được thống nhất để hiển thị lịch đi ca cho anh em.</p>
  </div>
  <footer class="panel-footer">
    Giữ nguyên ID, các cột ngày và mã ca trong mẫu Excel xuất từ web. Mỗi lần
    nhập giữ lại một bản lịch sử và file gốc.
  </footer>

  <Modal
    v-if="preview"
    title="Xem trước lịch chính thức"
    wide
    @close="closePreview"
  >
    <p>
      <strong>{{ preview.filename }}</strong> · {{ props.month }} ·
      {{ preview.employees.length }} nhân sự · {{ preview.changed_cells }} ô
      khác bản chốt.
    </p>
    <p class="form-hint">
      Chỉ đọc cấu trúc file, tháng, ID và mã ca. Không kiểm tra quy tắc xếp ca.
      Áp dụng sẽ hiển thị bản này ở Lịch trực.
    </p>
    <ScheduleGrid :data="preview" :compare="true" />
    <div class="dialog-footer">
      <button class="button" :disabled="busy" @click="closePreview">Hủy</button>
      <button class="button primary" :disabled="busy" @click="apply">
        {{ busy ? "Đang lưu…" : "Áp dụng lịch chính thức" }}
      </button>
    </div>
  </Modal>
</template>

<style scoped>
.official-file-input {
  display: none;
}
.record-picker {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.record-picker select {
  max-width: min(430px, 76vw);
}
.official-toolbar {
  flex-wrap: wrap;
}
</style>
