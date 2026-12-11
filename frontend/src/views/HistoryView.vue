<script setup lang="ts">
import { ref, watch } from "vue";
import { FileCheck2, FileText, RefreshCw } from "lucide-vue-next";
import { api } from "../api";
import {
  admin,
  dateText,
  fail,
  refreshJobs,
  showResult,
  state,
  statuses,
  workflowNames,
} from "../state";
import type { Job } from "../types";
import Modal from "../components/Modal.vue";
const events = ref<
  {
    id: number;
    created_at: string;
    actor: string;
    action: string;
    month: string | null;
    detail: string;
  }[]
>([]);
const detail = ref<Job | null>(null);
const tab = ref("runs");
async function load() {
  try {
    await refreshJobs();
    if (admin.value) events.value = await api("/events");
  } catch (e) {
    fail(e);
  }
}
watch(() => state.refresh, load, { immediate: true });
async function inspect(job: Job) {
  try {
    detail.value = await api<Job>(`/jobs/${job.id}`);
  } catch (e) {
    fail(e);
  }
}
</script>
<template>
  <section class="page">
    <div class="panel">
      <div class="tab-bar">
        <button :class="{ active: tab === 'runs' }" @click="tab = 'runs'">
          <FileCheck2 :size="16" />Các lần chạy</button
        ><button
          v-if="admin"
          :class="{ active: tab === 'events' }"
          @click="tab = 'events'"
        >
          Nhật ký thao tác
        </button>
        <div class="actions push-right">
          <button class="button" @click="load">
            <RefreshCw :size="16" />Làm mới
          </button>
        </div>
      </div>
      <div class="table-scroll">
        <table v-if="tab === 'runs'" class="data-table">
          <thead>
            <tr>
              <th>Lần chạy</th>
              <th>Chức năng</th>
              <th>Phạm vi</th>
              <th>Thời gian</th>
              <th>Trạng thái</th>
              <th>Áp dụng</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="job in state.jobs" :key="job.id">
              <td>#{{ job.id }}</td>
              <td>{{ workflowNames[job.workflow] }}</td>
              <td>{{ job.month || job.year }}</td>
              <td>{{ dateText(job.created_at) }}</td>
              <td>
                <span class="badge" :class="job.status">{{
                  statuses[job.status]
                }}</span>
              </td>
              <td>{{ job.applied ? "Đã áp dụng" : "Chưa áp dụng" }}</td>
              <td>
                <div v-if="admin" class="actions">
                  <button class="button small" @click="inspect(job)">
                    <FileText :size="14" />Log / kiểm tra</button
                  ><button
                    v-if="job.status === 'succeeded' && job.result_id"
                    class="button small"
                    @click="showResult(job)"
                  >
                    Xem kết quả
                  </button>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
        <table v-else class="data-table">
          <thead>
            <tr>
              <th>Thời gian</th>
              <th>Người thực hiện</th>
              <th>Thao tác</th>
              <th>Tháng</th>
              <th>Nội dung</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="event in events" :key="event.id">
              <td>{{ dateText(event.created_at) }}</td>
              <td>{{ event.actor }}</td>
              <td>{{ event.action }}</td>
              <td>{{ event.month || "—" }}</td>
              <td>{{ event.detail || "—" }}</td>
            </tr>
          </tbody>
        </table>
        <div v-if="tab === 'runs' && !state.jobs.length" class="empty-state">
          <FileCheck2 :size="34" />
          <h3>Chưa có lần chạy từ giao diện</h3>
          <p>
            Các lần chạy Annual, Repair, Balance và Replan sẽ được ghi tại đây.
          </p>
        </div>
      </div>
    </div>
    <Modal
      v-if="detail"
      :title="`Lần chạy #${detail.id} · ${workflowNames[detail.workflow]}`"
      wide
      @close="detail = null"
      ><div class="result-summary">
        <span class="badge" :class="detail.status">{{
          statuses[detail.status]
        }}</span
        ><span
          >Kiểm định:
          <strong>{{
            detail.report?.validation?.valid ? "Hợp lệ" : "Chưa có lịch hợp lệ"
          }}</strong></span
        ><span
          >Ô đổi:
          <strong>{{ detail.report?.changed_cells ?? "—" }}</strong></span
        >
      </div>
      <p v-if="detail.report?.message" class="form-hint">
        {{ detail.report.message }}
      </p>
      <pre class="log-output">{{ detail.log || "Không có log." }}</pre>
      <div
        v-if="detail.result_id && detail.status === 'succeeded'"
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
      </div></Modal
    >
  </section>
</template>
