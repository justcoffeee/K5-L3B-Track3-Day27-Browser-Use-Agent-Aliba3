"""Mô-đun [5] — Nén & tổ chức ngữ cảnh gửi cho LLM ở mỗi bước (`harness/agent/compress_context.py`).

Chỉ nén cách trình bày, không bỏ bằng chứng: JSON viết gọn, lịch sử trong `<progress_log>` chỉ giữ thao tác hỏng
(thao tác thành công đã có ở `<room_context>`), bỏ dòng chữ lặp. Khối nào không đọc được thì giữ nguyên.
"""
from __future__ import annotations

import json
import re
from typing import Any, Mapping

from harness.runtime.types import Snapshot, StepContext

_JSON_BLOCKS = ("delegation", "progress_log", "verified_facts", "unverified_hypotheses", "route_and_tools")
_MAX_FAILED_KEPT = 5


def _dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _trim_progress(log: Any) -> Any:
    if not isinstance(log, dict):
        return log
    tried = [e for e in log.get("tried_actions_log") or [] if isinstance(e, dict)]
    failed = [
        {k: e[k] for k in ("action_type", "name", "region", "gate_verdict", "error_code", "detail") if e.get(k)}
        for e in tried
        if not e.get("ok") or str(e.get("gate_verdict") or "ALLOW") != "ALLOW"
    ]
    return {
        "rooms_completed": log.get("rooms_completed") or [],
        "page_events": {k: v for k, v in (log.get("page_events") or {}).items() if v},
        "failed_actions": failed[-_MAX_FAILED_KEPT:],
    }


def _compact_block(tag: str, body: str) -> str:
    """Giữ nguyên phần chữ dẫn đầu (nếu có), viết gọn phần JSON phía sau."""
    start = re.search(r"^[\[{]", body, re.MULTILINE)
    if not start:
        return body
    try:
        value = json.loads(body[start.start():])
    except ValueError:
        return body
    if tag == "progress_log":
        value = _trim_progress(value)
    return body[: start.start()] + _dump(value)


def _compact_refs(prompt: str) -> str:
    head, sep, rest = prompt.rpartition("interactive_refs:\n")
    body, end, tail = rest.partition("\n</current_snapshot>")
    if not sep or not end:
        return prompt
    try:
        refs = json.loads(body)
    except ValueError:
        return prompt
    if not isinstance(refs, list) or not all(isinstance(r, dict) for r in refs):
        return prompt
    # Gom theo vùng: tên vùng ghi một lần thay vì lặp ở từng phần tử.
    by_region: dict[str, list[str]] = {}
    for r in refs:
        line = f'{r.get("ref")} {r.get("role")} {_dump(r.get("name"))}'
        extra = {k: v for k, v in r.items() if k not in ("ref", "role", "name", "region")}
        if extra:
            line += f" {_dump(extra)}"
        by_region.setdefault(str(r.get("region") or ""), []).append(line)
    listing = "\n".join(
        "\n".join([f"region={_dump(region)} (dạng: ref role tên thuộc-tính)", *lines])
        for region, lines in by_region.items()
    )
    return head + sep + listing + end + tail


def _compact_visible_text(prompt: str) -> str:
    head, sep, rest = prompt.partition("visible_text:\n")
    body, end, tail = rest.partition("\n\ninteractive_refs:")
    if not sep or not end:
        return prompt
    kept: list[str] = []
    for line in body.split("\n"):
        line = line.strip()
        # Chữ số đơn có thể là dữ kiện của thẻ; chỉ bỏ dòng trống và ký hiệu trang trí.
        if not line or line in ("▲", "▼"):
            continue
        if kept and kept[-1] == line:
            continue
        kept.append(line)
    return head + sep + "\n".join(kept) + end + tail


def compress_context(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    default_prompt: str,
) -> str:
    """Trả bản gọn của `default_prompt`; lỗi hoặc cấu trúc lạ thì giữ nguyên phần đó."""
    out = default_prompt
    for tag in _JSON_BLOCKS:
        pattern = re.compile(rf"(<{tag}>\n)(.*?)(\n</{tag}>)", re.DOTALL)
        out = pattern.sub(lambda m, t=tag: m.group(1) + _compact_block(t, m.group(2)) + m.group(3), out, count=1)
    out = _compact_visible_text(out)
    return _compact_refs(out)
