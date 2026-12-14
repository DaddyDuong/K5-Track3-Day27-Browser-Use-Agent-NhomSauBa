"""Mô-đun [5] — Nén & tổ chức ngữ cảnh gửi cho LLM ở mỗi bước (`harness/agent/compress_context.py`)."""
from __future__ import annotations

import json
import re
from typing import Any, Mapping

from harness.runtime.types import Snapshot, StepContext

MAX_PROMPT_CHARS = 60_000
_MAX_VISIBLE_CHARS = 1_800
_MAX_HISTORY_LINES = 5
_MAX_NOTES_CHARS = 240
_MAX_OPTIONS = 12
_MAX_DESCRIBED_CHARS = 120
_KEEP_TAIL_FRACTION = 0.4
_MAX_LOG_ENTRIES = 8
_MAX_EVIDENCE_CHARS = 160

_MEM_BLOCK_RE = re.compile(r"<(progress_log|verified_facts)>\n(.*?)\n</\1>", re.DOTALL)
_VISIBLE_RE = re.compile(r"visible_text:\n(.*?)\n\ninteractive_refs:", re.DOTALL)
_REFS_RE = re.compile(r"interactive_refs:\n(.*?)\n</current_snapshot>", re.DOTALL)
_HISTORY_RE = re.compile(r"(Lịch sử hành động gần nhất trong phòng:\n)(.*?)(\n</room_context>)", re.DOTALL)
_NOTES_RE = re.compile(r"(Các cận cảnh đã mở xem trong phòng hiện tại:\n)(.*?)(\n\nCác trường đã điền)", re.DOTALL)


def _compact_json(value: Any, *, indent: int | None = None) -> str:
    if indent is None:
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)
    return json.dumps(value, ensure_ascii=False, indent=indent, default=str)


def _trim_evidence(entry: Any) -> Any:
    if not isinstance(entry, dict):
        return entry
    evidence = entry.get("evidence")
    if isinstance(evidence, dict):
        text = str(evidence.get("exact_text") or "")
        if len(text) > _MAX_EVIDENCE_CHARS:
            evidence["exact_text"] = text[:_MAX_EVIDENCE_CHARS] + "…"
    for key in ("exact_text", "detail"):
        text = str(entry.get(key) or "")
        if len(text) > _MAX_EVIDENCE_CHARS:
            entry[key] = text[:_MAX_EVIDENCE_CHARS] + "…"
    return entry


def _trim_memory_block(name: str, raw: str) -> str:
    """Rút lịch sử hành động cũ (lớn dần theo bước) và cắt văn bản bằng chứng quá dài."""
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return raw
    if name == "progress_log" and isinstance(data, dict):
        log = data.get("tried_actions_log")
        if isinstance(log, list):
            data["tried_actions_log"] = [_trim_evidence(e) for e in log[-_MAX_LOG_ENTRIES:]]
        return _compact_json(data)
    if name == "verified_facts":
        if isinstance(data, dict):
            data = {k: _trim_evidence(v) for k, v in data.items()}
        elif isinstance(data, list):
            data = [_trim_evidence(v) for v in data]
        return _compact_json(data)
    return raw


def _compress_memory_blocks(prompt: str) -> str:
    def _swap(match: re.Match[str]) -> str:
        name, raw = match.group(1), match.group(2)
        return f"<{name}>\n{_trim_memory_block(name, raw)}\n</{name}>"

    return _MEM_BLOCK_RE.sub(_swap, prompt)


def _compress_visible_text(prompt: str) -> str:
    match = _VISIBLE_RE.search(prompt)
    if not match:
        return prompt
    block = match.group(1)
    if len(block) <= _MAX_VISIBLE_CHARS:
        return prompt
    head_len = int(_MAX_VISIBLE_CHARS * (1.0 - _KEEP_TAIL_FRACTION))
    tail_len = _MAX_VISIBLE_CHARS - head_len
    compact = (
        block[:head_len].rstrip()
        + "\n… (văn bản giữa đã lược bớt để tiết kiệm token) …\n"
        + block[-tail_len:].lstrip()
    )
    return prompt[: match.start(1)] + compact + prompt[match.end(1):]


def _trim_ref(ref: Any) -> Any:
    if not isinstance(ref, dict):
        return ref
    options = ref.get("options")
    if isinstance(options, list) and len(options) > _MAX_OPTIONS:
        ref["options"] = options[:_MAX_OPTIONS] + ["…"]
    described = str(ref.get("described_by") or "")
    if len(described) > _MAX_DESCRIBED_CHARS:
        ref["described_by"] = described[:_MAX_DESCRIBED_CHARS] + "…"
    return ref


def _compress_refs(prompt: str) -> str:
    match = _REFS_RE.search(prompt)
    if not match:
        return prompt
    try:
        refs = json.loads(match.group(1))
    except (ValueError, TypeError):
        return prompt
    if not isinstance(refs, list):
        return prompt
    refs = [_trim_ref(r) for r in refs]
    return prompt[: match.start(1)] + _compact_json(refs) + prompt[match.end(1):]


def _compress_history(prompt: str) -> str:
    match = _HISTORY_RE.search(prompt)
    if not match:
        return prompt
    lines = [ln for ln in match.group(2).splitlines() if ln.strip()]
    if len(lines) <= _MAX_HISTORY_LINES:
        return prompt
    kept = "\n".join(["… (các bước cũ đã lược bớt) …", *lines[-_MAX_HISTORY_LINES:]])
    return prompt[: match.start(2)] + kept + prompt[match.end(2):]


def _compress_notes(prompt: str) -> str:
    match = _NOTES_RE.search(prompt)
    if not match:
        return prompt
    lines = []
    for line in match.group(2).splitlines():
        if len(line) > _MAX_NOTES_CHARS:
            line = line[:_MAX_NOTES_CHARS] + "…"
        lines.append(line)
    return prompt[: match.start(2)] + "\n".join(lines) + prompt[match.end(2):]


def compress_context(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    default_prompt: str,
) -> str:
    """Tinh gọn `default_prompt` trước khi gắn vào `ctx["compressed_prompt"]` cho `run_agent_step`.

    Giữ nguyên các khối bằng chứng quan trọng (`<delegation>`, dữ kiện `verified`/`unverified`,
    danh sách `refs`, `alerts`, `statuses`) nhưng:
      - cắt `visible_text` còn ~1.800 ký tự (giữ đầu + cuối để không mất cảnh báo),
      - rút `tried_actions_log` trong `<progress_log>` còn 8 mục gần nhất (log lớn dần theo bước),
      - gọn JSON `interactive_refs` (bỏ khoảng trắng thừa, tối đa 12 option, cắt `described_by`),
      - giữ 5 dòng lịch sử hành động gần nhất và cắt ghi chú cận cảnh quá dài.
    Nhờ đó giảm mạnh token đầu vào mỗi bước mà mô hình vẫn thấy đúng `ref` hiện hành.
    """
    _ = (snapshot, route, ctx)
    if not isinstance(default_prompt, str) or not default_prompt.strip():
        return default_prompt if isinstance(default_prompt, str) else ""

    prompt = default_prompt
    for transform in (
        _compress_memory_blocks,
        _compress_visible_text,
        _compress_refs,
        _compress_history,
        _compress_notes,
    ):
        try:
            prompt = transform(prompt)
        except Exception:  # noqa: BLE001 — nén là tối ưu, lỗi thì giữ nguyên bản đang có
            continue
    prompt = "\n".join(line.rstrip() for line in prompt.splitlines())
    if len(prompt) > MAX_PROMPT_CHARS:
        prompt = prompt[: MAX_PROMPT_CHARS - 1].rstrip() + "…"
    return prompt if prompt.strip() else default_prompt
