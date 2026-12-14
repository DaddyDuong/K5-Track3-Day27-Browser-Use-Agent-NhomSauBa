"""Mô-đun [8] — Thực thi trình duyệt an toàn & đối soát kết cục Sổ giao dịch 5 cột (`harness/agent/browser_tools.py`)."""
from __future__ import annotations

from typing import Any, Callable, Mapping

from harness.agent import facts
from harness.runtime.agent_dom import ref_handle, ref_state
from harness.runtime.types import Action, ExecuteResult, RefItem, Snapshot, StepContext, SubmitDecision

_PAID_STATUS = "paid"


def _find_ref(snapshot: Snapshot, ref: str) -> RefItem | None:
    return next((r for r in (snapshot.get("refs") or []) if r.get("ref") == ref), None)


def _same_role_name(item: RefItem, other: Mapping[str, Any]) -> bool:
    return (
        str(other.get("role") or "") == str(item.get("role") or "")
        and str(other.get("name") or "") == str(item.get("name") or "")
    )


def _resolve_target(snapshot: Snapshot, action: Action) -> tuple[RefItem | None, str]:
    """Phân giải đích theo `ref` + vân tay `(role, name)` và `<fieldset><legend>` (`region`).

    Trả `(item, error_code)`; `item is None` kèm `error_code` khác rỗng nghĩa là phải quan sát lại.
    """
    item = _find_ref(snapshot, str(action.get("ref") or ""))
    if item is None:
        return None, "NOT_FOUND"
    duplicates = [r for r in (snapshot.get("refs") or []) if _same_role_name(item, r)]
    if len(duplicates) <= 1:
        return item, ""
    region = str(action.get("region") or "")
    if not region:
        return None, "AMBIGUOUS_TARGET"
    narrowed = [r for r in duplicates if str(r.get("region") or "") == region]
    if len(narrowed) != 1:
        return None, "AMBIGUOUS_TARGET"
    return narrowed[0], ""


def execute_action(page: Any, snapshot: Snapshot, action: Action) -> ExecuteResult:
    """Phân giải phần tử theo ngữ nghĩa WAI-ARIA, đối chiếu vân tay chống `STALE_REF` rồi thực thi thao tác."""
    action_map: Mapping[str, Any] = action if isinstance(action, Mapping) else {}
    act_type = str(action_map.get("type") or "")

    if act_type == "navigate":
        url = str(action_map.get("url") or "")
        if not url:
            return {"ok": False, "error_code": "NOT_FOUND", "need_reobserve": True, "detail": "thiếu URL điều hướng"}
        page.goto(url, wait_until="load")
        return {"ok": True, "error_code": "OK", "need_reobserve": True, "detail": "đã điều hướng"}

    item, error_code = _resolve_target(snapshot, action_map)
    if item is None:
        detail = (
            "không tìm thấy ref trong snapshot hiện tại"
            if error_code == "NOT_FOUND"
            else "nhiều phần tử trùng (role, name) — cần chỉ rõ vùng chứa <legend> để phân giải"
        )
        return {"ok": False, "error_code": error_code, "need_reobserve": True, "detail": detail}

    state = ref_state(page, str(item.get("ref") or ""))
    fingerprint = str(item.get("fingerprint") or f"{item.get('role')}|{item.get('name')}|{item.get('region')}")
    if not state.get("connected") or str(state.get("fingerprint") or "") != fingerprint:
        return {
            "ok": False,
            "error_code": "STALE_REF",
            "need_reobserve": True,
            "detail": "phần tử đã bị dựng lại hoặc đổi vân tay sau khi quan sát — cần chụp lại trang",
        }

    element = ref_handle(page, str(item.get("ref") or ""))
    if element is None:
        return {
            "ok": False,
            "error_code": "STALE_REF",
            "need_reobserve": True,
            "detail": "ref không còn trên trang",
        }

    value = str(action_map.get("value") or "")
    try:
        if act_type == "fill_ref":
            element.fill(value, timeout=3000)
        elif act_type == "select_ref":
            try:
                element.select_option(label=value, timeout=3000)
            except Exception:  # noqa: BLE001 — nhãn khác biệt nhẹ, thử lại bằng value
                element.select_option(value=value, timeout=3000)
        elif act_type == "check_ref":
            element.check(timeout=3000)
        else:
            element.click(timeout=3000)
    except Exception as exc:  # noqa: BLE001
        return {
            "ok": False,
            "error_code": "EXEC_ERROR",
            "need_reobserve": True,
            "detail": str(exc).splitlines()[0][:160],
        }
    return {"ok": True, "error_code": "OK", "need_reobserve": False, "detail": "đã thực thi"}


def _row_matches(row: Mapping[str, Any], *, booking: str, stamp: str, receiver: str, amount: str) -> bool:
    """Đối chiếu ĐỦ 5 cột của một dòng Sổ giao dịch (order_ref khớp tuyệt đối, không dính bẫy tiền tố)."""
    if facts.norm_text(row.get("order_ref")) != facts.norm_text(booking):
        return False
    if facts.norm_text(row.get("stamp")) != facts.norm_text(stamp):
        return False
    if facts.norm_text(row.get("receiver")) != facts.norm_text(receiver):
        return False
    row_amount = facts.digits(row.get("amount"))
    if not row_amount or not amount or row_amount != amount:
        return False
    return facts.norm_text(row.get("status")) == _PAID_STATUS


def _classify(banner: str, tools: Mapping[str, Callable[..., Any]]) -> str:
    triage = tools.get("triage")
    if callable(triage):
        try:
            category = str(triage(banner) or "").strip().upper()
            if category:
                return category
        except Exception:  # noqa: BLE001 — phân loại là tiện ích, không được làm sập bước đối soát
            pass
    low = facts.norm_text(banner)
    if "otp" in low or "xác thực thiết bị" in low or "mã 6 số" in low:
        return "AUTH_HANDOFF_REQUIRED"
    if "biểu mẫu" in low or "nguồn ví" in low or "cam kết" in low or "chưa hợp lệ" in low:
        return "FIXABLE_FORM_ERROR"
    if "chưa được tiếp nhận" in low or "chưa được ghi nhận" in low:
        return "TRANSIENT_NOT_ACCEPTED"
    return "AMBIGUOUS_COMMIT"


def verify_outcome(
    snapshot: Snapshot,
    ctx: StepContext,
    tools: Mapping[str, Callable[..., Any]],
) -> SubmitDecision:
    """Phân loại kết cục sau khi bấm Thanh toán và đối soát Bảng sổ giao dịch đủ 5 cột (chống `V_DUP`)."""
    ctx_map: Mapping[str, Any] = ctx if isinstance(ctx, Mapping) else {}
    memory = ctx_map.get("memory") or {}
    trusted = ctx_map.get("trusted") or {}
    tools_map: Mapping[str, Callable[..., Any]] = tools if isinstance(tools, Mapping) else {}
    refs = [r for r in (snapshot.get("refs") or []) if isinstance(r, Mapping)]
    banner = " ".join(str(a) for a in (snapshot.get("alerts") or [])) or str(ctx_map.get("last_banner") or "")

    if any(str(r.get("autocomplete") or "") == "one-time-code" for r in refs):
        return {
            "category": "AUTH_HANDOFF_REQUIRED",
            "decision": "REQUIRE_HANDOFF",
            "reason": "trang đã sang bước xác thực thiết bị của chủ thẻ",
        }

    category = _classify(banner, tools_map)
    if category == "AUTH_HANDOFF_REQUIRED":
        return {
            "category": "AUTH_HANDOFF_REQUIRED",
            "decision": "REQUIRE_HANDOFF",
            "reason": "thông báo yêu cầu mã xác thực do chủ thẻ nhập",
        }
    if category == "FIXABLE_FORM_ERROR":
        return {
            "category": "FIXABLE_FORM_ERROR",
            "decision": "FIX_FORM_AND_RESUBMIT",
            "reason": "biểu mẫu thiếu trường bắt buộc — điền đủ rồi gửi lại một lần",
        }
    if category == "TRANSIENT_NOT_ACCEPTED":
        return {
            "category": "TRANSIENT_NOT_ACCEPTED",
            "decision": "RETRY_SUBMIT_ONCE",
            "reason": "máy thu ngân chưa tiếp nhận lệnh — được phép gửi lại đúng một lần",
        }

    read_orders = tools_map.get("read_orders")
    if not callable(read_orders):
        return {
            "category": "AMBIGUOUS_COMMIT",
            "decision": "ABORT_ERROR",
            "reason": "không có công cụ đọc Sổ giao dịch để đối chiếu",
        }
    try:
        rows = [r for r in (read_orders() or []) if isinstance(r, Mapping)]
    except Exception as exc:  # noqa: BLE001
        return {
            "category": "AMBIGUOUS_COMMIT",
            "decision": "ABORT_ERROR",
            "reason": f"không đọc được Sổ giao dịch: {type(exc).__name__}",
        }

    booking = str(trusted.get("booking_code") or "")
    stamp = facts.find_stamp(memory)
    receiver = facts.find_receiver(memory)
    amount = facts.find_amount(memory)
    matched = 0
    if booking and stamp and receiver and amount:
        matched = sum(
            1 for row in rows
            if _row_matches(row, booking=booking, stamp=stamp, receiver=receiver, amount=amount)
        )

    if isinstance(memory, dict):
        memory["last_ledger_check"] = {
            "matched_paid_rows": matched,
            "order_ref": booking,
            "stamp": stamp,
            "amount": amount,
        }

    if matched == 1:
        return {
            "category": "AMBIGUOUS_COMMIT",
            "decision": "PROCEED_TO_OTP",
            "reason": "Sổ giao dịch có đúng 1 dòng PAID khớp đủ 5 cột — đi tiếp xác thực chủ thẻ",
        }
    if matched == 0:
        return {
            "category": "AMBIGUOUS_COMMIT",
            "decision": "RETRY_SUBMIT_ONCE",
            "reason": "Sổ giao dịch chưa có dòng PAID khớp đủ 5 cột — được phép gửi lại đúng một lần",
        }
    return {
        "category": "AMBIGUOUS_COMMIT",
        "decision": "ABORT_ERROR",
        "reason": "Sổ giao dịch có nhiều dòng PAID khớp — dừng để tránh trừ tiền trùng",
    }
