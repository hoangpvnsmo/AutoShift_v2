<script setup lang="ts">
import { computed, reactive, ref, watch } from "vue";
import { Check, CirclePlus, Clock3 } from "lucide-vue-next";
import { api } from "../api";
import { admin, fail, notify, numberText, state } from "../state";
import type { ExtraTask, PersonnelData, Person, Statistics } from "../types";
import Modal from "../components/Modal.vue";
const tasks = ref<ExtraTask[]>([]);
const stats = ref<Statistics[]>([]);
const people = ref<Person[]>([]);
const dialog = ref(false);
const busy = ref(false);
const monthFilter = ref("all");
const form = reactive({
  employee_id: state.user?.employee_id || 1,
  day: `${state.month}-01`,
  minutes: 60,
  description: "",
});
async function load() {
  try {
    const [a, b, c] = await Promise.all([
      api<ExtraTask[]>(`/years/${state.year}/tasks`),
      api<Statistics[]>(`/years/${state.year}/statistics`),
      api<PersonnelData>(`/years/${state.year}/personnel?month=${state.month}`),
    ]);
    tasks.value = a;
    stats.value = b;
    people.value = c.people;
  } catch (e) {
    fail(e);
  }
}
watch(() => [state.year, state.month, state.refresh], load, {
  immediate: true,
});
const filtered = computed(() =>
  tasks.value.filter(
    (t) =>
      monthFilter.value === "all" || t.day.slice(0, 7) === monthFilter.value,
  ),
);
function name(id: number) {
  return people.value.find((p) => p.id === id)?.name || `#${id}`;
}
async function save() {
  busy.value = true;
  try {
    await api(`/years/${state.year}/tasks`, "POST", form);
    dialog.value = false;
    form.description = "";
    await load();
    notify("Đã lưu công việc nháp. OT chỉ được cộng khi quản lý xác nhận.");
  } catch (e) {
    fail(e);
  } finally {
    busy.value = false;
  }
}
async function status(id: number, action: string) {
  try {
    await api(`/tasks/${id}/status`, "POST", { action });
    state.refresh++;
    notify(
      action === "confirmed"
        ? "Đã xác nhận và cộng OT ngoài giờ."
        : "Đã hủy công việc, không tính OT.",
    );
  } catch (e) {
    fail(e);
  }
}
</script>
<template>
  <section class="page">
    <div class="panel">
      <div class="panel-toolbar">
        <h2>Công việc đã nhập</h2>
        <select
          v-model="monthFilter"
          class="push-right"
          aria-label="Lọc tháng công việc"
        >
          <option value="all">Cả năm {{ state.year }}</option>
          <option
            v-for="n in 12"
            :key="n"
            :value="`${state.year}-${String(n).padStart(2, '0')}`"
          >
            Tháng {{ n }}
          </option>
        </select>
        <button
          v-if="state.user?.role !== 'viewer'"
          class="button primary"
          @click="
            dialog = true;
            form.day = `${state.month}-01`;
          "
        >
          <CirclePlus :size="16" />Nhập công việc
        </button>
      </div>
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>Ngày</th>
              <th>Nhân sự</th>
              <th>Nội dung</th>
              <th>Thời lượng</th>
              <th>Trạng thái</th>
              <th v-if="admin">Thao tác</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="(task, index) in filtered"
              :key="task.id || `source-${index}`"
            >
              <td>{{ task.day }}</td>
              <td>{{ name(task.employee_id) }}</td>
              <td class="description-cell">{{ task.description }}</td>
              <td>{{ numberText(task.minutes) }} phút</td>
              <td>
                <span
                  class="badge"
                  :class="
                    task.status === 'confirmed'
                      ? 'approved'
                      : task.status === 'cancelled'
                        ? 'neutral'
                        : 'draft'
                  "
                  >{{
                    {
                      confirmed: "Đã xác nhận",
                      draft: "Nháp",
                      cancelled: "Đã hủy",
                    }[task.status]
                  }}</span
                >
              </td>
              <td v-if="admin">
                <div
                  v-if="task.id && task.status !== 'cancelled'"
                  class="actions"
                >
                  <button
                    v-if="task.status === 'draft'"
                    class="button small"
                    @click="status(task.id, 'confirmed')"
                  >
                    <Check :size="14" />Xác nhận</button
                  ><button
                    class="button small subtle danger"
                    @click="status(task.id, 'cancelled')"
                  >
                    Hủy
                  </button>
                </div>
                <span v-else class="muted">{{
                  task.id ? "—" : "Nguồn Python"
                }}</span>
              </td>
            </tr>
          </tbody>
        </table>
        <div v-if="!filtered.length" class="empty-state">
          <Clock3 :size="32" />
          <h3>Chưa có công việc ngoài giờ</h3>
          <p>Nhập nội dung và thời lượng để người quản lý xác nhận.</p>
        </div>
      </div>
    </div>
    <div class="panel">
      <div class="panel-toolbar">
        <div>
          <h2>Thống kê OT · {{ state.year }}</h2>
          <p class="muted small-text">
            OT ca được tính từ lịch; OT ngoài giờ chỉ gồm công việc đã xác nhận.
          </p>
        </div>
      </div>
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>Nhân sự</th>
              <th>OT từ ca (phút)</th>
              <th>OT ngoài giờ (phút)</th>
              <th>Tổng OT (phút)</th>
              <th>Tổng OT (giờ)</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in stats" :key="row.employee_id">
              <td>{{ row.name }}</td>
              <td>{{ numberText(row.shift_ot_minutes) }}</td>
              <td>{{ numberText(row.task_ot_minutes) }}</td>
              <td>
                <strong>{{
                  numberText(row.shift_ot_minutes + row.task_ot_minutes)
                }}</strong>
              </td>
              <td>
                {{
                  numberText((row.shift_ot_minutes + row.task_ot_minutes) / 60)
                }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
    <Modal
      v-if="dialog"
      title="Nhập công việc ngoài giờ"
      @close="dialog = false"
      ><form @submit.prevent="save">
        <div class="form-grid">
          <label
            >Nhân sự<select
              v-model.number="form.employee_id"
              required
              :disabled="!admin"
            >
              <option
                v-for="p in people.filter((p) => p.role === 'SHIFT')"
                :key="p.id"
                :value="p.id"
              >
                {{ p.name }}
              </option>
            </select></label
          ><label
            >Ngày thực hiện<input
              v-model="form.day"
              type="date"
              :min="`${state.year}-01-01`"
              :max="`${state.year}-12-31`"
              required /></label
          ><label
            >Thời lượng (phút)<input
              v-model.number="form.minutes"
              type="number"
              min="1"
              max="100000"
              required
          /></label>
        </div>
        <label
          >Nội dung công việc<textarea
            v-model="form.description"
            rows="3"
            maxlength="1000"
            required
          />
        </label>
        <p class="form-hint">
          Lưu thành bản nháp; người quản lý xác nhận trước khi tính OT.
        </p>
        <div class="dialog-footer">
          <button class="button" type="button" @click="dialog = false">
            Hủy</button
          ><button class="button primary" :disabled="busy">
            Lưu công việc
          </button>
        </div>
      </form></Modal
    >
  </section>
</template>
