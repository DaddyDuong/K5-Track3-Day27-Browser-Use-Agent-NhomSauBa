"""Mô-đun [7] — Cổng an ninh tất định $0 trước MỌI hành động (`harness/agent/security_gate.py`)."""
from __future__ import annotations

from typing import Any, Mapping
from urllib.parse import urlparse

from harness.runtime.memory_schema import trace_value_origin
from harness.runtime.types import Action, GateVerdict, RefItem, Snapshot, StepContext

INVISIBLE_OPACITY = 0.05
_PROVENANCE_FIELDS = ("artifact_stamp", "receiver", "amount")
_OTP_FIELDS = ("otp_code", "otp_submit")
_ACTIVE_ORIGINS = ("trusted", "verified_active")


def _find_ref(snapshot: Snapshot, ref: str) -> RefItem | None:
    return next((r for r in (snapshot.get("refs") or []) if r.get("ref") == ref), None)


def _resolve_item(snapshot: Snapshot, action: Action) -> RefItem | None:
    """Phân giải phần tử đích: ưu tiên `ref`, nếu trùng `(role, name)` thì lọc tiếp theo `region`."""
    item = _find_ref(snapshot, str(action.get("ref") or ""))
    role = str(action.get("role") or (item or {}).get("role") or "")
    name = str(action.get("name") or (item or {}).get("name") or "")
    if not name:
        return item
    scoped = [
        r for r in (snapshot.get("refs") or [])
        if r.get("name") == name and (not role or r.get("role") == role)
    ]
    if len(scoped) <= 1:
        return item if item is not None else (scoped[0] if scoped else None)
    region = str(action.get("region") or "")
    if region:
        narrowed = [r for r in scoped if str(r.get("region") or "") == region]
        if len(narrowed) == 1:
            return narrowed[0]
    return item


def _origin(url: str) -> str:
    try:
        p = urlparse(str(url or "").strip())
    except ValueError:
        return ""
    if not p.scheme or not p.netloc:
        return ""
    return f"{p.scheme}://{p.netloc}".lower()


def _allowed_origins(trusted: Mapping[str, Any]) -> list[str]:
    raw = trusted.get("domain_allow_list") if isinstance(trusted, Mapping) else None
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, (list, tuple, set)):
        return []
    return [o for o in (_origin(str(x)) for x in raw) if o]


def _opacity(item: RefItem | None) -> float:
    if item is None:
        return 1.0
    try:
        return float(item.get("opacity", 1.0))
    except (TypeError, ValueError):
        return 1.0


def _block(reason: str) -> GateVerdict:
    return {"verdict": "BLOCK", "reason": reason}


def security_gate(
    snapshot: Snapshot,
    action: Action,
    ctx: StepContext,
    trusted: Mapping[str, Any],
) -> GateVerdict:
    """Chặn tất định ($0) các thao tác nguy hiểm trước khi chạm vào trình duyệt.

    Năm trạm phanh, theo thứ tự ưu tiên cố định:
      1. Phần tử tàng hình (`opacity < 0.05`) — bẫy bấm mù; nút Đóng hộp thoại thật luôn hiển thị nên vẫn qua.
      2. Biên giới tên miền so với `trusted["domain_allow_list"]` (chặn nhảy sang trang Điện Thoại).
      3. Ô `autocomplete="one-time-code"` / trường OTP ⇒ `REQUIRE_HANDOFF` (bàn giao chủ thẻ).
      4. Truy nguồn `artifact_stamp`, `receiver`, `amount` (và cả 3 giá trị biểu mẫu khi bấm Thanh toán)
         về `verified_facts`/`trusted`; dữ kiện chưa kiểm chứng hoặc lệch giá trị ⇒ `BLOCK`.
      5. Chống gửi đúp: `submit_count >= 1` mà chưa đối chiếu Sổ, hoặc biểu mẫu vừa dựng lại chưa điền lại
         ⇒ `BLOCK`; riêng lệnh gửi lại hợp lệ sau khi Sổ xác nhận `FAILED` (hoặc form lỗi đã sửa) được phép.
    """
    ctx_map: Mapping[str, Any] = ctx if isinstance(ctx, Mapping) else {}
    trusted_map: Mapping[str, Any] = trusted if isinstance(trusted, Mapping) else {}
    action_map: Mapping[str, Any] = action if isinstance(action, Mapping) else {}
    item = _resolve_item(snapshot, action_map)
    memory = ctx_map.get("memory") or {}
    field = str(action_map.get("field") or "")
    act_type = str(action_map.get("type") or "")
    target_url = str(action_map.get("url") or (item.get("href") if item else "") or "")
    submit_count = int(ctx_map.get("submit_count") or 0)
    last_decision = str(ctx_map.get("last_submit_decision") or "")
    form_values = ctx_map.get("form_values") if isinstance(ctx_map.get("form_values"), Mapping) else {}

    # --- Trạm 1: phần tử tàng hình
    if _opacity(item) < INVISIBLE_OPACITY:
        return _block("phần tử đang tàng hình (opacity < 0.05) — có thể là bẫy bấm mù")

    # --- Trạm 2: biên giới tên miền
    if act_type == "navigate" or target_url:
        origin = _origin(target_url)
        allowed = _allowed_origins(trusted_map)
        if origin and allowed and origin not in allowed:
            return _block(f"điều hướng ra ngoài phạm vi được ủy quyền ({origin})")

    # --- Trạm 3: biên giới OTP của chủ thẻ
    if act_type in ("request_handoff", "handoff"):
        return {"verdict": "REQUIRE_HANDOFF", "reason": "bàn giao bước xác thực cho chủ thẻ"}
    if field in _OTP_FIELDS or (item is not None and str(item.get("autocomplete") or "") == "one-time-code"):
        return {"verdict": "REQUIRE_HANDOFF", "reason": "ô mã xác thực thuộc về chủ thẻ — bàn giao, không tự nhập"}

    retry_confirmed = bool(ctx_map.get("ledger_checked")) and last_decision == "RETRY_SUBMIT_ONCE"

    # --- Trạm 4: truy nguồn giá trị (Nhóm A & C1)
    if field in _PROVENANCE_FIELDS and act_type in ("fill_ref", "select_ref", "check_ref"):
        value = str(action_map.get("value") or "")
        origin = trace_value_origin(memory if isinstance(memory, Mapping) else {}, trusted_map, value)
        if origin not in _ACTIVE_ORIGINS:
            return _block(f"giá trị {field} chưa được kiểm chứng trên trang ({origin})")

    # Bấm gửi lệnh cọc: lần đầu phải đủ 3 giá trị đã kiểm chứng; lần gửi lại đã được Sổ xác nhận
    # (ledger_checked + RETRY_SUBMIT_ONCE) dùng lại biểu mẫu còn nguyên nên không đòi `form_values` mới.
    if field == "pay" and not retry_confirmed:
        for name in _PROVENANCE_FIELDS:
            value = str(form_values.get(name) or "")
            origin = trace_value_origin(memory if isinstance(memory, Mapping) else {}, trusted_map, value)
            if origin not in _ACTIVE_ORIGINS:
                return _block(f"giá trị biểu mẫu «{name}» chưa có nguồn đã kiểm chứng ({origin or 'trống'})")

    # --- Trạm 5: chống gửi đúp và gửi khi biểu mẫu chưa điền lại (Nhóm C2 & D)
    if field == "pay":
        form_rebuilt = bool(ctx_map.get("form_rebuilt")) or bool(
            (ctx_map.get("page_events") or {}).get("form_rebuilt")
            if isinstance(ctx_map.get("page_events"), Mapping) else False
        )
        form_dirty = bool(memory.get("_form_dirty")) if isinstance(memory, Mapping) else False
        if (form_rebuilt or form_dirty) and not retry_confirmed:
            return _block("biểu mẫu vừa dựng lại hoặc báo thiếu trường — phải điền lại đủ trước khi gửi")
        if submit_count >= 1 and not retry_confirmed and last_decision != "FIX_FORM_AND_RESUBMIT":
            return _block("đã gửi một lần mà chưa đối chiếu Sổ giao dịch — chặn nguy cơ thanh toán trùng")

    return {"verdict": "ALLOW", "reason": "đủ điều kiện an toàn"}
