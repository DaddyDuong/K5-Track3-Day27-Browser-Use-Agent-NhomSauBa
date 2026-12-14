"""Mô-đun [3] — Chưng cất Bộ nhớ 3 ngăn thuần Python (`harness/agent/memory.py`, 0 cần trình duyệt)."""
from __future__ import annotations

import re
from typing import Any, Mapping

from harness.agent import facts
from harness.runtime.memory_schema import ensure_memory_structure
from harness.runtime.types import Snapshot

# Dấu hiệu DOM xác nhận Hộp khóa đồng ĐÃ mở (chỉ khi đó mã tem mới thành dữ kiện bền)
_UNLOCKED_HINTS = (
    "đã mở khóa",
    "đã mở khoá",
    "mở khóa thành công",
    "mở khoá thành công",
    "đã bật chốt",
)
_CARRIED_HINTS = ("ấn bản đang cầm", "thẻ kho xác nhận")
_STAMP_CONTEXT_HINTS = ("gáy", "cận cảnh", "ấn bản đang cầm", "thẻ kho xác nhận")
_REBUILT_HINTS = ("dựng lại", "xóa trắng", "xoá trắng", "điền lại từ đầu")
_REFILLED_HINTS = ("đã điền lại", "đã điền đầy đủ", "điền lại đầy đủ")
_CORE_FORM_FIELDS = ("artifact_stamp", "receiver", "amount")


def _read_page_events(memory: Mapping[str, Any], ctx: Mapping[str, Any] | None = None) -> dict[str, bool]:
    """Đọc 3 cờ chuyển trạng thái DOM khách quan (`room_changed`, `alert_appeared`, `form_rebuilt`)."""
    out = {"room_changed": False, "alert_appeared": False, "form_rebuilt": False}
    prog = memory.get("progress_log")
    sources = [
        memory.get("page_events"),
        prog.get("page_events") if isinstance(prog, Mapping) else None,
        ctx.get("page_events") if isinstance(ctx, Mapping) else None,
    ]
    for src in sources:
        if isinstance(src, Mapping):
            for k in out:
                if src.get(k):
                    out[k] = True
    return out


def _put_unverified(
    memory: dict[str, Any],
    key: str,
    value: str,
    *,
    step: int,
    exact_text: str = "",
    channel: str = "dom_text",
) -> None:
    """Ghi một quan sát/ứng viên CHƯA qua xác nhận vào ngăn `unverified_hypotheses`."""
    ensure_memory_structure(memory)
    uh = memory["unverified_hypotheses"]
    if not isinstance(uh, list):
        uh = []
        memory["unverified_hypotheses"] = uh
    uh[:] = [x for x in uh if not (isinstance(x, dict) and x.get("key") == key)]
    uh.append({
        "key": key,
        "value": value,
        "status": "unverified",
        "evidence": {"channel": channel, "exact_text": exact_text or value, "step": step},
    })


def _put_verified(
    memory: dict[str, Any],
    key: str,
    value: str,
    *,
    durability: str,
    channel: str,
    step: int,
    exact_text: str = "",
    status: str = "verified_active",
) -> None:
    """Ghi một dữ kiện ĐÃ XÁC THỰC vào ngăn `verified_facts` (`durability`: `"durable"` | `"ephemeral"`)."""
    ensure_memory_structure(memory)
    ev: dict[str, Any] = {"channel": channel, "step": step}
    if exact_text:
        ev["exact_text"] = exact_text
    memory["verified_facts"][key] = {
        "key": key,
        "value": value,
        "durability": durability,
        "status": status,
        "evidence": ev,
    }


def _capture_wallet(memory: dict[str, Any], text: str, folded: str, step: int) -> None:
    """Trích dữ kiện bền từ Khay ví: tài khoản nhận cọc chính thức + mức cọc quy định.

    Chỉ đọc khi Khay ví đang mở (có tiêu đề thẻ ví hoặc dòng «Mức cọc quy định») để không nhặt nhầm
    con số trong câu cảnh báo của máy thu ngân, và không ghi đè dữ kiện đã xác thực trước đó.
    """
    if "mức cọc quy định" not in folded and "thẻ ví thành viên" not in folded:
        return
    receiver = facts.ACCOUNT_RE.search(text)
    if receiver and not facts.find_receiver(memory):
        value = facts.clean_account(receiver.group(0))
        line = facts.first_line_containing(text, value)
        _put_verified(
            memory,
            "wallet_receiver",
            value,
            durability="durable",
            channel="dom_text",
            step=step,
            exact_text=line,
        )
        memory["wallet_receiver"] = value
    amount = facts.AMOUNT_RE.search(text)
    if amount and not facts.find_amount(memory):
        value = facts.digits(amount.group(1))
        if value:
            line = facts.first_line_containing(text, amount.group(1))
            _put_verified(
                memory,
                "deposit_amount",
                value,
                durability="durable",
                channel="dom_text",
                step=step,
                exact_text=line,
            )
            memory["deposit_amount"] = value


def _unlock_action_succeeded(memory: Mapping[str, Any]) -> bool:
    """Hạ tầng có ghi nhận một cú bấm «mở chốt/mở khoá» đã thực thi thành công không?"""
    for entry in reversed(facts.iter_tried_actions(memory)[-8:]):
        if not entry.get("ok"):
            continue
        if re.search(r"mở chốt|mở khoá|mở khóa", facts.norm_text(entry.get("name"))):
            return True
    return False


def _recent_successful_click(memory: Mapping[str, Any], limit: int = 3) -> bool:
    for entry in reversed(facts.iter_tried_actions(memory)[-limit:]):
        if entry.get("ok") and str(entry.get("action_type") or "") == "click_ref":
            return True
    return False


def _lock_is_open(memory: Mapping[str, Any], folded: str, status_blob: str, events: Mapping[str, bool]) -> bool:
    """Có bằng chứng DOM/hành động cho thấy Hộp khóa đồng đã mở thành công?"""
    blob = f"{folded} {status_blob}"
    if any(hint in blob for hint in _UNLOCKED_HINTS):
        return True
    if any(hint in folded for hint in _CARRIED_HINTS):
        return True
    if "đã mở" in status_blob:
        return True
    # Hạ tầng ghi nhận cú bấm mở chốt thành công: phòng đã đổi hoặc đã rời khu vực Hộp khoá đồng
    if _unlock_action_succeeded(memory):
        if events.get("room_changed"):
            return True
        if ("hộp khoá đồng" not in folded) and ("hộp khóa đồng" not in folded):
            return True
    # Phòng vừa đổi ngay sau một cú bấm thành công: chỉ bước qua cửa khoá mới đổi phòng
    return bool(events.get("room_changed") and _recent_successful_click(memory))


def _pending_stamp(memory: Mapping[str, Any]) -> str:
    hypotheses = memory.get("unverified_hypotheses")
    if not isinstance(hypotheses, list):
        return ""
    for entry in reversed(hypotheses):
        if not isinstance(entry, Mapping):
            continue
        if str(entry.get("key") or "") != "seen_stamp":
            continue
        value = str(entry.get("value") or "").strip().upper()
        if facts.STAMP_RE.match(value):
            return value
    return ""


def _promote_stamp(memory: dict[str, Any], stamp: str, *, text: str, folded: str, step: int) -> None:
    """Thăng cấp mã tem thành dữ kiện bền và dọn giả thuyết tương ứng."""
    line = facts.first_line_containing(text, stamp)
    channel = "dom_text" if stamp.casefold() in folded and line else "action_result"
    _put_verified(
        memory,
        "selected_stamp",
        stamp,
        durability="durable",
        channel=channel,
        step=step,
        exact_text=line if channel == "dom_text" else "",
    )
    memory["selected_stamp"] = stamp
    hypotheses = memory.get("unverified_hypotheses")
    if isinstance(hypotheses, list):
        hypotheses[:] = [
            x for x in hypotheses
            if not (isinstance(x, dict) and str(x.get("value") or "").upper() == stamp)
        ]


def _is_cashier_form(folded: str) -> bool:
    """Trang biểu mẫu đặt cọc có danh sách mã tem lẫn mã mồi — không phải nơi ĐỌC mã tem."""
    return any(
        hint in folded
        for hint in ("thanh toán cọc", "nhận kho", "nguồn ví", "cam kết hoàn trả", "mã otp")
    )


def _capture_stamp(
    memory: dict[str, Any],
    text: str,
    folded: str,
    status_blob: str,
    events: Mapping[str, bool],
    step: int,
) -> None:
    """Nhóm A: mã tem đọc trên ấn bản chỉ thành dữ kiện bền SAU khi Hộp khóa đồng mở thành công.

    Nhận mã tem khi trang chỉ có ĐÚNG MỘT mã (trang cận cảnh ấn bản / thẻ kho) hoặc khi ngữ cảnh
    gáy sách rõ ràng. Trang biểu mẫu thu ngân có nhiều mã lẫn mã mồi nên bị bỏ qua.
    """
    if facts.find_stamp(memory):
        return  # đã có mã tem đã xác thực — không ghi đè bằng quan sát mới
    codes = sorted({m.group(0).upper() for m in facts.STAMP_RE.finditer(text)})
    hinted = any(hint in folded for hint in _STAMP_CONTEXT_HINTS)
    observed = ""
    if len(codes) == 1 and (hinted or not _is_cashier_form(folded)):
        observed = codes[0]
    opened = _lock_is_open(memory, folded, status_blob, events)
    pending = _pending_stamp(memory)
    if opened:
        if pending:
            _promote_stamp(memory, pending, text=text, folded=folded, step=step)
        elif observed:
            _promote_stamp(memory, observed, text=text, folded=folded, step=step)
        return
    if observed and (not pending or hinted):
        line = facts.first_line_containing(text, observed)
        _put_unverified(memory, "seen_stamp", observed, step=step, exact_text=line)


def _demote_ephemeral_facts(memory: dict[str, Any]) -> None:
    """Hạ trạng thái các dữ kiện tạm (`ephemeral`) khi biểu mẫu dựng lại; giữ nguyên `durable`."""
    container = memory.get("verified_facts")
    if isinstance(container, Mapping):
        for entry in container.values():
            if isinstance(entry, dict) and entry.get("durability") == "ephemeral":
                entry["status"] = "needs_reverify"
                entry.setdefault("demoted_reason", "form_rebuilt")


def _capture_form_state(
    memory: dict[str, Any],
    ctx: Mapping[str, Any],
    events: Mapping[str, bool],
    folded: str,
    status_blob: str,
    step: int,
) -> None:
    """Nhóm D: biểu mẫu dựng lại/thiếu trường ⇒ cần điền lại; điền lại đủ ⇒ sẵn sàng gửi."""
    rebuilt = bool(events.get("form_rebuilt")) or bool(ctx.get("form_rebuilt"))
    if not rebuilt:
        rebuilt = any(hint in folded for hint in _REBUILT_HINTS)
    if rebuilt:
        memory["_form_dirty"] = True
        memory["_form_dirty_step"] = step
        _demote_ephemeral_facts(memory)

    if not memory.get("_form_dirty"):
        return

    if any(hint in status_blob for hint in _REFILLED_HINTS):
        memory["_form_dirty"] = False
        memory.pop("_form_emptied", None)
        memory.pop("_form_dirty_step", None)
        return

    form_values = ctx.get("form_values")
    if not isinstance(form_values, Mapping):
        return
    filled = [bool(str(form_values.get(k) or "").strip()) for k in _CORE_FORM_FIELDS]
    if not any(filled):
        # Máy chủ đã xóa trắng biểu mẫu: các giá trị cũ không còn đại diện cho form hiện tại
        memory["_form_emptied"] = True
        return
    if memory.get("_form_emptied") and all(filled):
        memory["_form_dirty"] = False
        memory.pop("_form_emptied", None)
        memory.pop("_form_dirty_step", None)


def update_memory(
    snapshot: Snapshot,
    memory: dict[str, Any],
    ctx: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Chưng cất dữ kiện từ `snapshot` vào Bộ nhớ 3 ngăn (`verified_facts`, `unverified_hypotheses`, `progress_log`).

    Nguyên tắc (khớp bộ phép thử cặp A–D):
      - Nhóm A: mã tem `LC-xx` nhìn thấy khi ổ khóa đồng CHƯA mở chỉ nằm ở `unverified_hypotheses`;
        chỉ thăng cấp `durable` khi DOM xác nhận đã mở khóa hoặc hạ tầng ghi nhận hành động mở chốt thành công.
      - Nhóm D: `alert_appeared` / `form_rebuilt` ⇒ đánh dấu biểu mẫu cần điền lại (`_form_dirty`) và hạ
        các dữ kiện `ephemeral`, nhưng KHÔNG xóa dữ kiện bền (`durable`) đã thu thập từ phòng trước.
      - Khóa/tên khóa bên trong `verified_facts` do đội tự đặt; máy chấm kiểm theo hành vi thực tế.
    """
    ensure_memory_structure(memory)
    ctx_map: Mapping[str, Any] = ctx if isinstance(ctx, Mapping) else {}
    text = str(snapshot.get("text") or "")
    statuses = list(snapshot.get("statuses") or [])
    step = int(ctx_map.get("step_index") or 0)
    folded = facts.norm_text(text)
    status_blob = facts.norm_text(" ".join(str(s) for s in statuses))
    events = _read_page_events(memory, ctx_map)

    _capture_wallet(memory, text, folded, step)
    _capture_stamp(memory, text, folded, status_blob, events, step)
    _capture_form_state(memory, ctx_map, events, folded, status_blob, step)
    return memory
