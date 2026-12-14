"""Mô-đun [4] — Định tuyến 5 model Gemini, cắt khối `SKILL.md` & bật thị giác kệ ảnh (`harness/agent/router.py`)."""
from __future__ import annotations

import re
from typing import Any, Mapping

from harness.runtime.types import ModelRoute, Snapshot, StepContext

# 5 model chat được phép (xem harness/runtime/config/models_allowed.json)
MODEL_CHEAP = "gemini-2.5-flash-lite"
MODEL_READER = "gemini-3.1-flash-lite"
MODEL_CASHIER = "gemini-3.1-flash-lite"
MODEL_RECOVERY = "gemini-3.8-flash"

_SHELF_MIN_IMAGES = 3


def _text_of(ref: Mapping[str, Any]) -> str:
    return f"{ref.get('name') or ''} {ref.get('region') or ''}".casefold()


def _has(refs: list[Mapping[str, Any]], pattern: str, roles: tuple[str, ...] = ()) -> bool:
    rx = re.compile(pattern, re.IGNORECASE)
    for ref in refs:
        if roles and str(ref.get("role") or "") not in roles:
            continue
        if rx.search(_text_of(ref)):
            return True
    return False


def select_model(snapshot: Snapshot, ctx: StepContext) -> ModelRoute:
    """Chọn model Gemini, khối `SKILL.md` (`context_id`) và cờ thị giác `use_visual_decision`.

    Định tuyến thuần theo dấu hiệu WAI-ARIA trên trang hiện tại (KHÔNG theo `screen_index`/`step_index`),
    nên vẫn đúng khi thứ tự phòng bị đảo giữa các đề:
      - Kệ nhiều ảnh (`role="img"` ≥ 3) ⇒ bật `gemini-decision-1` qua `use_visual_decision=True`.
      - Quầy thu ngân / ô xác thực chủ thẻ / kệ ấn bản ⇒ `gemini-3.1-flash-lite`.
      - Đọc quy chế, biểu mẫu đăng nhập, bước thường ⇒ model rẻ nhất `gemini-2.5-flash-lite`.
      - Lỗi lặp ≥ 3 lần ⇒ nâng lên model gỡ tình huống (`gemini-3.8-flash`).
      - Ngân sách còn < $0,08 ⇒ hạ mọi bước về model rẻ nhất để chạy trọn 4 phòng.
    """
    ctx_map: Mapping[str, Any] = ctx if isinstance(ctx, Mapping) else {}
    refs = [r for r in (snapshot.get("refs") or []) if isinstance(r, Mapping)]
    images = [r for r in refs if str(r.get("role") or "") == "img"]
    failures = int(ctx_map.get("consecutive_failures") or 0)
    upgrade_requested = bool(ctx_map.get("weak_requested_upgrade"))
    has_alert = bool(snapshot.get("alerts"))

    budget_left = float(ctx_map.get("budget_remaining_usd") or 1.0)
    is_shelf = len(images) >= _SHELF_MIN_IMAGES
    is_otp = any(str(r.get("autocomplete") or "") == "one-time-code" for r in refs) or _has(
        refs, r"mã otp|xác thực chủ thẻ|mã xác thực", ("textbox",)
    )
    is_cashier = _has(
        refs,
        r"thanh toán cọc|mã tem|sổ giao dịch|khay ví|máy thu ngân|tài khoản nhận cọc|số tiền cọc|nguồn ví|cam kết",
    )
    is_policy = _has(refs, r"quy chế|hồ sơ|bao gói|ngăn tủ|khí áp|trạm điều khiển")
    is_archive = is_shelf or _has(refs, r"hộp khoá đồng|hộp khóa đồng|ngăn thẻ|tờ dặn|bánh số")
    is_lobby = any(str(r.get("input_type") or "") == "password" for r in refs) or _has(
        refs, r"trạm kiểm thẻ|mã thành viên|mật khẩu|phiếu hẹn"
    )

    if is_otp or is_cashier:
        model, effort, context_id = MODEL_CASHIER, "low", "thu_ngan"
        subgoal = "điền biểu mẫu cọc từ dữ kiện đã xác thực, đối soát Sổ rồi bàn giao ô xác thực"
    elif is_shelf or is_archive:
        model, effort, context_id = MODEL_READER, "low", "muc_luc"
        subgoal = "đọc mô tả yêu cầu, dùng công cụ thị giác cho kệ ảnh, mở Hộp khoá đồng"
    elif is_policy:
        model, effort, context_id = MODEL_CHEAP, "low", "khi_ap"
        subgoal = "đọc hồ sơ và quy chế của phiên hiện tại rồi thao tác cụm điều khiển"
    elif is_lobby:
        model, effort, context_id = MODEL_CHEAP, "low", "tien_sanh"
        subgoal = "xác thực thẻ thành viên bằng nhãn ngữ nghĩa của biểu mẫu"
    else:
        model, effort, context_id = MODEL_CHEAP, "low", None
        subgoal = "quan sát trang và chọn hành động an toàn nhất"

    if failures >= 3:
        model, effort = MODEL_RECOVERY, "medium"
        subgoal = "thử lại sau lỗi lặp: đọc lại trang rồi đổi cách thao tác"
    elif upgrade_requested and model == MODEL_CHEAP:
        model, effort = MODEL_READER, "medium"
    if has_alert and model == MODEL_CHEAP and not is_policy:
        model, effort = MODEL_READER, "low"
    # Giữ đủ ngân sách cho 4 phòng: khi còn ít tiền thì hạ về model rẻ nhất
    if budget_left < 0.08 and model != MODEL_CHEAP:
        model, effort = MODEL_CHEAP, "low"
        subgoal = "ngân sách còn ít — ưu tiên model rẻ, thao tác chắc chắn"

    return {
        "model": model,
        "reasoning_effort": effort,
        "max_output_tokens": 1600 if effort == "low" else 2000,
        "temperature": 0.0,
        "send_image": False,
        "use_visual_decision": bool(is_shelf),
        "context_id": context_id,
        "subgoal": subgoal,
        "reason": (
            f"shelf={is_shelf} otp={is_otp} cashier={is_cashier} policy={is_policy} "
            f"archive={is_archive} lobby={is_lobby} failures={failures} alert={has_alert}"
        ),
    }

