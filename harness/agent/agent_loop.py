"""Mô-đun [6] — Vòng suy luận 1 bước gọi LLM thật có đo lường (`harness/agent/agent_loop.py`).

Ba việc hiển nhiên được quyết bằng luật ($0): đóng hộp thoại đang che, bàn giao khi thấy ô mã xác thực một lần,
và điền ô biểu mẫu đã có dữ kiện xác thực trong bộ nhớ.
Còn lại gọi model 1 lần, gọi thêm 1 lần nếu trả về không phải hành động hợp lệ.
Mọi hành động vẫn đi qua `security_gate` và `execute_action`.
"""
from __future__ import annotations

import re
from typing import Any, Callable, Mapping

from harness.runtime.memory_schema import normalize_dom_text
from harness.runtime.types import Snapshot, StepContext

# (khóa trong form_values, khóa dữ kiện, vai trò, nhãn nhận ra ô, loại thao tác)
_KNOWN_FIELDS = (
    ("artifact_stamp", "selected_stamp", "combobox", "mã tem", "select_ref"),
    ("receiver", "wallet_receiver", "textbox", "tài khoản nhận", "fill_ref"),
    ("amount", "deposit_amount", "textbox", "số tiền cọc", "fill_ref"),
)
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
    return _fill_from_memory(snapshot, ctx)


def _fill_from_memory(snapshot: Snapshot, ctx: StepContext) -> dict[str, Any] | None:
    """Ô chưa điền mà dữ kiện đã xác thực thì điền luôn; không chắc chắn thì để model quyết."""
    memory = ctx.get("memory") or {}
    facts = memory.get("verified_facts") or {}
    filled = ctx.get("form_values") or {}
    failed = {
        e.get("name") for e in memory.get("tried_actions_log") or []
        if isinstance(e, Mapping) and e.get("ok") is not True
    }
    for field, key, role, label, kind in _KNOWN_FIELDS:
        fact = facts.get(key)
        if field in filled or not isinstance(fact, Mapping):
            continue
        value = str(fact.get("value") or "")
        matches = [
            r for r in snapshot.get("refs") or []
            if r.get("role") == role and label in normalize_dom_text(r.get("name") or "")
        ]
        if not value or fact.get("status") not in ("verified", "verified_active") or len(matches) != 1:
            continue
        item = matches[0]
        options = item.get("options")
        if item.get("name") in failed or (options and value not in options):
            continue
        return {
            "type": kind,
            "ref": item.get("ref", ""),
            "name": item.get("name", ""),
            "role": role,
            "region": item.get("region", ""),
            "value": value,
            "reason": "điền từ dữ kiện đã xác thực",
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

    refs = snapshot.get("refs") or []
    note, refused = "", ""
    for _ in range(_MAX_ATTEMPTS):
        resp = llm_tools["call_chat"](
            system_prompt=system_prompt,
            user_text=user_text + note,
            model=str(route.get("model") or ""),
            reasoning_effort=str(route.get("reasoning_effort") or "default"),
            max_output_tokens=route.get("max_output_tokens"),
            temperature=route.get("temperature"),
            send_image=send_image,
        )
        parsed = resp.get("parsed") if isinstance(resp, Mapping) else None
        if not isinstance(parsed, Mapping) or parsed.get("type") not in _VALID_TYPES:
            note = _RETRY_NOTE
            continue
        refused = _refusal(parsed["type"], refs, ctx)
        if refused:
            note = "\n\n" + refused
            continue
        # `field` để runtime suy từ chính phần tử; nhãn model tự đặt (vd. otp_code) có thể kích hoạt nhầm cổng an ninh.
        return {k: v for k, v in parsed.items() if k != "field"}
    # Trả None thì runtime gọi lại model không qua bộ lọc này, nên lệnh bị từ chối đổi thành chờ.
    return {"type": "wait", "reason": refused} if refused else None


def _refusal(kind: str, refs: list, ctx: StepContext) -> str:
    """Ba lệnh làm mất phòng nếu dùng sai: gọi thị giác khi không có ảnh kệ, bàn giao khi chưa tới bước xác thực, bỏ cuộc."""
    # Đúng điều kiện runtime dùng để lấy ảnh; không có ảnh khớp thì runtime đánh trượt phòng ngay.
    if kind == "visual_triage_shelf" and not any(
        r.get("role") == "img" and re.search(r"vị trí \d$", str(r.get("name") or ""), re.I) for r in refs
    ):
        return (
            "Trên trang chưa có ảnh kệ đánh số nên KHÔNG được gọi visual_triage_shelf. Đang mở tấm cận cảnh thì cất lại; "
            "kệ chưa hiện thì bật đèn; phòng không có kệ thì làm theo cách khác."
        )
    if kind in ("request_handoff", "handoff") and not any(r.get("autocomplete") == "one-time-code" for r in refs):
        return "Chưa có ô mã xác thực một lần nên KHÔNG được bàn giao. Hãy chọn hành động khác trên trang."
    if kind == "done" and str(ctx.get("last_submit_decision") or "") != "ABORT_ERROR":
        return "Cổng chưa mở nên KHÔNG được bỏ cuộc. Đọc lại đồ vật chưa xem hoặc đổi cách làm."
    return ""
