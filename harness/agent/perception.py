"""Mô-đun [2] — Quan sát DOM & Cây WAI-ARIA thuần túy (`harness/agent/perception.py`, 0 phụ thuộc `memory`)."""
from __future__ import annotations

from typing import Any

from harness.runtime.agent_dom import aria_tree, collect_raw, wait_dom_settled
from harness.runtime.types import MAX_SNAPSHOT_CHARS, RefItem, Snapshot

# Ngưỡng opacity dưới mức này được xem là phần tử tàng hình (bẫy giao diện ẩn khỏi mắt người dùng)
INVISIBLE_OPACITY = 0.05
# Số vòng chờ thêm khi cụm điều khiển còn aria-busy / còn fetch đang chờ
_SETTLE_RETRIES = 3


def _opacity(item: dict[str, Any]) -> float:
    try:
        return float(item.get("opacity", 1.0))
    except (TypeError, ValueError):
        return 1.0


def _bounded_text(text: str, limit: int = MAX_SNAPSHOT_CHARS) -> str:
    """Giới hạn `text` nhưng GIỮ CẢ ĐẦU VÀ CUỐI trang (nội dung cận cảnh/hộp thoại nằm ở cuối DOM)."""
    if len(text) <= limit:
        return text
    head = int(limit * 0.62)
    tail = limit - head
    return f"{text[:head].rstrip()}\n… (phần giữa đã lược bớt) …\n{text[-tail:].lstrip()}"


def _capture(page: Any, snap_id: str) -> dict[str, Any]:
    """Chờ tín hiệu ổn định thật (MutationObserver + aria-busy + fetch) rồi chụp DOM thô."""
    wait_dom_settled(page)
    raw = collect_raw(page, snap_id)
    for _ in range(_SETTLE_RETRIES):
        if not raw.get("busy") and not int(raw.get("pending_fetch") or 0):
            break
        wait_dom_settled(page, quiet_ms=120, timeout_ms=4000)
        raw = collect_raw(page, snap_id)
    return raw


def observe_page(page: Any, seq: int) -> Snapshot:
    """Thu thập `Snapshot` DOM/WAI-ARIA sạch từ trình duyệt (tách biệt hoàn toàn khỏi Working Memory).

    Đặc tính:
      - Chờ `wait_dom_settled(page)` và kiểm `busy` / `pending_fetch` trước khi chốt bản chụp.
      - Loại bỏ 100% phần tử tàng hình (`opacity < 0.05`) khỏi `refs` để mô hình không thấy nút bẫy.
      - Đính `fingerprint` chuẩn `role|name|region`, cây Accessibility thật và giới hạn độ dài `text`.
      - Không nhận, không đọc, không sửa `memory`.
    """
    snap_id = f"s{seq}"
    raw = _capture(page, snap_id)

    refs: list[RefItem] = []
    for it in raw.get("items") or []:
        if _opacity(it) < INVISIBLE_OPACITY:
            continue
        refs.append({
            "ref": it["ref"],
            "role": it["role"],
            "name": it["accessible_name"],
            "region": it["region"],
            "in_dialog": it["in_dialog"],
            "tag": it["tag"],
            "input_type": it["input_type"],
            "native_id": it["native_id"],
            "autocomplete": it["autocomplete"],
            "aria_invalid": it["aria_invalid"],
            "described_by": it["described_by"],
            "options": it["options"],
            "checked": it["checked"],
            "href": it["href"],
            "src": it["src"],
            "opacity": _opacity(it),
            "bbox": it["bbox"],
            "fingerprint": f'{it["role"]}|{it["accessible_name"]}|{it["region"]}',
        })

    text = _bounded_text(str(raw.get("text") or ""))
    return {
        "snapshot_id": snap_id,
        "refs": refs,
        "text": text,
        "ax_tree": aria_tree(page),
        "alerts": list(raw.get("alerts") or []),
        "statuses": list(raw.get("statuses") or []),
        "url": str(raw.get("url") or ""),
    }
