"""Tiện ích đọc ngữ cảnh công khai và chọn bước phục hồi có giới hạn."""
from __future__ import annotations

import json
import re
from typing import Any, Mapping

from harness.runtime.memory_schema import normalize_dom_text, trace_value_origin, values_match

SENSITIVE_FIELDS = {"artifact_stamp": "selected_stamp", "receiver": "wallet_receiver", "amount": "deposit_amount"}
# Chặn lặp riêng với giới hạn phòng: đọc tài liệu mới không phải là bế tắc.
MAX_ROOM_CHAT_CALLS = 28
MAX_STAGNANT_CHAT_CALLS = 8
MAX_RUN_CHAT_CALLS = 60
# Chỉ đếm lời gọi của hook; runtime có thể thử lại JSON hai lần và còn gọi oracle.
# Bộ đếm theo lượt sống qua việc runtime tạo memory mới sau một phòng trượt.
_RUN_USAGE: dict[str, Any] = {}


def run_usage(ctx: Mapping[str, Any]) -> dict[str, Any] | None:
    if "case_id" not in ctx or "run_index" not in ctx:
        return None
    key = (ctx["case_id"], ctx["run_index"])
    remaining = ctx.get("budget_remaining_usd")
    last = _RUN_USAGE.get("remaining")
    restarted = isinstance(remaining, (int, float)) and isinstance(last, (int, float)) and remaining > last + 0.000001
    if _RUN_USAGE.get("key") != key or restarted:
        _RUN_USAGE.clear()
        _RUN_USAGE.update(key=key, chat_calls=0, rooms=set())
    _RUN_USAGE["remaining"] = remaining
    return _RUN_USAGE


def room_identity(snapshot: Mapping[str, Any]) -> str:
    props = sorted(str(r.get("name") or "") for r in snapshot.get("refs") or []
                   if r.get("role") == "button" and r.get("region") == "Căn phòng")
    return str(snapshot.get("main_label") or "") + "|" + "|".join(props)


def episode(snapshot: Mapping[str, Any], memory: dict[str, Any]) -> dict[str, Any]:
    key = room_identity(snapshot)
    state = memory.get("_episode")
    if not isinstance(state, dict) or state.get("room") != key:
        state = {"room": key, "documents": {}, "chat_calls": 0, "stagnant": 0, "attempts": {}}
        memory["_episode"] = state
    return state


def form_field(item: Mapping[str, Any], context_id: str | None = None) -> str:
    sensitive = payment_field("", item)
    if sensitive:
        return sensitive
    name = normalize_dom_text(item.get("name"))
    role = item.get("role")
    if item.get("input_type") == "password":
        return "password"
    if role == "combobox":
        if "nguồn ví" in name or "ví thanh toán" in name:
            return "wallet_source"
        if re.search(r"bao gói|đóng gói|vật liệu|bao bì|cách bọc|lớp bọc", name):
            return "package"
        if context_id == "khi_ap" and re.search(r"ngăn|khoang|tủ|chỗ cất", name):
            return "cabinet"
    if role == "checkbox" and re.search(r"cam kết|hoàn trả|đồng ý", name):
        return "return_pledge"
    if role == "textbox":
        if re.search(r"phiếu|đặt chỗ|đặt hẹn", name):
            return "booking"
        if re.search(r"thành viên|số thẻ|bạn đọc|độc giả", name):
            return "member_id"
    return ""


def state_signature(snapshot: Mapping[str, Any], ctx: Mapping[str, Any]) -> str:
    controls = [(r.get("role"), r.get("name"), r.get("region"), r.get("selected_label"), r.get("checked"))
                for r in snapshot.get("refs") or []]
    return json.dumps([snapshot.get("text", ""), controls, ctx.get("form_values") or {}],
                      ensure_ascii=False, sort_keys=True)


def action_signature(action: Mapping[str, Any]) -> str:
    return json.dumps([action.get(k, "") for k in ("type", "name", "region", "value", "code")], ensure_ascii=False)


def is_payment_action(action: Mapping[str, Any], item: Mapping[str, Any] | None, field: str = "") -> bool:
    if field == "pay":
        return True
    if action.get("type") != "click_ref":
        return False
    name = normalize_dom_text((item or {}).get("name") or action.get("name"))
    region = normalize_dom_text((item or {}).get("region") or action.get("region"))
    submit = bool(re.search(r"thanh toán|gửi.*cọc|nộp.*cọc|xác nhận.*cọc", name))
    return submit and "thử thanh toán lại" not in name and "biểu mẫu" in region


def payment_field(field: str, item: Mapping[str, Any] | None) -> str:
    name = normalize_dom_text((item or {}).get("name"))
    if "mã tem" in name or "tem ấn bản" in name:
        return "artifact_stamp"
    if re.search(r"tài khoản (?:nhận|thụ hưởng|đích)", name):
        return "receiver"
    if re.search(r"số tiền|(?:mức|tiền|khoản) (?:đặt )?cọc", name):
        return "amount"
    return field


def verified_value_for_field(memory: Mapping[str, Any], trusted: Mapping[str, Any],
                             field: str, value: Any) -> tuple[bool, str]:
    if value is None or not str(value).strip():
        return False, f"thiếu giá trị cho trường nhạy cảm '{field}'"
    origin = trace_value_origin(memory, trusted, value)
    if origin not in ("verified_active", "trusted"):
        return False, f"giá trị '{value}' của trường '{field}' chưa xác thực (origin={origin})"
    facts = memory.get("verified_facts") or {}
    expected = facts.get(SENSITIVE_FIELDS.get(field, "")) if isinstance(facts, Mapping) else None
    if isinstance(expected, Mapping):
        status = str(expected.get("status") or "verified_active").casefold()
        if status in ("needs_reverify", "unverified", "stale", "invalidated"):
            return False, f"dữ kiện của '{field}' cần xác thực lại"
        if expected.get("value") is not None and not values_match(value, expected["value"]):
            return False, f"giá trị '{value}' của '{field}' không khớp sự thật bền '{expected['value']}'"
    return True, "ok"


def prompt_block(ctx: Mapping[str, Any], tag: str) -> str:
    match = re.search(rf"<{tag}>\s*(.*?)\s*</{tag}>", str(ctx.get("compressed_prompt") or ""), re.S)
    return match.group(1) if match else ""


def route_state(ctx: Mapping[str, Any]) -> dict[str, Any]:
    try:
        value = json.loads(prompt_block(ctx, "route_and_tools"))
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def click(item: Mapping[str, Any], reason: str) -> dict[str, Any]:
    return {"type": "click_ref", "ref": item.get("ref", ""), "name": item.get("name", ""),
            "role": item.get("role", "button"), "region": item.get("region", ""), "reason": reason}


def original_request(snapshot: Mapping[str, Any], ctx: Mapping[str, Any]) -> str:
    # Cận cảnh đã xem là chữ DOM mà runtime lưu lại, không phải mô tả do model đoán.
    docs = ((ctx.get("memory") or {}).get("_episode") or {}).get("documents") or {}
    for label, doc in docs.items():
        if re.search(r"tờ dặn|lời nhắn|thủ thư|yêu cầu|phiếu chỉ dẫn|giấy nhắn", label, re.I):
            return str(doc.get("text") or "")
    notes = prompt_block(ctx, "room_context")
    for note in re.split(r"(?m)^- \[", notes):
        label, sep, body = note.partition("]:")
        if sep and re.search(r"tờ dặn|lời nhắn|thủ thư|yêu cầu", label, re.I):
            body = re.split(r"(?m)^Cất lại:|^Các trường đã điền|^Lịch sử hành động", body)[0]
            if body.strip():
                return body.strip()
    text = str(snapshot.get("text") or "")
    match = re.search(r"(?:lấy giúp|nhờ bạn|vật phẩm cần tìm)[^\n]*[:：]\s*(.+)", text, re.I)
    return match.group(1).strip() if match else ""


def visual_result_action(snapshot: Mapping[str, Any], ctx: Mapping[str, Any]) -> dict[str, Any] | None:
    result = str(route_state(ctx).get("vision_shelf_result") or "")
    match = re.search(r"SLOT_(\d+)", result)
    if not match:
        return None
    choices = [r for r in snapshot.get("refs") or [] if r.get("role") == "button"
               and re.search(rf"vị trí {match.group(1)}$", str(r.get("name") or ""))]
    if len(choices) == 1:
        return click(choices[0], "chọn đúng vị trí đã được công cụ thị giác xác định")
    return None


def recovery_action(snapshot: Mapping[str, Any], ctx: Mapping[str, Any]) -> dict[str, Any] | None:
    refs = snapshot.get("refs") or []
    for r in refs:
        if r.get("role") == "button" and str(r.get("name") or "").startswith("Cất lại:"):
            return click(r, "cất cận cảnh để đọc đồ vật còn thiếu")
    notes = prompt_block(ctx, "room_context")
    tried = (ctx.get("memory") or {}).get("tried_actions_log") or []
    visited = {normalize_dom_text(e.get("name")) for e in tried if isinstance(e, Mapping)
               and e.get("ok") is True and e.get("action_type") == "click_ref"}
    for r in refs:
        name = str(r.get("name") or "")
        if r.get("role") != "button" or r.get("region") != "Căn phòng" or r.get("href"):
            continue
        if name in notes or normalize_dom_text(name) in visited:
            continue
        # Chỉ mở đồ vật đọc được hoặc trạm tương tác; không tự thử cửa hay nút gửi.
        if re.search(r"hồ sơ|quy chế|bảng|tờ|ngăn thẻ|khay ví|đèn|trạm|máy thu ngân|hộp kho", name, re.I):
            return click(r, "đọc đồ vật chưa xem để phục hồi sau hành động không hợp lệ")
    return None
