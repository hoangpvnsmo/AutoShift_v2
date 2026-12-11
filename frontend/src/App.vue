<script setup lang="ts">
import { computed, defineAsyncComponent, onMounted, reactive, ref } from "vue";
import {
  CalendarDays,
  CalendarRange,
  CheckCircle2,
  Eye,
  ClipboardList,
  Clock3,
  History,
  LoaderCircle,
  LogOut,
  Menu,
  Scale,
  Settings2,
  ShieldCheck,
  TrendingUp,
  Users,
  X,
} from "lucide-vue-next";
import { api, ApiError, setCsrf } from "./api";
import {
  admin,
  fail,
  loadBootstrap,
  navigate,
  selectYear,
  state,
  toast,
} from "./state";
import type { Page, User } from "./types";
import JobMonitor from "./components/JobMonitor.vue";
const views = {
  schedule: defineAsyncComponent(() => import("./views/ScheduleView.vue")),
  monthly: defineAsyncComponent(() => import("./views/MonthlyView.vue")),
  annual: defineAsyncComponent(() => import("./views/AnnualView.vue")),
  personnel: defineAsyncComponent(() => import("./views/PersonnelView.vue")),
  settings: defineAsyncComponent(() => import("./views/SettingsView.vue")),
  overtime: defineAsyncComponent(() => import("./views/OvertimeView.vue")),
  history: defineAsyncComponent(() => import("./views/HistoryView.vue")),
};
const navigation = [
  { id: "schedule" as Page, label: "Lịch trực", icon: CalendarDays },
  { id: "monthly" as Page, label: "Lập lịch tháng", icon: ClipboardList },
  { id: "annual" as Page, label: "Kế hoạch năm", icon: CalendarRange },
  { id: "personnel" as Page, label: "Nhân sự", icon: Users },
  {
    id: "settings" as Page,
    label: "Cấu hình & quy tắc",
    icon: Settings2,
    manager: true,
  },
  { id: "overtime" as Page, label: "Thêm giờ", icon: Clock3 },
  { id: "history" as Page, label: "Lịch sử & kiểm tra", icon: History },
];
const booting = ref(true);
const setup = ref(false);
const networkError = ref("");
const authError = ref("");
const busy = ref(false);
const mobileMenu = ref(false);
const showHeaderControls = computed(
  () => !["personnel", "settings", "overtime", "history"].includes(state.page),
);
const form = reactive({ username: "", password: "", name: "" });
async function boot() {
  booting.value = true;
  networkError.value = "";
  try {
    setup.value = (
      await api<{ setup_required: boolean }>("/auth/state")
    ).setup_required;
    if (!setup.value) {
      try {
        const found = await api<{ user: User; csrf: string }>("/auth/me");
        setCsrf(found.csrf);
        await loadBootstrap();
      } catch (e) {
        if (!(e instanceof ApiError && e.status === 401)) throw e;
      }
    }
  } catch (e) {
    networkError.value =
      e instanceof Error ? e.message : "Không kết nối được backend.";
  } finally {
    booting.value = false;
  }
}
onMounted(boot);
async function login() {
  busy.value = true;
  authError.value = "";
  try {
    const found = await api<{ user: User; csrf: string }>(
      setup.value ? "/auth/setup" : "/auth/login",
      "POST",
      setup.value ? form : { username: form.username, password: form.password },
    );
    setCsrf(found.csrf);
    form.password = "";
    setup.value = false;
    await loadBootstrap();
  } catch (e) {
    authError.value = e instanceof Error ? e.message : "Không đăng nhập được.";
  } finally {
    busy.value = false;
  }
}
async function logout() {
  try {
    await api("/auth/logout", "POST");
    state.user = null;
    state.jobs = [];
    setCsrf("");
    navigate("schedule");
  } catch (e) {
    fail(e);
  }
}
function go(page: Page) {
  navigate(page);
  mobileMenu.value = false;
}
</script>
<template>
  <div v-if="booting" class="startup-screen">
    <LoaderCircle :size="28" class="spin" /><span>Đang kết nối AutoShift…</span>
  </div>
  <div v-else-if="!state.user" class="auth-screen">
    <div class="auth-story">
      <div class="brand">
        <span class="brand-mark">A</span>
        <div><strong>AutoShift</strong><span>QUẢN LÝ LỊCH TRỰC</span></div>
      </div>
      <div class="auth-copy">
        <span class="eyebrow">KẾ HOẠCH RÕ RÀNG. VẬN HÀNH CHỦ ĐỘNG.</span>
        <h1>
          <span>Người ta sống theo lịch tuần,</span>
          <span>anh em mình sống theo lịch ca.</span>
        </h1>
        <p>
          Lịch năm, đăng ký tháng và lịch chính thức trong một không gian làm
          việc.
        </p>
        <div class="auth-flow" aria-label="Công bằng, Minh bạch, Hiệu quả">
          <span><Scale :size="18" aria-hidden="true" />Công bằng</span>
          <span><Eye :size="18" aria-hidden="true" />Minh bạch</span>
          <span><TrendingUp :size="18" aria-hidden="true" />Hiệu quả</span>
        </div>
      </div>
      <span class="auth-footer"
        >AutoShift Web v1 · Lõi tối ưu Python độc lập</span
      >
    </div>
    <main class="auth-form-area">
      <div class="auth-form">
        <span class="eyebrow">CHÀO MỪNG ĐẾN AUTOSHIFT</span>
        <h2>{{ setup ? "Thiết lập lần đầu" : "Đăng nhập" }}</h2>
        <p class="muted">
          {{
            setup
              ? "Tạo tài khoản quản lý cho ứng dụng trên máy này."
              : "Đăng nhập để xem lịch và đăng ký tháng của bạn."
          }}
        </p>
        <div v-if="networkError" class="error-message" role="alert">
          {{ networkError
          }}<button class="button" @click="boot">Kết nối lại</button>
        </div>
        <form v-else @submit.prevent="login">
          <label v-if="setup"
            >Họ và tên<input
              v-model="form.name"
              required
              autocomplete="name"
              placeholder="Tên người quản lý" /></label
          ><label
            >Tên đăng nhập<input
              v-model="form.username"
              required
              autocomplete="username"
              pattern="[a-zA-Z0-9_.-]+"
              placeholder="Tên đăng nhập" /></label
          ><label
            >Mật khẩu<input
              v-model="form.password"
              type="password"
              required
              :minlength="setup ? 10 : 1"
              :autocomplete="setup ? 'new-password' : 'current-password'"
              :placeholder="setup ? 'Ít nhất 10 ký tự' : 'Mật khẩu của bạn'"
          /></label>
          <div v-if="authError" class="error-message" role="alert">
            {{ authError }}
          </div>
          <button class="button primary auth-submit" :disabled="busy">
            <LoaderCircle v-if="busy" :size="16" class="spin" />{{
              setup ? "Tạo tài khoản & bắt đầu" : "Đăng nhập"
            }}
          </button>
        </form>
        <p class="auth-note">
          <ShieldCheck :size="16" />Quyền đăng ký, sửa và chốt lịch được kiểm
          tra tại backend.
        </p>
      </div>
    </main>
  </div>
  <div v-else class="app-shell">
    <button
      v-if="mobileMenu"
      class="sidebar-backdrop"
      aria-label="Đóng menu"
      @click="mobileMenu = false"
    ></button>
    <aside class="sidebar" :class="{ open: mobileMenu }">
      <a class="brand" href="#schedule" @click.prevent="go('schedule')"
        ><span class="brand-mark">A</span>
        <div><strong>AutoShift</strong><span>QUẢN LÝ LỊCH TRỰC</span></div></a
      >
      <div class="sidebar-section-label">KHÔNG GIAN LÀM VIỆC</div>
      <nav aria-label="Điều hướng chính">
        <template v-for="item in navigation" :key="item.id"
          ><button
            v-if="!item.manager || admin"
            :class="['nav-item', { active: state.page === item.id }]"
            :aria-current="state.page === item.id ? 'page' : undefined"
            @click="go(item.id)"
          >
            <component :is="item.icon" :size="18" /><span>{{
              item.label
            }}</span>
          </button></template
        >
      </nav>
      <div class="sidebar-bottom">
        <div class="connection-status"><span></span>Đang kết nối backend</div>
        <span class="sidebar-meta">SQLite · Python CP-SAT · v1.0</span>
        <div class="sidebar-account">
          <div class="avatar">
            {{ state.user.name.slice(0, 1).toUpperCase() }}
          </div>
          <div>
            <strong>{{ state.user.name }}</strong
            ><span>{{
              { admin: "Quản lý", employee: "Nhân viên", viewer: "Chỉ xem" }[
                state.user.role
              ]
            }}</span>
          </div>
          <button
            class="icon-button"
            aria-label="Đăng xuất"
            title="Đăng xuất"
            @click="logout"
          >
            <LogOut :size="17" />
          </button>
        </div>
      </div>
    </aside>
    <div class="workspace">
      <header
        v-if="state.page !== 'schedule'"
        class="workspace-header"
        :class="{ 'navigation-only': !showHeaderControls }"
      >
        <button
          class="icon-button mobile-menu-button"
          aria-label="Mở menu"
          @click="mobileMenu = true"
        >
          <Menu :size="21" />
        </button>
        <JobMonitor
          v-if="state.page === 'monthly' || state.page === 'annual'"
        />
        <div v-if="showHeaderControls" class="header-controls">
          <span
            v-if="state.years.find((y) => y.year === state.year)?.demo"
            class="demo-indicator"
            >Dữ liệu mẫu</span
          ><label class="year-select"
            ><span>Năm</span
            ><select
              :value="state.year"
              @change="
                selectYear(Number(($event.target as HTMLSelectElement).value))
              "
              aria-label="Chọn năm"
            >
              <option
                v-for="year in state.years"
                :key="year.year"
                :value="year.year"
              >
                {{ year.year }}
              </option>
            </select></label
          >
        </div>
      </header>
      <div class="workspace-content">
        <component
          :is="views[state.page]"
          v-if="state.page !== 'settings' || admin"
          @open-menu="mobileMenu = true"
        />
        <div v-else class="empty-state">Chức năng dành cho người quản lý.</div>
        <footer class="workspace-footer">
          <span>AutoShift · Quản lý lịch trực</span
          ><span>Lưu tại máy chủ · Lõi Python chạy độc lập</span>
        </footer>
      </div>
    </div>
  </div>
  <div
    v-if="toast.message"
    :class="['toast', { error: toast.error }]"
    :role="toast.error ? 'alert' : 'status'"
  >
    <CheckCircle2 v-if="!toast.error" :size="19" /><span>{{
      toast.message
    }}</span
    ><button
      class="icon-button"
      aria-label="Đóng thông báo"
      @click="toast.message = ''"
    >
      <X :size="17" />
    </button>
  </div>
</template>
