<script setup lang="ts">
import { computed } from "vue";
import { ChevronLeft, ChevronRight, CalendarDays } from "lucide-vue-next";
import { state, selectMonth } from "../state";
const props = defineProps<{ allYears?: boolean }>();
const months = computed(() => {
  const years = props.allYears
    ? state.years.map((item) => item.year).sort((a, b) => a - b)
    : [state.year];
  return years.flatMap((year) =>
    Array.from(
      { length: 12 },
      (_, index) => `${year}-${String(index + 1).padStart(2, "0")}`,
    ),
  );
});
const selectedIndex = computed(() => months.value.indexOf(state.month));
function step(delta: number) {
  const month = months.value[selectedIndex.value + delta];
  if (month) selectMonth(month);
}
</script>
<template>
  <div class="month-picker">
    <button
      class="icon-button"
      aria-label="Tháng trước"
      :disabled="selectedIndex <= 0"
      @click="step(-1)"
    >
      <ChevronLeft :size="17" />
    </button>
    <CalendarDays :size="17" class="muted" />
    <select
      aria-label="Chọn tháng và năm"
      :value="state.month"
      @change="selectMonth(($event.target as HTMLSelectElement).value)"
    >
      <option v-for="month in months" :key="month" :value="month">
        Tháng {{ month.slice(5) }} / {{ month.slice(0, 4) }}
      </option>
    </select>
    <button
      class="icon-button"
      aria-label="Tháng sau"
      :disabled="selectedIndex < 0 || selectedIndex >= months.length - 1"
      @click="step(1)"
    >
      <ChevronRight :size="17" />
    </button>
  </div>
</template>
