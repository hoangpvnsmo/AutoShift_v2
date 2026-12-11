<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from "vue";
import {
  Activity,
  CheckCircle2,
  FileText,
  LoaderCircle,
  Square,
  XCircle,
} from "lucide-vue-next";
import { api } from "../api";
import {
  admin,
  dateText,
  fail,
  notify,
  refreshJobs,
  showResult,
  state,
  statuses,
  workflowNames,
} from "../state";
import type { Job } from "../types";
import Modal from "./Modal.vue";
const detail = ref<Job | null>(null);
const newest = computed(() => state.jobs[0]);
const running = computed(
  () => newest.value && ["queued", "running"].includes(newest.value.status),
);
let inFlight = false;
const timer = setInterval(async () => {
  if (inFlight || !state.user) return;
  inFlight = true;
  try {
    const old = state.jobs.find((j) =>
      ["queued", "running"].includes(j.status),
    )?.id;
    await refreshJobs();
    if (detail.value && ["queued", "running"].includes(detail.value.status))
      detail.value = await api<Job>(`/jobs/${detail.value.id}`);
    const finished = state.jobs.find((j) => j.id === old);
    if (finished && !["queued", "running"].includes(finished.status)) {
      state.refresh++;
      notify(
        finished.status === "succeeded"
          ? "Đã có kết quả. Xem trước rồi công bố hoặc áp dụng."
          : "Tác vụ đã kết thúc. Mở log để xem chi tiết.",
        finished.status !== "succeeded",
      );
    }
  } catch {
    /* Keep the existing view while a short connection fails. */
  } finally {
    inFlight = false;
  }
}, 2500);
onBeforeUnmount(() => clearInterval(timer));
async function openLog(job: Job) {
  try {
    detail.value = await api<Job>(`/jobs/${job.id}`);
  } catch (e) {
    fail(e);
  }
}
async function cancel() {
  if (!detail.value) return;
  try {
    await api(`/jobs/${detail.value.id}/cancel`, "POST");
    await refreshJobs();
    detail.value = await api<Job>(`/jobs/${detail.value.id}`);
    notify("Đã dừng tác vụ.");
  } catch (e) {
    fail(e);
  }
}
</script>
<template>
  <div
    class="job-banner"
    :class="{
      'job-running': running,
      'job-failed': newest && ['failed', 'interrupted'].includes(newest.status),
    }"
    aria-live="polite"
  >
    <template v-if="newest">
      <LoaderCircle v-if="running" :size="17" class="spin" /><CheckCircle2
        v-else-if="newest.status === 'succeeded'"
        :size="17"
      /><XCircle v-else :size="17" />
      <span class="badge" :class="newest.status">{{
        statuses[newest.status]
      }}</span>
      <strong>{{ workflowNames[newest.workflow] }}</strong>
      <span class="banner-description">{{
        newest.applied
          ? "Kết quả đã được áp dụng."
          : newest.status === "succeeded"
            ? "Đã kiểm định hợp lệ. Xem kết quả trước khi công bố hoặc áp dụng."
            : running
              ? "Bộ giải đang xử lý. Bạn có thể xem lịch và chuyển tab."
              : "Mở nhật ký để xem chi tiết."
      }}</span>
      <div class="banner-actions">
        <button v-if="admin" class="button small" @click="openLog(newest)">
          <FileText :size="14" />Theo dõi / log</button
        ><button
          v-if="admin && newest.status === 'succeeded' && newest.result_id"
          class="button primary small"
          @click="showResult(newest)"
        >
          Xem kết quả
        </button>
      </div>
    </template>
    <template v-else><Activity :size="17" /><strong>Sẵn sàng</strong></template>
  </div>
  <Modal
    v-if="detail"
    :title="`${workflowNames[detail.workflow]} · Lần chạy #${detail.id}`"
    wide
    @close="detail = null"
  >
    <div class="toolbar">
      <span class="badge" :class="detail.status">{{
        statuses[detail.status]
      }}</span
      ><span class="muted"
        >{{ dateText(detail.created_at) }} · {{ detail.actor }}</span
      ><button
        v-if="['queued', 'running'].includes(detail.status)"
        class="button danger small push-right"
        @click="cancel"
      >
        <Square :size="14" />Dừng tác vụ
      </button>
    </div>
    <pre class="log-output">{{ detail.log || "Đang chờ bộ giải…" }}</pre>
    <div v-if="detail.report" class="result-summary">
      <span
        >Kiểm định:
        <strong>{{
          detail.report.validation?.valid ? "Hợp lệ" : "Chưa có kết quả"
        }}</strong></span
      ><span
        >Ô thay đổi:
        <strong>{{ detail.report.changed_cells ?? "—" }}</strong></span
      ><span
        >Solver: <strong>{{ detail.report.solver_status || "—" }}</strong></span
      >
    </div>
    <div
      v-if="detail.status === 'succeeded' && detail.result_id"
      class="dialog-footer"
    >
      <button
        class="button primary"
        @click="
          showResult(detail);
          detail = null;
        "
      >
        Xem kết quả
      </button>
    </div>
  </Modal>
</template>
