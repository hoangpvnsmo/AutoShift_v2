<script setup lang="ts">
import { computed, reactive, ref, watch } from "vue";
import {
  CirclePlus,
  Clock3,
  Pencil,
  Search,
  ShieldCheck,
  Star,
  Trash2,
  UserRoundPlus,
} from "lucide-vue-next";
import { api } from "../api";
import { admin, fail, notify, state } from "../state";
import type { Person, PersonnelData } from "../types";
import Modal from "../components/Modal.vue";
import MonthPicker from "../components/MonthPicker.vue";
const data = ref<PersonnelData | null>(null);
const search = ref("");
const filter = ref("all");
const dialog = ref<"person" | "account" | null>(null);
const busy = ref(false);
const form = reactive({
  employee_id: 1,
  name: "",
  role: "SHIFT",
  leader: false,
  can_night: true,
  can_morning: true,
  can_afternoon: true,
  admin_support: false,
  admin_holiday_support: false,
  effective_from: `${state.month}-01`,
});
const account = reactive({
  username: "",
  password: "",
  name: "",
  role: "employee",
  employee_id: null as number | null,
});
async function load() {
  try {
    data.value = await api<PersonnelData>(
      `/years/${state.year}/personnel?month=${state.month}`,
    );
  } catch (e) {
    fail(e);
  }
}
watch(() => [state.year, state.month, state.refresh], load, {
  immediate: true,
});
const people = computed(
  () =>
    data.value?.people
      .filter(
        (p) =>
          (filter.value === "all" || p.role === filter.value) &&
          `${p.id} ${p.name}`
            .toLocaleLowerCase("vi")
            .includes(search.value.toLocaleLowerCase("vi")),
      )
      .sort((a, b) => a.id - b.id) || [],
);
function edit(person?: Person) {
  const nextId =
    Math.max(
      0,
      ...(data.value?.people.map((p) => p.id) || []),
      ...(data.value?.pending.map((p) => p.person.employee_id) || []),
    ) + 1;
  Object.assign(form, {
    employee_id: person?.id || nextId,
    name: person?.name || "",
    role: person?.role || "SHIFT",
    leader: !!person?.leader,
    can_night: person ? !!person.can_night : true,
    can_morning: person ? !!person.can_morning : true,
    can_afternoon: person ? !!person.can_afternoon : true,
    admin_support: !!person?.admin_support,
    admin_holiday_support: !!person?.admin_holiday_support,
    effective_from: `${state.month}-01`,
  });
  dialog.value = "person";
}
async function savePerson() {
  busy.value = true;
  try {
    await api(`/years/${state.year}/personnel`, "POST", form);
    dialog.value = null;
    state.refresh++;
    notify(
      "Đã lưu thay đổi nhân sự. Dùng “Lập lại kế hoạch năm” để áp dụng vào lịch đã có.",
    );
  } catch (e) {
    fail(e);
  } finally {
    busy.value = false;
  }
}
async function remove(id: number) {
  try {
    await api(`/personnel-changes/${id}`, "DELETE");
    state.refresh++;
    notify("Đã hủy thay đổi chờ áp dụng.");
  } catch (e) {
    fail(e);
  }
}
async function createAccount() {
  busy.value = true;
  try {
    await api("/accounts", "POST", account);
    dialog.value = null;
    account.password = "";
    await load();
    notify("Đã tạo tài khoản. Nhân viên chỉ được đăng ký cho ID đã liên kết.");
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
        <MonthPicker />
        <div class="search-field">
          <Search :size="16" /><input
            v-model="search"
            placeholder="Tìm ID, họ tên…"
            aria-label="Tìm nhân sự"
          />
        </div>
        <select v-model="filter" aria-label="Lọc vai trò">
          <option value="all">Tất cả vai trò</option>
          <option value="SHIFT">Đi ca</option>
          <option value="ADMIN">Hành chính</option>
          <option value="INACTIVE">Ngừng tham gia</option></select
        ><span class="muted push-right">{{ people.length }} nhân sự</span>
        <div v-if="admin" class="actions">
          <button class="button" @click="dialog = 'account'">
            <ShieldCheck :size="16" />Tạo tài khoản
          </button>
          <button class="button primary" @click="edit()">
            <UserRoundPlus :size="16" />Thêm nhân sự
          </button>
        </div>
      </div>
      <div class="table-scroll">
        <table class="data-table personnel-table">
          <thead>
            <tr>
              <th>ID</th>
              <th>Nhân sự</th>
              <th>Vai trò</th>
              <th>Phụ trách</th>
              <th>Ca đêm</th>
              <th>Ca ngày</th>
              <th>Ca chiều</th>
              <th>Hỗ trợ thường</th>
              <th>Hỗ trợ lễ</th>
              <th>Hiệu lực từ</th>
              <th v-if="admin"></th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="person in people" :key="person.id">
              <td>{{ person.id }}</td>
              <td>
                <strong>{{ person.name }}</strong>
              </td>
              <td>
                <span
                  class="badge"
                  :class="person.role === 'SHIFT' ? 'planned' : 'neutral'"
                  >{{
                    {
                      SHIFT: "Đi ca",
                      ADMIN: "Hành chính",
                      INACTIVE: "Ngừng tham gia",
                    }[person.role]
                  }}</span
                >
              </td>
              <td>
                <Star
                  v-if="person.leader"
                  :size="15"
                  class="leader-star"
                  fill="currentColor"
                /><span v-else class="muted">—</span>
              </td>
              <td>
                <span :class="person.can_night ? 'permission-yes' : 'muted'">{{
                  person.can_night ? "Có" : "—"
                }}</span>
              </td>
              <td>
                <span
                  :class="person.can_morning ? 'permission-yes' : 'muted'"
                  >{{ person.can_morning ? "Có" : "—" }}</span
                >
              </td>
              <td>
                <span
                  :class="person.can_afternoon ? 'permission-yes' : 'muted'"
                  >{{ person.can_afternoon ? "Có" : "—" }}</span
                >
              </td>
              <td>{{ person.admin_support ? "Có" : "—" }}</td>
              <td>{{ person.admin_holiday_support ? "Có" : "—" }}</td>
              <td>{{ person.starts_on || "—" }}</td>
              <td v-if="admin">
                <button
                  class="icon-button"
                  :aria-label="`Sửa ${person.name}`"
                  @click="edit(person)"
                >
                  <Pencil :size="15" />
                </button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <footer class="panel-footer">
        Chuyển vai trò hoặc ngừng đi ca được ghi theo ngày hiệu lực. Lịch cũ
        không bị xóa theo nhân sự.
      </footer>
    </div>
    <div v-if="data?.pending.length" class="panel">
      <div class="panel-toolbar">
        <Clock3 :size="17" />
        <h2>Thay đổi chờ lập lại kế hoạch</h2>
        <span class="badge draft">{{ data.pending.length }}</span>
      </div>
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>Nhân sự</th>
              <th>Vai trò mới</th>
              <th>Ngày hiệu lực</th>
              <th>Trạng thái</th>
              <th v-if="admin"></th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="change in data.pending" :key="change.id">
              <td>
                {{ change.person.name }} · #{{ change.person.employee_id }}
              </td>
              <td>{{ change.person.role }}</td>
              <td>{{ change.effective_from }}</td>
              <td>Chờ Replan</td>
              <td v-if="admin">
                <button
                  class="button small danger subtle"
                  @click="remove(change.id)"
                >
                  Hủy thay đổi
                </button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
    <div v-if="admin && data?.accounts.length" class="panel">
      <div class="panel-toolbar"><h2>Tài khoản ứng dụng</h2></div>
      <div class="table-scroll">
        <table class="data-table">
          <thead>
            <tr>
              <th>Tên đăng nhập</th>
              <th>Họ tên</th>
              <th>Quyền ứng dụng</th>
              <th>ID nhân sự</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="user in data.accounts" :key="user.id">
              <td>{{ user.username }}</td>
              <td>{{ user.name }}</td>
              <td>
                {{
                  {
                    admin: "Quản lý",
                    employee: "Nhân viên",
                    viewer: "Chỉ xem",
                  }[user.role]
                }}
              </td>
              <td>{{ user.employee_id || "—" }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
    <Modal
      v-if="dialog === 'person'"
      :title="`${data?.people.some((p) => p.id === form.employee_id) ? 'Cập nhật' : 'Thêm'} nhân sự`"
      @close="dialog = null"
      ><form @submit.prevent="savePerson">
        <div class="form-grid">
          <label
            >ID nhân sự<input
              v-model.number="form.employee_id"
              type="number"
              min="1"
              required /></label
          ><label
            >Họ và tên<input
              v-model="form.name"
              required
              maxlength="120" /></label
          ><label
            >Vai trò<select v-model="form.role">
              <option value="SHIFT">Nhân sự đi ca</option>
              <option value="ADMIN">Hành chính</option>
              <option value="INACTIVE">Ngừng tham gia</option>
            </select></label
          ><label
            >Hiệu lực từ<input
              v-model="form.effective_from"
              type="date"
              required
            /><span class="form-hint"
              >Đầu tháng; lõi chưa chia công chuẩn khi chuyển vai trò giữa
              tháng.</span
            ></label
          >
        </div>
        <div v-if="form.role !== 'INACTIVE'" class="permission-grid">
          <label class="checkbox-line"
            ><input v-model="form.leader" type="checkbox" />Người phụ
            trách</label
          ><label class="checkbox-line"
            ><input v-model="form.can_night" type="checkbox" />Đi ca đêm</label
          ><label class="checkbox-line"
            ><input v-model="form.can_morning" type="checkbox" />Đi ca
            ngày</label
          ><label class="checkbox-line"
            ><input v-model="form.can_afternoon" type="checkbox" />Đi ca
            chiều</label
          ><label v-if="form.role === 'ADMIN'" class="checkbox-line"
            ><input v-model="form.admin_support" type="checkbox" />Hỗ trợ ngày
            thường</label
          ><label v-if="form.role === 'ADMIN'" class="checkbox-line"
            ><input v-model="form.admin_holiday_support" type="checkbox" />Hỗ
            trợ ngày lễ</label
          >
        </div>
        <div class="inline-note">
          Quyền hỗ trợ lễ độc lập với hỗ trợ ngày thường. Thay đổi có lịch nền
          sẽ chờ Replan, không tự sửa lịch anh em đang dùng.
        </div>
        <div class="dialog-footer">
          <button type="button" class="button" @click="dialog = null">
            Hủy</button
          ><button class="button primary" :disabled="busy">Lưu thay đổi</button>
        </div>
      </form></Modal
    >
    <Modal
      v-if="dialog === 'account'"
      title="Tạo tài khoản ứng dụng"
      @close="dialog = null"
      ><form @submit.prevent="createAccount">
        <div class="form-grid">
          <label
            >Tên đăng nhập<input
              v-model="account.username"
              required
              autocomplete="off"
              pattern="[a-zA-Z0-9_.-]+" /></label
          ><label>Họ tên<input v-model="account.name" required /></label
          ><label
            >Quyền ứng dụng<select v-model="account.role">
              <option value="employee">Nhân viên</option>
              <option value="viewer">Chỉ xem</option>
              <option value="admin">Quản lý</option>
            </select></label
          ><label
            >ID nhân sự<select
              v-model="account.employee_id"
              :required="account.role === 'employee'"
            >
              <option :value="null">Không liên kết</option>
              <option v-for="p in data?.people" :key="p.id" :value="p.id">
                {{ p.id }} · {{ p.name }}
              </option>
            </select></label
          >
        </div>
        <label
          >Mật khẩu<input
            v-model="account.password"
            type="password"
            minlength="10"
            required
            autocomplete="new-password"
          /><span class="form-hint"
            >Ít nhất 10 ký tự. Quyền ứng dụng tách biệt với vai trò
            SHIFT/ADMIN.</span
          ></label
        >
        <div class="dialog-footer">
          <button class="button primary" :disabled="busy">Tạo tài khoản</button>
        </div>
      </form></Modal
    >
  </section>
</template>
