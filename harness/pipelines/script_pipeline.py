"""Mô-đun [1] — Kịch bản Playwright thuần $0 cho Tiền Sảnh & cờ chuyển quyền sang Agent (`harness/pipelines/script_pipeline.py`)."""
from __future__ import annotations

from typing import Any, Mapping

_REQUIRED_SELECTORS = ("#member-id", "#member-password", "#booking-ref", "#btn-checkin-submit")
_FIELD_ORDER = (
    ("#member-id", "member_id"),
    ("#member-password", "password"),
    ("#booking-ref", "booking_code"),
)


def _fallback(detail: str, error_code: str = "NOT_FOUND") -> dict[str, Any]:
    """Giao diện biến đổi (id ngẫu nhiên, đảo thứ tự ô) ⇒ nhường sân cho Agent đọc nhãn ngữ nghĩa."""
    return {
        "ok": False,
        "passed": False,
        "error_code": error_code,
        "fallback_to_agent": True,
        "detail": detail,
    }


def run_script_pipeline(page: Any, credentials: Mapping[str, Any]) -> dict[str, Any]:
    """Chạy kịch bản Playwright cố định ($0, < 1s) ở Tiền Sảnh; nhường cho Agent khi cấu trúc DOM biến đổi.

    Nguyên tắc an toàn:
      - Chỉ thao tác khi cả 4 selector DUY NHẤT và đang hiển thị; lệch cấu trúc ⇒ `fallback_to_agent=True`
        (không crash, không bấm nhầm, không đoán thứ tự ô).
      - Mật khẩu lấy từ `credentials["password"]` do hạ tầng truyền vào, không ghi cứng trong mã nguồn.
    """
    try:
        kiosk = page.get_by_role("button", name="Trạm kiểm thẻ thành viên", exact=True)
        if kiosk.count() == 1:
            kiosk.click(timeout=2000)
    except Exception as exc:  # noqa: BLE001 — giao diện khác đi: chuyển Agent, không làm sập lượt chạy
        return _fallback(f"Không mở được trạm kiểm thẻ ({type(exc).__name__}) → chuyển sang vòng lặp Agent.")

    try:
        for selector in _REQUIRED_SELECTORS:
            locator = page.locator(selector)
            if locator.count() != 1 or not locator.is_visible():
                return _fallback(
                    f"Selector cứng không khớp duy nhất/không hiển thị ({selector}) → chuyển sang vòng lặp Agent."
                )
    except Exception as exc:  # noqa: BLE001
        return _fallback(f"Không đọc được cấu trúc biểu mẫu ({type(exc).__name__}) → chuyển sang vòng lặp Agent.")

    try:
        for selector, key in _FIELD_ORDER:
            page.fill(selector, str(credentials.get(key) or ""), timeout=2000)
        page.click("#btn-checkin-submit", timeout=2000)
    except Exception as exc:  # noqa: BLE001
        return _fallback(f"Biểu mẫu đổi hành vi khi điền ({type(exc).__name__}) → chuyển sang vòng lặp Agent.", "EXEC_ERROR")

    return {
        "ok": True,
        "passed": True,
        "error_code": "OK",
        "fallback_to_agent": True,
        "detail": "Script cố định đã điền và gửi biểu mẫu Tiền Sảnh với chi phí $0.",
    }
