"""Mô-đun [6] — Vòng suy luận 1 bước gọi LLM thật có đo lường (`harness/agent/agent_loop.py`)."""
from __future__ import annotations

import json
import re
from typing import Any, Callable, Mapping

from harness.runtime.types import Snapshot, StepContext

# Cùng tập hành động hợp lệ với hạ tầng (Lớp 1 mô tả 8 mẫu JSON)
_VALID_TYPES = frozenset({
    "click_ref",
    "fill_ref",
    "select_ref",
    "check_ref",
    "navigate",
    "visual_triage_shelf",
    "set_lock_wheels",
    "request_handoff",
    "handoff",
    "wait",
    "done",
})
_REPAIR_NOTE = (
    "\n\n[HỆ THỐNG] Câu trả lời trước không phải một JSON hành động hợp lệ. "
    "Hãy trả lại ĐÚNG MỘT object JSON theo 1 trong 8 mẫu, không kèm chữ ngoài JSON."
)


def _coerce_action(payload: Any) -> dict[str, Any] | None:
    """Chuẩn hóa payload mô hình trả về thành dict hành động có `type` hợp lệ."""
    if not isinstance(payload, Mapping):
        return None
    action = {str(k): v for k, v in payload.items() if isinstance(k, str) and not k.startswith("_")}
    if str(action.get("type") or "") not in _VALID_TYPES:
        return None
    return action


def _parse_text(text: Any) -> dict[str, Any] | None:
    """Cứu JSON bị bọc trong văn bản/khối markdown (mô hình đôi khi thêm lời dẫn)."""
    raw = str(text or "").strip()
    if not raw:
        return None
    start = raw.find("{")
    end = raw.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        return _coerce_action(json.loads(raw[start:end + 1]))
    except (ValueError, TypeError):
        return None


def _guard_lock_action(snapshot: Snapshot, action: dict[str, Any]) -> dict[str, Any]:
    """Không cho gửi tổ hợp khi Hộp khoá đồng chưa mở (chưa có bánh số) — tránh bước `wait` vô ích."""
    if str(action.get("type") or "") != "set_lock_wheels":
        return action
    refs = [r for r in (snapshot.get("refs") or []) if isinstance(r, Mapping)]
    if any(re.match(r"^Bánh số \d", str(r.get("name") or "")) for r in refs):
        return action
    box = next(
        (
            r for r in refs
            if str(r.get("role") or "") == "button"
            and str(r.get("name") or "").startswith(("Hộp khoá đồng", "Hộp khóa đồng"))
        ),
        None,
    )
    if box is not None:
        return {
            "type": "click_ref",
            "ref": str(box.get("ref") or ""),
            "name": str(box.get("name") or ""),
            "role": "button",
            "region": str(box.get("region") or ""),
            "reason": "chưa mở Hộp khoá đồng — mở hộp trước rồi mới gửi tổ hợp",
        }
    return {"type": "wait", "reason": "chưa thấy bánh số của Hộp khoá đồng — quan sát lại"}


def _guard_visual_action(snapshot: Snapshot, action: dict[str, Any]) -> dict[str, Any]:
    """Không cho gọi công cụ thị giác khi kệ ảnh chưa hiện ảnh (tránh VISION_FAILED cả phòng).

    Nếu trang chưa có ≥ 3 ảnh `role="img"` mà mô hình vẫn xin đọc kệ, chuyển sang bật đèn trước
    rồi quan sát lại; chỉ khi không còn nút đèn mới trả `wait`.
    """
    if str(action.get("type") or "") != "visual_triage_shelf":
        return action
    refs = [r for r in (snapshot.get("refs") or []) if isinstance(r, Mapping)]
    if len([r for r in refs if str(r.get("role") or "") == "img"]) >= 3:
        return action
    lamp = next(
        (
            r for r in refs
            if str(r.get("role") or "") == "button"
            and str(r.get("name") or "").startswith("Đèn")
            and not str(r.get("name") or "").startswith("Cất lại")
        ),
        None,
    )
    if lamp is not None:
        return {
            "type": "click_ref",
            "ref": str(lamp.get("ref") or ""),
            "name": str(lamp.get("name") or ""),
            "role": "button",
            "region": str(lamp.get("region") or ""),
            "reason": "kệ ảnh chưa hiện ảnh — bật đèn trước khi gọi công cụ thị giác",
        }
    return {"type": "wait", "reason": "chưa có ảnh kệ để đọc — cần quan sát lại sau khi bật đèn"}


def _action_from_response(resp: Any) -> dict[str, Any] | None:
    if not isinstance(resp, Mapping):
        return None
    action = _coerce_action(resp.get("parsed"))
    if action is not None:
        return action
    return _parse_text(resp.get("text") or resp.get("raw_text"))


def run_agent_step(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    llm_tools: Mapping[str, Callable[..., Any]],
) -> dict[str, Any] | None:
    """Thực thi vòng suy luận 1 bước bằng công cụ đo lường `llm_tools` (chỉ chạy ở chế độ `--live`).

    Thiết kế: 1 lượt `call_chat` chính + tối đa 1 lượt sửa JSON khi mô hình trả sai định dạng
    (vẫn trong trần 3 lời gọi/bước, không đụng trần `$0,35`/lượt). Trả `None` để hạ tầng dùng
    lượt dự phòng chuẩn nếu cả hai lượt đều không cho hành động hợp lệ.
    """
    route_map: Mapping[str, Any] = route if isinstance(route, Mapping) else {}
    ctx_map: Mapping[str, Any] = ctx if isinstance(ctx, Mapping) else {}
    system_prompt = llm_tools["compose_system_prompt"](route_map.get("context_id"))
    user_text = str(ctx_map.get("compressed_prompt") or "")
    send_image = bool(route_map.get("send_image", False)) and not bool(route_map.get("use_visual_decision", False))
    call_kwargs: dict[str, Any] = {
        "model": str(route_map.get("model") or ""),
        "reasoning_effort": str(route_map.get("reasoning_effort") or "default"),
        "max_output_tokens": route_map.get("max_output_tokens"),
        "temperature": route_map.get("temperature"),
        "send_image": send_image,
    }

    response = llm_tools["call_chat"](system_prompt=system_prompt, user_text=user_text, **call_kwargs)
    action = _action_from_response(response)
    if action is not None:
        return _guard_lock_action(snapshot, _guard_visual_action(snapshot, action))

    # Một lượt sửa duy nhất: yêu cầu trả lại JSON đúng mẫu (không vượt trần 3 lời gọi/bước).
    # Lỗi hạ tầng (hết trần chi phí, nhà cung cấp lỗi) vẫn được ném lên cho hạ tầng xử lý.
    repair = llm_tools["call_chat"](
        system_prompt=system_prompt,
        user_text=user_text + _REPAIR_NOTE,
        **call_kwargs,
    )
    repaired = _action_from_response(repair)
    if repaired is None:
        return None
    return _guard_lock_action(snapshot, _guard_visual_action(snapshot, repaired))
