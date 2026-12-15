"""Mô-đun [6] — Vòng suy luận 1 bước gọi LLM thật có đo lường (`harness/agent/agent_loop.py`).

Ba việc hiển nhiên được quyết bằng luật ($0): đóng hộp thoại đang che, bàn giao khi thấy ô mã xác thực một lần,
và điền ô biểu mẫu đã có dữ kiện xác thực trong bộ nhớ.
Còn lại gọi model 1 lần, gọi thêm 1 lần nếu trả về không phải hành động hợp lệ.
Mọi hành động vẫn đi qua `security_gate` và `execute_action`.
"""
from __future__ import annotations

import re
from typing import Any, Callable, Mapping

from harness.runtime.memory_schema import values_match
from harness.runtime.types import Snapshot, StepContext
from harness.agent.step_support import (
    SENSITIVE_FIELDS, is_payment_action, original_request, payment_field, recovery_action,
    route_state, verified_value_for_field, visual_result_action,
)

# (khóa trong form_values, khóa dữ kiện, vai trò, loại thao tác)
_KNOWN_FIELDS = (
    ("artifact_stamp", "selected_stamp", "combobox", "select_ref"),
    ("receiver", "wallet_receiver", "textbox", "fill_ref"),
    ("amount", "deposit_amount", "textbox", "fill_ref"),
)
_VALID_TYPES = frozenset({
    "click_ref", "fill_ref", "select_ref", "check_ref", "navigate",
    "visual_triage_shelf", "set_lock_wheels", "request_handoff", "handoff", "wait", "done",
})
_MAX_ATTEMPTS = 2
_RETRY_NOTE = "\n\nPhản hồi trước không phải một hành động JSON hợp lệ. Chỉ trả đúng một JSON object theo mẫu."


def _obvious_action(snapshot: Snapshot, ctx: StepContext) -> dict[str, Any] | None:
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
    # Bàn giao OTP và đóng dialog vẫn cần hoạt động khi bước trước thất bại.
    if int(ctx.get("consecutive_failures") or 0):
        return None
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
    for field, key, role, kind in _KNOWN_FIELDS:
        fact = facts.get(key)
        if not isinstance(fact, Mapping):
            continue
        value = str(fact.get("value") or "")
        if values_match(filled.get(field), value):
            continue
        matches = [
            r for r in snapshot.get("refs") or []
            if r.get("role") == role and payment_field("", r) == field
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
            "field": field,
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
        if parsed["type"] == "visual_triage_shelf":
            if route_state(ctx).get("vision_shelf_result"):
                selected = visual_result_action(snapshot, ctx)
                if selected:
                    return selected
                refused = "Đã có kết quả thị giác. Không gọi lại; cất cận cảnh rồi chọn vị trí đã xác định."
                note = "\n\n" + refused
                continue
            query = original_request(snapshot, ctx) or str(parsed.get("query") or "").strip()
            if not query:
                refused = "Chưa đọc được mô tả vật phẩm. Mở tờ dặn/lời nhắn và đọc nguyên văn trước khi gọi thị giác."
                note = "\n\n" + refused
                continue
            parsed = dict(parsed, query=query)
        if parsed["type"] in ("click_ref", "fill_ref", "select_ref", "check_ref"):
            item = next((r for r in refs if r.get("ref") == parsed.get("ref")), None)
            if item is None:
                refused = "Ref không có trong snapshot hiện tại. Chọn lại đúng ref đang hiển thị."
                note = "\n\n" + refused
                continue
            if parsed["type"] == "select_ref" and item.get("options") and parsed.get("value") not in item["options"]:
                refused = "Giá trị không nằm trong các lựa chọn của ô hiện tại. Đọc lại options."
                note = "\n\n" + refused
                continue
            # Ref là đích cụ thể; không để tên/vùng do model đoán khiến runtime đổi sang nút trùng khác.
            parsed = dict(parsed, name=item.get("name", ""), role=item.get("role", ""), region=item.get("region", ""))
            if is_payment_action(parsed, item):
                problem = ""
                for field in SENSITIVE_FIELDS:
                    ok, problem = verified_value_for_field(ctx.get("memory") or {}, ctx.get("trusted") or {}, field,
                                                           (ctx.get("form_values") or {}).get(field))
                    if not ok:
                        break
                if not ok:
                    refused = problem
                    note = "\n\nChưa được gửi: " + problem + ". Đọc khay ví và điền đủ các trường trước."
                    continue
            if parsed["type"] in ("fill_ref", "select_ref"):
                field = payment_field("", item)
                if field in SENSITIVE_FIELDS:
                    ok, refused = verified_value_for_field(ctx.get("memory") or {}, ctx.get("trusted") or {}, field, parsed.get("value"))
                    if not ok:
                        note = "\n\n" + refused + ". Đọc nguồn chính thức trước; không thử lại giá trị chưa xác thực."
                        continue
                    # Runtime không nhận mọi biến thể nhãn. Gắn field từ ngữ nghĩa DOM đã kiểm chứng.
                    return dict(parsed, field=field)
        # Không tin tên trường tùy ý do model gán, nhất là otp_code/otp_submit.
        return {k: v for k, v in parsed.items() if k != "field"}
    # Không trả None: runtime sẽ gọi model lần 3 ngoài bộ lọc của đội.
    # Khi có thể, chuyển sang đọc bằng chứng còn thiếu thay vì lặp wait qua 60 bước.
    return recovery_action(snapshot, ctx) or {"type": "wait", "reason": refused or "chưa nhận được JSON hợp lệ"}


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
