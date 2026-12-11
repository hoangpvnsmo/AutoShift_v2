<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { ArrowDown, ArrowUp, CirclePlus, Save, Trash2 } from "lucide-vue-next";
import { api } from "../api";
import { fail, notify, state, workflowNames } from "../state";
import type { CalendarConfig, Workflow, WorkflowConfig } from "../types";
const configs = ref<Record<Workflow, WorkflowConfig> | null>(null);
const labels = ref<Record<string, string>>({});
const workflow = ref<Workflow>("repair");
const calendar = ref<CalendarConfig | null>(null);
const goal = ref("");
const holidayDay = ref(`${state.year}-01-01`);
const holidayName = ref("");
const busy = ref(false);
const config = computed(() => configs.value?.[workflow.value]);
const available = computed(
  () =>
    config.value?.available.filter(
      (g) => !config.value?.order.includes(g.id),
    ) || [],
);
async function load() {
  try {
    const [a, b] = await Promise.all([
      api<{
        workflows: Record<Workflow, WorkflowConfig>;
        labels: Record<string, string>;
      }>("/config"),
      api<CalendarConfig>(`/years/${state.year}/calendar`),
    ]);
    configs.value = a.workflows;
    labels.value = a.labels;
    calendar.value = b;
  } catch (e) {
    fail(e);
  }
}
watch(() => state.year, load, { immediate: true });
function move(index: number, delta: number) {
  const order = config.value?.order;
  if (!order || index + delta < 0 || index + delta >= order.length) return;
  [order[index], order[index + delta]] = [order[index + delta]!, order[index]!];
}
function addGoal() {
  if (goal.value && config.value) {
    config.value.order.push(goal.value);
    goal.value = "";
  }
}
async function saveConfig() {
  if (!config.value) return;
  busy.value = true;
  try {
    await api(`/config/${workflow.value}`, "PUT", {
      parameters: config.value.parameters,
      order: config.value.order,
    });
    notify(
      "Đã lưu cấu hình. Áp dụng cho các lần chạy tiếp theo; settings.py được giữ nguyên.",
    );
  } catch (e) {
    fail(e);
  } finally {
    busy.value = false;
  }
}
function addHoliday() {
  if (!calendar.value || !holidayDay.value || !holidayName.value.trim()) return;
  if (calendar.value.holidays.some((h) => h.day === holidayDay.value)) {
    notify("Ngày lễ đã có trong danh sách.", true);
    return;
  }
  calendar.value.holidays.push({
    day: holidayDay.value,
    name: holidayName.value.trim(),
  });
  calendar.value.holidays.sort((a, b) => a.day.localeCompare(b.day));
  holidayName.value = "";
}
function removeHoliday(day: string) {
  if (!calendar.value) return;
  calendar.value.holidays = calendar.value.holidays.filter(
    (h) => h.day !== day,
  );
  calendar.value.core_days = calendar.value.core_days.filter((d) => d !== day);
}
async function saveCalendar() {
  if (!calendar.value) return;
  busy.value = true;
  try {
    await api(`/years/${state.year}/calendar`, "PUT", {
      holidays: calendar.value.holidays,
      core_days: calendar.value.core_days,
      rules: Object.fromEntries(
        [
          "max_consecutive_nights",
          "max_consecutive_shift_days",
          "min_rest_hours",
        ].map((k) => [k, calendar.value!.rules[k]]),
      ),
    });
    state.refresh++;
    notify("Đã lưu ngày lễ, ngày lõi và quy tắc.");
  } catch (e) {
    fail(e);
  } finally {
    busy.value = false;
  }
}
</script>
<template>
  <section class="page">
    <div class="panel">
      <div class="panel-toolbar">
        <h2>Chức năng</h2>
        <select v-model="workflow" aria-label="Chọn cấu hình chức năng">
          <option v-for="(_, key) in configs" :key="key" :value="key">
            {{ workflowNames[key] }}
          </option></select
        ><button
          class="button primary push-right"
          :disabled="busy || !config"
          @click="saveConfig"
        >
          <Save :size="16" />Lưu cấu hình
        </button>
      </div>
      <div v-if="config" class="settings-columns">
        <div>
          <h3>Thứ tự mục tiêu</h3>
          <p class="form-hint">
            Mục tiêu phía trên được ưu tiên trước. Backend kiểm tra tính tương
            thích trước khi chạy.
          </p>
          <ol class="objective-list">
            <li v-for="(name, index) in config.order" :key="name">
              <span class="objective-index">{{ index + 1 }}</span>
              <div>
                <strong>{{
                  config.available.find((g) => g.id === name)?.name || name
                }}</strong
                ><span class="muted small-text">{{ name }}</span>
              </div>
              <div class="actions push-right">
                <button
                  class="icon-button"
                  :disabled="index === 0"
                  aria-label="Tăng ưu tiên"
                  @click="move(index, -1)"
                >
                  <ArrowUp :size="15" /></button
                ><button
                  class="icon-button"
                  :disabled="index === config.order.length - 1"
                  aria-label="Giảm ưu tiên"
                  @click="move(index, 1)"
                >
                  <ArrowDown :size="15" /></button
                ><button
                  class="icon-button"
                  aria-label="Bỏ mục tiêu"
                  @click="config.order.splice(index, 1)"
                >
                  <Trash2 :size="15" />
                </button>
              </div>
            </li>
          </ol>
          <div class="toolbar">
            <select v-model="goal" aria-label="Mục tiêu cần thêm">
              <option value="">Chọn mục tiêu có sẵn…</option>
              <option v-for="item in available" :key="item.id" :value="item.id">
                {{ item.name }}
              </option></select
            ><button class="button" :disabled="!goal" @click="addGoal">
              <CirclePlus :size="15" />Thêm
            </button>
          </div>
        </div>
        <div>
          <h3>Thông số chạy</h3>
          <div class="form-grid parameters-grid">
            <label
              v-for="(value, key) in config.parameters"
              :key="key"
              :class="{ 'checkbox-line': typeof value === 'boolean' }"
              ><template v-if="typeof value === 'boolean'"
                ><input v-model="config.parameters[key]" type="checkbox" />{{
                  labels[key] || key
                }}</template
              ><template v-else
                >{{ labels[key] || key
                }}<input
                  v-model.number="config.parameters[key]"
                  type="number"
                  :min="config.limits[key]?.[0]"
                  :max="config.limits[key]?.[1]"
                  :step="
                    ['workers', 'extra_changes'].includes(String(key))
                      ? 1
                      : 'any'
                  " /></template
            ></label>
          </div>
          <p class="form-hint">
            Thời gian tính bằng giây. Thay đổi tại đây không sửa cấu hình của
            các runner Python độc lập.
          </p>
        </div>
      </div>
    </div>
    <div class="panel">
      <div class="panel-toolbar">
        <div>
          <h2>Ngày lễ & ngày lõi · {{ state.year }}</h2>
          <p class="muted small-text">
            Đánh dấu ngày lõi để dùng Repair lõi lễ. Mỗi ngày chỉ thuộc một nhóm
            lễ.
          </p>
        </div>
        <button
          class="button primary push-right"
          :disabled="busy || !calendar"
          @click="saveCalendar"
        >
          <Save :size="16" />Lưu lễ & quy tắc
        </button>
      </div>
      <div class="settings-columns">
        <div>
          <form class="toolbar" @submit.prevent="addHoliday">
            <input
              v-model="holidayDay"
              type="date"
              :min="`${state.year}-01-01`"
              :max="`${state.year}-12-31`"
              aria-label="Ngày lễ"
              required
            /><input
              v-model="holidayName"
              placeholder="Tên / nhóm lễ"
              aria-label="Tên nhóm lễ"
              required
            /><button class="button"><CirclePlus :size="15" />Thêm</button>
          </form>
          <div class="table-scroll holiday-table">
            <table class="data-table">
              <thead>
                <tr>
                  <th>Ngày</th>
                  <th>Nhóm lễ</th>
                  <th>Ngày lõi</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="holiday in calendar?.holidays" :key="holiday.day">
                  <td>{{ holiday.day }}</td>
                  <td>
                    <input
                      v-model="holiday.name"
                      :aria-label="`Tên lễ ${holiday.day}`"
                    />
                  </td>
                  <td>
                    <input
                      v-if="calendar"
                      v-model="calendar.core_days"
                      type="checkbox"
                      :value="holiday.day"
                      :aria-label="`Ngày lõi ${holiday.day}`"
                    />
                  </td>
                  <td>
                    <button
                      class="icon-button"
                      :aria-label="`Bỏ ngày lễ ${holiday.day}`"
                      @click="removeHoliday(holiday.day)"
                    >
                      <Trash2 :size="15" />
                    </button>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
        <div v-if="calendar">
          <h3>Quy tắc chuỗi ca & nghỉ</h3>
          <label
            >Số đêm liên tiếp tối đa<input
              v-model.number="calendar.rules.max_consecutive_nights"
              type="number"
              min="1"
              max="31" /></label
          ><label
            >Số ngày đi ca liên tiếp tối đa<input
              v-model.number="calendar.rules.max_consecutive_shift_days"
              type="number"
              min="1"
              max="31" /></label
          ><label
            >Nghỉ tối thiểu giữa ca (giờ)<input
              v-model.number="calendar.rules.min_rest_hours"
              type="number"
              min="8"
              max="24"
          /></label>
          <p class="form-hint">
            Backend từ chối nếu thay đổi quy tắc làm lịch đang dùng mất hợp lệ.
            Giờ ca, định biên và lịch sử biên của dữ liệu thật lấy từ CSDL đầu
            vào Python.
          </p>
        </div>
      </div>
    </div>
  </section>
</template>
