<script setup lang="ts">
import { numberText } from "../state";
import type { Statistics } from "../types";
defineProps<{ rows: Statistics[]; compact?: boolean }>();
</script>
<template>
  <div class="table-scroll">
    <table class="data-table statistics-table">
      <thead>
        <tr>
          <th>Nhân sự</th>
          <th>Công cơ bản</th>
          <th>Đêm</th>
          <th>Ngày</th>
          <th>Chiều</th>
          <th>Công lễ</th>
          <th>CT</th>
          <th>ĐT</th>
          <th>BKĐ</th>
          <th>OT ca <small>(phút)</small></th>
          <th>OT ngoài giờ <small>(phút)</small></th>
          <th>Tổng công Q</th>
          <th v-if="!compact">Công chuẩn</th>
          <th v-if="!compact">Lệch chuẩn</th>
          <th v-if="!compact">Lịch đã qua</th>
          <th v-if="!compact">Dự kiến còn lại</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="person in rows" :key="person.employee_id">
          <td>{{ person.name }}</td>
          <td>
            <strong>{{ person.basic_work }}</strong>
          </td>
          <td>{{ person.counts["1"] || 0 }}</td>
          <td>{{ person.counts["2"] || 0 }}</td>
          <td>{{ person.counts["3"] || 0 }}</td>
          <td class="holiday-number">{{ person.holiday_work }}</td>
          <td>{{ person.counts.CT || 0 }}</td>
          <td>{{ person.counts.DT || 0 }}</td>
          <td>{{ person.counts.BKD || 0 }}</td>
          <td>{{ numberText(person.shift_ot_minutes) }}</td>
          <td>{{ numberText(person.task_ot_minutes) }}</td>
          <td>
            <strong>{{ numberText(person.q, 3) }}</strong>
          </td>
          <td v-if="!compact">
            {{
              person.quota_complete === false
                ? "—"
                : numberText(person.standard_work)
            }}
          </td>
          <td v-if="!compact">
            {{
              person.quota_complete === false || person.standard_work == null
                ? "—"
                : numberText(person.q - person.standard_work, 3)
            }}
          </td>
          <td v-if="!compact">{{ person.past_work }}</td>
          <td v-if="!compact">{{ person.future_work }}</td>
        </tr>
      </tbody>
    </table>
    <div v-if="!rows.length" class="empty-inline">
      Chưa có lịch để tổng hợp công.
    </div>
  </div>
</template>
