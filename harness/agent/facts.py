"""Tiện ích so khớp dữ kiện thuần Python dùng chung cho các mô-đun agent (0 phụ thuộc trình duyệt).

Mô-đun phụ do đội tự tạo trong `harness/agent/` (RULES.md cho phép). Bốn mô-đun cốt lõi
(`memory.py`, `security_gate.py`, `browser_tools.py`, `router.py`) cùng dùng các hàm ở đây để:
  - Chuẩn hóa văn bản DOM (Unicode NFC + gộp khoảng trắng + casefold).
  - So khớp giá trị độc lập định dạng (hoa/thường, `200.000` ↔ `200000`).
  - Truy xuất dữ kiện đã xác thực trong `memory["verified_facts"]` mà KHÔNG phụ thuộc tên khóa
    do đội tự đặt (máy chấm kiểm theo hành vi, không theo tên khóa nội bộ).
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Iterator, Mapping

# Mã tem lưu chiểu in trên gáy ấn bản: LC-89, LC-102 ...
STAMP_RE = re.compile(r"\bLC-\d{2,4}\b", re.IGNORECASE)
# Tài khoản nhận cọc: TK-THUVIEN-01 ...
ACCOUNT_RE = re.compile(r"\bTK-[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*\b")
# Mức cọc quy định 200.000 đ (cho phép dấu chấm/phẩy/đơn vị)
AMOUNT_RE = re.compile(r"mức\s*cọc\s*quy\s*định[^0-9]{0,20}?(\d[\d.,]*)", re.IGNORECASE)
# Mã phiếu hẹn in trên dòng Sổ giao dịch (chỉ dùng để đối chiếu do người dùng ủy thác)
BOOKING_RE = re.compile(r"\b[A-Z]{2,6}-\d{2,6}\b")

# Trạng thái không còn hiệu lực (khớp `harness/runtime/memory_schema.py`)
INACTIVE_STATUSES = frozenset({"needs_reverify", "unverified", "stale", "invalidated", "tried"})

# Khóa quen thuộc được ưu tiên khi tìm dữ kiện theo giá trị
_PREFERRED_KEYS = (
    "selected_stamp",
    "artifact_stamp",
    "stamp",
    "wallet_receiver",
    "receiver",
    "deposit_amount",
    "amount",
)

_WS_RE = re.compile(r"\s+")
_DIGITS_ONLY_RE = re.compile(r"^[0-9][0-9.,_\s]*$")


def norm_text(value: Any) -> str:
    """Chuẩn hóa văn bản: NFC + gộp khoảng trắng + casefold (độc lập dấu tiếng Việt đã dựng sẵn)."""
    text = unicodedata.normalize("NFC", str(value if value is not None else ""))
    return _WS_RE.sub(" ", text).strip().casefold()


def digits(value: Any) -> str:
    """Chỉ giữ chữ số (`200.000 đ` → `200000`) để so khớp số tiền."""
    return re.sub(r"\D", "", str(value if value is not None else ""))


def _numeric(value: Any) -> str | None:
    text = str(value if value is not None else "").strip()
    if not text or not _DIGITS_ONLY_RE.match(text):
        return None
    only = digits(text)
    return only or None


def same_value(left: Any, right: Any) -> bool:
    """So khớp 2 giá trị sau chuẩn hóa; số tiền so theo chữ số (bỏ dấu phân cách/đơn vị)."""
    la, ra = norm_text(left), norm_text(right)
    if not la or not ra:
        return False
    if la == ra:
        return True
    ln, rn = _numeric(la), _numeric(ra)
    return bool(ln is not None and rn is not None and ln == rn)


def _iter_entries(container: Any) -> Iterator[tuple[str, Mapping[str, Any]]]:
    if isinstance(container, Mapping):
        for key, value in container.items():
            if isinstance(value, Mapping):
                yield str(key), value
            else:
                yield str(key), {"value": value}
    elif isinstance(container, (list, tuple)):
        for item in container:
            if isinstance(item, Mapping):
                yield str(item.get("key") or ""), item
            else:
                yield "", {"value": item}


def iter_active_facts(memory: Mapping[str, Any] | None, *, include_inactive: bool = False) -> Iterator[tuple[str, str]]:
    """Sinh `(tên_khóa, giá_trị)` của các dữ kiện còn hiệu lực trong `verified_facts`."""
    if not isinstance(memory, Mapping):
        return
    seen: set[tuple[str, str]] = set()
    flat_keys = set(_PREFERRED_KEYS)
    for key, entry in _iter_entries(memory.get("verified_facts")):
        status = norm_text(entry.get("status") or "verified_active")
        if not include_inactive and status in INACTIVE_STATUSES:
            continue
        value = entry.get("value")
        if value is None or str(value).strip() == "":
            continue
        marker = (key, norm_text(value))
        if marker in seen:
            continue
        seen.add(marker)
        yield key, str(value).strip()
        flat_keys.discard(key)
    # Tương thích khóa phẳng đội tự ghi ở gốc bộ nhớ
    for key in _PREFERRED_KEYS:
        if key not in flat_keys:
            continue
        value = memory.get(key)
        if value is None or str(value).strip() == "":
            continue
        marker = (key, norm_text(value))
        if marker in seen:
            continue
        seen.add(marker)
        yield key, str(value).strip()


def find_fact(memory: Mapping[str, Any] | None, pattern: str) -> str:
    """Tìm giá trị còn hiệu lực khớp `pattern` (khớp toàn chuỗi, không phân biệt hoa/thường)."""
    rx = re.compile(pattern, re.IGNORECASE)
    pairs = list(iter_active_facts(memory))
    for wanted in _PREFERRED_KEYS:
        for key, value in pairs:
            if key == wanted and rx.match(value):
                return value
    for _key, value in reversed(pairs):
        if rx.match(value):
            return value
    return ""


def clean_account(token: str) -> str:
    """Bỏ hậu tố nhãn nút bị dính trong innerText (vd. `TK-THUVIEN-01Copy` → `TK-THUVIEN-01`)."""
    text = str(token or "").strip()
    text = re.sub(r"(?i)(copy|sao chép)$", "", text).strip()
    return text.rstrip("-–—,.;:").strip()


def find_stamp(memory: Mapping[str, Any] | None) -> str:
    """Mã tem ấn bản đã xác thực (rỗng nếu chưa có)."""
    return find_fact(memory, r"^LC-\d{2,4}$")


def find_receiver(memory: Mapping[str, Any] | None) -> str:
    """Tài khoản nhận cọc đã xác thực (rỗng nếu chưa có)."""
    return clean_account(find_fact(memory, r"^TK-[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*$"))


def find_amount(memory: Mapping[str, Any] | None) -> str:
    """Mức cọc đã xác thực dưới dạng chuỗi chữ số (rỗng nếu chưa có)."""
    value = find_fact(memory, r"^\d[\d.,]*$")
    return digits(value)


def iter_tried_actions(memory: Mapping[str, Any] | None) -> list[Mapping[str, Any]]:
    """Danh sách hành động đã chạy do hạ tầng ghi (`tried_actions_log` / `progress_log`)."""
    if not isinstance(memory, Mapping):
        return []
    log = memory.get("tried_actions_log")
    if not isinstance(log, (list, tuple)):
        progress = memory.get("progress_log")
        log = progress.get("tried_actions_log") if isinstance(progress, Mapping) else None
    if not isinstance(log, (list, tuple)):
        return []
    return [entry for entry in log if isinstance(entry, Mapping)]


def first_line_containing(text: str, needle: str) -> str:
    """Trả dòng đầu tiên chứa `needle` (dùng làm `exact_text` bằng chứng `dom_text`)."""
    for line in str(text or "").splitlines():
        if needle and needle.casefold() in line.casefold():
            return line.strip()
    return ""
