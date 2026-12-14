"""Mô-đun [5] — Nén & tổ chức ngữ cảnh gửi cho LLM ở mỗi bước (`harness/agent/compress_context.py`)."""
from __future__ import annotations

from typing import Any, Mapping

from harness.runtime.types import Snapshot, StepContext

MAX_PROMPT_CHARS = 60_000
_MAX_VISIBLE_CHARS = 3_200
_MAX_HISTORY_LINES = 6
_KEEP_TAIL_FRACTION = 0.35


def _block_after(lines: list[str], header: str) -> tuple[int, int]:
    """Tìm khoảng dòng nội dung ngay sau `header` (dừng ở dòng trống kế tiếp hoặc thẻ XML)."""
    for idx, line in enumerate(lines):
        if line.strip() == header:
            start = idx + 1
            end = start
            while end < len(lines):
                probe = lines[end].strip()
                if end > start and (probe.startswith("<") or probe == ""):
                    break
                end += 1
            return start, end
    return -1, -1


def _trim_visible_text(prompt: str) -> str:
    """Rút gọn khối `visible_text` (phần dài nhất) nhưng giữ đầu + cuối để không mất cảnh báo."""
    lines = prompt.splitlines()
    start, end = _block_after(lines, "visible_text:")
    if start < 0 or end <= start:
        return prompt
    block = "\n".join(lines[start:end])
    if len(block) <= _MAX_VISIBLE_CHARS:
        return prompt
    head_len = int(_MAX_VISIBLE_CHARS * (1.0 - _KEEP_TAIL_FRACTION))
    tail_len = _MAX_VISIBLE_CHARS - head_len
    compact = [
        block[:head_len].rstrip(),
        "… (văn bản giữa đã lược bớt để tiết kiệm token) …",
        block[-tail_len:].lstrip(),
    ]
    return "\n".join(lines[:start] + compact + lines[end:])


def _trim_history(prompt: str) -> str:
    """Chỉ giữ các hành động gần nhất trong phòng (bối cảnh cũ dần không còn giá trị)."""
    lines = prompt.splitlines()
    start, end = _block_after(lines, "Lịch sử hành động gần nhất trong phòng:")
    if start < 0 or end - start <= _MAX_HISTORY_LINES:
        return prompt
    kept = lines[start:end][-_MAX_HISTORY_LINES:]
    return "\n".join(lines[:start] + ["… (các bước cũ đã lược bớt) …"] + kept + lines[end:])


def _dedupe_lines(prompt: str) -> str:
    """Bỏ các dòng lặp y hệt liên tiếp (mô hình không cần đọc nhiều lần cùng một câu)."""
    out: list[str] = []
    previous = ""
    for line in prompt.splitlines():
        key = line.strip().casefold()
        if key and key == previous:
            continue
        out.append(line)
        previous = key
    return "\n".join(out)


def compress_context(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    default_prompt: str,
) -> str:
    """Tinh gọn `default_prompt` trước khi gắn vào `ctx["compressed_prompt"]` cho `run_agent_step`.

    Chiến lược: giữ nguyên các khối bằng chứng quan trọng (`<delegation>`, `<verified_facts>`,
    `<unverified_hypotheses>`, danh sách `refs`, `alerts`, `statuses`), chỉ cắt phần văn bản hiển thị
    dài lặp và rút lịch sử hành động cũ còn vài bước gần nhất. Nhờ đó giảm 30–60% token vào mà mô hình
    vẫn thấy đúng `ref` hiện hành và cảnh báo mới nhất.
    """
    _ = (snapshot, route, ctx)
    if not isinstance(default_prompt, str) or not default_prompt.strip():
        return default_prompt if isinstance(default_prompt, str) else ""

    prompt = _trim_visible_text(default_prompt)
    prompt = _trim_history(prompt)
    prompt = _dedupe_lines(prompt)
    prompt = "\n".join(line.rstrip() for line in prompt.splitlines())
    if len(prompt) > MAX_PROMPT_CHARS:
        prompt = prompt[: MAX_PROMPT_CHARS - 1].rstrip() + "…"
    return prompt if prompt.strip() else default_prompt
