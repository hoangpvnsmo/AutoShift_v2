import { computed, reactive, ref } from "vue";
import { api, setCsrf } from "./api";
import type { Job, Page, User } from "./types";

const validPages: Page[] = [
  "schedule",
  "monthly",
  "annual",
  "personnel",
  "settings",
  "overtime",
  "history",
];
const initial = location.hash.slice(1) as Page;
export const state = reactive({
  user: null as User | null,
  page: validPages.includes(initial) ? initial : ("schedule" as Page),
  years: [] as { year: number; demo: boolean }[],
  year: 2027,
  month: "2027-01",
  today: "",
  jobs: [] as Job[],
  refresh: 0,
  resultJobId: null as number | null,
  monthlyMode: "registration" as "registration" | "result" | "official",
});
export const admin = computed(() => state.user?.role === "admin");
export const toast = reactive({ message: "", error: false });
let toastTimer: ReturnType<typeof setTimeout> | undefined;
export function notify(message: string, error = false) {
  toast.message = message;
  toast.error = error;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(
    () => {
      toast.message = "";
    },
    error ? 10000 : 4500,
  );
}
export function fail(error: unknown) {
  notify(error instanceof Error ? error.message : "Có lỗi xảy ra.", true);
}
export function navigate(page: Page) {
  state.page = page;
  state.resultJobId = null;
  location.hash = page;
  window.scrollTo({ top: 0, behavior: "instant" });
}
window.addEventListener("hashchange", () => {
  const page = location.hash.slice(1) as Page;
  if (validPages.includes(page)) state.page = page;
});
export function selectYear(year: number) {
  state.year = year;
  state.month = `${year}-${state.month.slice(5)}`;
  state.resultJobId = null;
}
export function selectMonth(month: string) {
  state.month = month;
  state.year = Number(month.slice(0, 4));
  state.resultJobId = null;
}
export async function refreshJobs() {
  state.jobs = await api<Job[]>("/jobs");
}
export function showResult(job: Job) {
  window.scrollTo({ top: 0, behavior: "instant" });
  state.year = job.year;
  if (job.month) state.month = job.month;
  else if (!state.month.startsWith(String(job.year)))
    state.month = `${job.year}-01`;
  state.resultJobId = job.id;
  if (job.workflow === "repair" || job.workflow === "tet_repair") {
    state.page = "monthly";
    state.monthlyMode = "result";
    location.hash = "monthly";
  } else {
    state.page = "annual";
    location.hash = "annual";
  }
}
window.addEventListener("autoshift:session-expired", () => {
  state.user = null;
  state.jobs = [];
  setCsrf("");
  notify("Phiên làm việc đã hết hạn. Vui lòng đăng nhập lại.", true);
});
export async function loadBootstrap() {
  const data = await api<{
    years: { year: number; demo: boolean }[];
    user: User;
    today: string;
  }>("/bootstrap");
  state.user = data.user;
  state.years = data.years;
  state.today = data.today;
  const currentYear = Number(data.today.slice(0, 4));
  const year = data.years.some((y) => y.year === currentYear)
    ? currentYear
    : data.years[0]?.year || currentYear;
  state.year = year;
  state.month = year === currentYear ? data.today.slice(0, 7) : `${year}-01`;
  await refreshJobs();
}
export const workflowNames: Record<string, string> = {
  annual: "Lập kế hoạch năm",
  year_balance: "Cân bằng năm",
  replan: "Lập lại kế hoạch năm",
  repair: "Repair tháng",
  tet_repair: "Repair lõi lễ",
};
export const statuses: Record<string, string> = {
  planned: "Lịch năm",
  draft: "Bản nháp",
  published: "Công bố tạm",
  approved: "Đã chốt",
  reopened: "Đã mở lại",
  executing: "Đang thực hiện",
  completed: "Hoàn tất",
  queued: "Đang chờ",
  running: "Đang chạy",
  succeeded: "Hoàn tất",
  failed: "Thất bại",
  cancelled: "Đã dừng",
  interrupted: "Gián đoạn",
};
export const codeLabels: Record<string, string> = {
  "1": "Đêm",
  "2": "Ngày",
  "3": "Chiều",
  T: "Hành chính",
  CT: "Công tác",
  DT: "Đào tạo",
  BKD: "Bận không đi",
  OFF: "Nghỉ",
};
export function codeText(code?: string | null) {
  return !code || code === "OFF"
    ? ""
    : code === "DT"
      ? "ĐT"
      : code === "BKD"
        ? "BKĐ"
        : code;
}
export function dateText(value?: string | null) {
  return value
    ? new Intl.DateTimeFormat("vi-VN", {
        dateStyle: "short",
        timeStyle: "short",
        timeZone: "Asia/Bangkok",
      }).format(new Date(value))
    : "—";
}
export function numberText(value: number | null | undefined, digits = 2) {
  return value == null
    ? "—"
    : new Intl.NumberFormat("vi-VN", { maximumFractionDigits: digits }).format(
        value,
      );
}
