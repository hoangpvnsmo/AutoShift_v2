"""Expose only supported core options. A web setting never rewrites settings.py."""

from copy import deepcopy
import inspect
import settings as cli_settings
from autoshift.workflows import objective_policy
from autoshift.solver.objective_registry import OBJECTIVES, validate_inputs

WORKFLOWS = ("annual", "year_balance", "replan", "repair", "tet_repair")
PARAMETERS = {
    "annual": {
        "month_time_limit": (1, 86400),
        "stage_time_limit": (1, 3600),
        "workers": (1, 32),
        "monthly_shift_relief": (0, 10),
        "work_band": (0, 20),
        "night_band": (0, 20),
        "year_work_band": (0, 50),
        "year_night_band": (0, 50),
    },
    "year_balance": {
        "time_limit": (1, 86400),
        "stage_seconds": (1, 3600),
        "seed_seconds": (0, 3600),
        "workers": (1, 32),
        "annual_band": (0, 50),
        "work_band": (0, 20),
        "month_night_band": (0, 20),
        "year_night_band": (0, 50),
        "allow_shift_reassignment": None,
    },
    "replan": {
        "time_limit": (1, 86400),
        "stage_seconds": (1, 3600),
        "hard_seconds": (1, 3600),
        "warm_start_seconds": (0, 3600),
        "ot_seed_seconds": (0, 3600),
        "workers": (1, 32),
        "work_band": (0, 50),
        "month_work_band": (0, 20),
        "month_night_band": (0, 20),
        "year_night_band": (0, 50),
    },
    "repair": {
        "time_limit": (1, 86400),
        "stage_seconds": (1, 3600),
        "hard_seconds": (1, 3600),
        "workers": (1, 32),
        "extra_changes": (0, 2),
        "work_band": (0, 20),
        "night_band": (0, 20),
        "preserve_work_budget": None,
    },
    "tet_repair": {
        "time_limit": (1, 86400),
        "stage_seconds": (1, 3600),
        "hard_seconds": (1, 3600),
        "workers": (1, 32),
        "work_band": (0, 20),
        "night_band": (0, 20),
        "preserve_work_budget": None,
    },
}
LABELS = {
    "month_time_limit": "Giới hạn mỗi tháng (giây)",
    "time_limit": "Tổng thời gian (giây)",
    "stage_time_limit": "Mỗi bước tối ưu (giây)",
    "stage_seconds": "Mỗi bước tối ưu (giây)",
    "hard_seconds": "Tìm lịch hợp lệ (giây)",
    "workers": "Số luồng giải",
    "monthly_shift_relief": "Giảm công kế hoạch mỗi tháng",
    "work_band": "Biên công",
    "night_band": "Biên ca đêm tháng",
    "year_work_band": "Biên công năm",
    "year_night_band": "Biên ca đêm năm",
    "annual_band": "Biên công năm",
    "month_night_band": "Biên ca đêm tháng",
    "month_work_band": "Biên công tháng",
    "seed_seconds": "Tạo phương án gợi ý (giây)",
    "warm_start_seconds": "Khởi tạo ấm (giây)",
    "ot_seed_seconds": "Gợi ý OT (giây)",
    "extra_changes": "Số ô bổ sung (0–2)",
    "preserve_work_budget": "Giữ ngân sách công",
    "allow_shift_reassignment": "Cho phép đổi loại ca",
}
GOAL_LABELS = {
    "HOLIDAY_FAIR": "Cân công lễ",
    "NIGHT_YEAR": "Cân đêm năm",
    "NIGHT_MONTH": "Cân đêm tháng",
    "WORK_YEAR": "Cân công năm",
    "WORK_MONTH": "Cân công tháng",
    "O01": "Giảm công vượt chuẩn",
    "OT_PLAN_EXCESS": "Giảm vượt công kế hoạch",
    "EXCESS": "Giảm vượt OT năm",
    "ADMIN_USE": "Giảm hỗ trợ hành chính",
    "ADMIN_FAIR": "Cân hỗ trợ hành chính",
    "STABILITY": "Hạn chế thay đổi lịch",
    "HOLIDAY_KEEP": "Giữ lịch lễ",
    "ANNOUNCED_KEEP": "Giữ ngày đã công bố",
    "TET_CORE_FAIR": "Cân ngày lõi lễ",
    "MIX_YEAR": "Cân ca ngày/chiều năm",
    "MIX_MONTH": "Cân ca ngày/chiều tháng",
    "REST_ISOLATED": "Giảm ngày nghỉ lẻ",
    "REST_WEEKEND": "Ưu tiên nghỉ cuối tuần",
    "ROTATION": "Luân phiên loại ca",
    "PREFERENCES": "Đáp ứng nguyện vọng",
    "WEEKEND_FAIR": "Cân trực cuối tuần",
}


def defaults(workflow):
    raw = deepcopy(getattr(cli_settings, workflow.upper()))
    return {
        "parameters": {
            k: raw.get(k, True if v is None else (40 if k == "hard_seconds" else v[0]))
            for k, v in PARAMETERS[workflow].items()
        },
        "order": list(getattr(objective_policy, workflow.upper() + "_ORDER")),
    }


def validate_config(workflow, payload):
    if workflow not in WORKFLOWS:
        raise ValueError("Chức năng không được hỗ trợ.")
    if set(payload) != {"parameters", "order"} or not isinstance(
        payload["parameters"], dict
    ):
        raise ValueError("Cấu hình cần parameters và order.")
    if set(payload["parameters"]) != set(PARAMETERS[workflow]):
        raise ValueError("Danh sách thông số không đúng với chức năng.")
    for key, value in payload["parameters"].items():
        limits = PARAMETERS[workflow][key]
        if limits is None:
            if type(value) is not bool:
                raise ValueError(f"{key} phải là bật/tắt.")
        elif type(value) not in (int, float) or not limits[0] <= value <= limits[1]:
            raise ValueError(f"{key} phải nằm trong {limits}.")
        elif key in ("workers", "extra_changes") and type(value) is not int:
            raise ValueError(f"{key} phải là số nguyên.")
    if not isinstance(payload["order"], list) or not payload["order"]:
        raise ValueError("Cần ít nhất một mục tiêu.")
    validate_inputs(
        payload["order"],
        reference=workflow != "annual",
        planning=workflow == "annual",
        annual_ot=workflow in ("year_balance", "replan"),
        tet_core=workflow == "tet_repair",
        year_scope=workflow not in ("repair", "tet_repair"),
    )
    return payload


def available_goals(workflow):
    result = []
    for name, item in OBJECTIVES.items():
        try:
            trial = defaults(workflow)
            trial["order"] = [name]
            validate_config(workflow, trial)
        except ValueError:
            continue
        result.append(
            {
                "id": name,
                "name": GOAL_LABELS.get(name, name),
                "description": item.description,
            }
        )
    return result
