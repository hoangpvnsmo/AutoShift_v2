<script setup lang="ts">
import { computed } from "vue";
import { Star } from "lucide-vue-next";
import { codeText } from "../state";
import type { MonthView, Person } from "../types";
const props = defineProps<{
  data: MonthView;
  editable?: boolean;
  overlay?: Record<string, string | null>;
  compare?: boolean;
}>();
const emit = defineEmits<{
  cell: [person: Person, day: string, code: string | undefined];
}>();
const groups = computed(() => [
  {
    name: "NHÂN SỰ ĐI CA",
    people: props.data.employees.filter((p) => p.role === "SHIFT"),
  },
  {
    name: "HÀNH CHÍNH",
    people: props.data.employees.filter((p) => p.role === "ADMIN"),
  },
]);
const stats = computed(
  () => new Map(props.data.statistics.map((row) => [row.employee_id, row])),
);
const showStats = computed(() => props.data.kind !== "official");
function cell(person: Person, day: string) {
  const current = props.data.schedule[day]?.[person.id];
  const key = `${day}:${person.id}`;
  if (props.overlay && Object.hasOwn(props.overlay, key)) {
    const next = props.overlay[key];
    return {
      old: current,
      next,
      changed: next !== current,
      cancel: next === null,
    };
  }
  const old = props.compare ? props.data.before[day]?.[person.id] : current;
  return { old, next: current, changed: old !== current, cancel: false };
}
</script>
<template>
  <div class="schedule-scroll">
    <table
      class="schedule-table"
      aria-label="Bảng lịch trực theo nhân sự và ngày"
    >
      <thead>
        <tr>
          <th class="pin id-col" rowspan="2">ID</th>
          <th class="pin name-col" rowspan="2">
            Nhân sự
            <span class="table-subtitle"><Star :size="10" /> Phụ trách</span>
          </th>
          <th
            v-for="day in data.days"
            :key="day.date"
            :class="{ weekend: day.weekday > 4, holiday: day.holiday }"
            :title="day.holiday || day.date"
          >
            {{ day.day }}
          </th>
          <template v-if="showStats">
            <th class="total-col" rowspan="2">Công</th>
            <th rowspan="2">Đêm</th>
            <th rowspan="2">Ngày</th>
            <th rowspan="2">Chiều</th>
            <th rowspan="2">Lễ</th>
          </template>
        </tr>
        <tr>
          <th
            v-for="day in data.days"
            :key="day.date"
            :class="{ weekend: day.weekday > 4, holiday: day.holiday }"
          >
            {{ ["T2", "T3", "T4", "T5", "T6", "T7", "CN"][day.weekday] }}
          </th>
        </tr>
      </thead>
      <tbody v-for="group in groups" :key="group.name">
        <tr v-if="group.people.length" class="group-row">
          <td :colspan="data.days.length + (showStats ? 7 : 2)">
            {{ group.name }} <span>· {{ group.people.length }} người</span>
          </td>
        </tr>
        <tr
          v-for="person in group.people"
          :key="person.id"
          :class="
            person.role === 'ADMIN'
              ? 'staff-admin'
              : person.leader
                ? 'staff-leader'
                : 'staff-shift'
          "
        >
          <td class="pin id-col">{{ person.id }}</td>
          <td class="pin name-col">
            <span class="person-name"
              ><Star
                v-if="person.leader"
                :size="12"
                class="leader-star"
                fill="currentColor"
              />{{ person.name }}</span
            >
          </td>
          <td
            v-for="day in data.days"
            :key="day.date"
            :class="[
              'day-cell',
              {
                'can-edit': editable,
                weekend: day.weekday > 4 && !day.holiday,
              },
            ]"
          >
            <component
              :is="editable ? 'button' : 'div'"
              class="cell-content"
              :class="{ 'is-changed': cell(person, day.date).changed }"
              :aria-label="`${person.name}, ${day.date}, ${cell(person, day.date).changed ? 'từ ' + (cell(person, day.date).old || 'trống') + ' sang ' : ''}${cell(person, day.date).next ?? 'hủy đăng ký'}`"
              :title="editable ? 'Bấm để đăng ký' : undefined"
              @click="
                editable &&
                emit(
                  'cell',
                  person,
                  day.date,
                  data.schedule[day.date]?.[person.id],
                )
              "
            >
              <span v-if="cell(person, day.date).changed" class="old-code">{{
                codeText(cell(person, day.date).old) || "—"
              }}</span>
              <span class="new-code">{{
                cell(person, day.date).cancel
                  ? "Hủy"
                  : codeText(cell(person, day.date).next)
              }}</span>
            </component>
          </td>
          <template v-if="showStats">
            <td class="total-col">
              {{ stats.get(person.id)?.basic_work ?? "—" }}
            </td>
            <td>{{ stats.get(person.id)?.counts["1"] ?? "—" }}</td>
            <td>{{ stats.get(person.id)?.counts["2"] ?? "—" }}</td>
            <td>{{ stats.get(person.id)?.counts["3"] ?? "—" }}</td>
            <td>{{ stats.get(person.id)?.holiday_work ?? "—" }}</td>
          </template>
        </tr>
      </tbody>
    </table>
  </div>
</template>
