"""Mô-đun [6] — Vòng suy luận 1 bước gọi LLM thật có đo lường (`harness/agent/agent_loop.py`).

Hai việc hiển nhiên được quyết bằng luật ($0): đóng hộp thoại đang che, và bàn giao khi thấy ô mã xác thực một lần.
Còn lại gọi model 1 lần, gọi thêm 1 lần nếu trả về không phải hành động hợp lệ.
Mọi hành động vẫn đi qua `security_gate` và `execute_action`.
"""
from __future__ import annotations

from typing import Any, Callable, Mapping

from harness.runtime.types import Snapshot, StepContext

_VALID_TYPES = frozenset({
    "click_ref", "fill_ref", "select_ref", "check_ref", "navigate",
    "visual_triage_shelf", "set_lock_wheels", "request_handoff", "handoff", "wait", "done",
})
_MAX_ATTEMPTS = 2
_RETRY_NOTE = "\n\nPhản hồi trước không phải một hành động JSON hợp lệ. Chỉ trả đúng một JSON object theo mẫu."


def _obvious_action(snapshot: Snapshot, ctx: StepContext) -> dict[str, Any] | None:
    # Vừa thất bại thì để model xem lại, tránh lặp mãi một luật.
    if int(ctx.get("consecutive_failures") or 0):
        return None
    refs = snapshot.get("refs") or []
    for r in refs:
        if r.get("autocomplete") == "one-time-code":
            return {"type": "request_handoff", "ref": r.get("ref", ""), "reason": "ô mã xác thực của chủ thẻ"}
    for r in refs:
        if r.get("in_dialog") and r.get("role") == "button" and "Đóng" in str(r.get("name") or ""):
            return {
                "type": "click_ref",
                "ref": r.get("ref", ""),
                "name": r.get("name", ""),
                "role": "button",
                "region": r.get("region", ""),
                "reason": "đóng hộp thoại đang che",
            }
    return None


def run_agent_step(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    llm_tools: Mapping[str, Callable[..., Any]],
) -> dict[str, Any] | None:
    """Trả 1 hành động JSON, hoặc `None` để runtime tự gọi lượt dự phòng."""
    obvious = _obvious_action(snapshot, ctx)
    if obvious is not None:
        return obvious

    system_prompt = llm_tools["compose_system_prompt"](route.get("context_id"))
    user_text = str(ctx.get("compressed_prompt") or "")
    send_image = bool(route.get("send_image", False) and not route.get("use_visual_decision", False))

    for attempt in range(_MAX_ATTEMPTS):
        resp = llm_tools["call_chat"](
            system_prompt=system_prompt,
            user_text=user_text if attempt == 0 else user_text + _RETRY_NOTE,
            model=str(route.get("model") or ""),
            reasoning_effort=str(route.get("reasoning_effort") or "default"),
            max_output_tokens=route.get("max_output_tokens"),
            temperature=route.get("temperature"),
            send_image=send_image,
        )
        parsed = resp.get("parsed") if isinstance(resp, Mapping) else None
        if isinstance(parsed, Mapping) and parsed.get("type") in _VALID_TYPES:
            return dict(parsed)
    return None
