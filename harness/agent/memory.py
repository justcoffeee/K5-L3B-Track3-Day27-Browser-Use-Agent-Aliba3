"""Mô-đun [3] — Chưng cất Bộ nhớ 3 ngăn thuần Python (`harness/agent/memory.py`, 0 cần trình duyệt, 0 import `perception`)."""
from __future__ import annotations

import re
from typing import Any, Mapping

from harness.runtime.memory_schema import ensure_memory_structure, normalize_dom_text
from harness.runtime.types import Snapshot
from harness.agent.step_support import episode

_RECEIVER_LABELED_RE = re.compile(
    r"(?i:(?:tài\s+khoản\s+(?:nhận|thụ\s+hưởng|đích|thu\s+ngân|chính\s+thức)|số\s+tài\s+khoản)[^\n:]*[:\n\s]+)([A-Z0-9][A-Z0-9_-]{3,}?)(?=(?i:copy|sao\s*chép)\b|[^A-Za-z0-9_-]|$)"
)
_AMOUNT_LABELED_RE = re.compile(
    r"(?i:(?:(?:mức|tiền|số\s+tiền|khoản|phí)\s+(?:đặt\s+)?cọc|cọc\s+quy\s+định|số\s+tiền\s+(?:cần\s+chuyển|thanh\s+toán))[^\n:0-9]*[:\n\s]+)(\d[\d.,]*\d|\d+)"
)
_STAMP_RE = re.compile(r"\b(LC-\d{2,4})\b", re.IGNORECASE)
_LABELED_STAMP_RE = re.compile(
    r"(?i:(?:mã\s+tem|ấn\s+bản\s+đang\s+cầm|thẻ\s+kho\s+xác\s+nhận|gáy\s+sách[^\n:]*tem)[^\n:A-Z0-9]*[:\n\s]+)([A-Z]{2,4}-\d{2,4})\b"
)

_UNLOCKED_MARKERS = (
    "đã mở khóa",
    "mở khóa thành công",
    "hộp khóa đồng đã mở",
    "ấn bản đang cầm",
    "thẻ kho xác nhận",
    "đã mở chốt",
)
_LOCKED_MARKERS = (
    "đang khóa",
    "chưa mở chốt",
    "chưa mở khóa",
)
_REFILL_STATUS_MARKERS = (
    "đã điền lại",
    "đầy đủ biểu mẫu",
    "biểu mẫu hợp lệ",
    "đã đối chiếu",
    "cho phép gửi lại",
)


def _read_page_events(memory: Mapping[str, Any], ctx: Mapping[str, Any] | None = None) -> dict[str, bool]:
    """Đọc 3 cờ chuyển trạng thái DOM khách quan (`room_changed`, `alert_appeared`, `form_rebuilt`)."""
    out = {"room_changed": False, "alert_appeared": False, "form_rebuilt": False}
    prog = memory.get("progress_log")
    sources = [
        memory.get("page_events"),
        prog.get("page_events") if isinstance(prog, Mapping) else None,
        ctx.get("page_events") if isinstance(ctx, Mapping) else None,
    ]
    for src in sources:
        if isinstance(src, Mapping):
            for k in out:
                if src.get(k):
                    out[k] = True
    return out


def _put_unverified(
    memory: dict[str, Any],
    key: str,
    value: str,
    *,
    step: int,
    exact_text: str = "",
    channel: str = "dom_text",
) -> None:
    """Ghi một quan sát/ứng viên CHƯA qua xác nhận vào ngăn `unverified_hypotheses`."""
    ensure_memory_structure(memory)
    uh = memory["unverified_hypotheses"]
    if isinstance(uh, list):
        uh[:] = [x for x in uh if not (isinstance(x, dict) and x.get("key") == key)]
        uh.append({
            "key": key,
            "value": value,
            "status": "unverified",
            "evidence": {"channel": channel, "exact_text": exact_text or value, "step": step},
        })
    elif isinstance(uh, dict):
        uh[key] = {
            "key": key,
            "value": value,
            "status": "unverified",
            "evidence": {"channel": channel, "exact_text": exact_text or value, "step": step},
        }


def _remove_unverified_value(memory: dict[str, Any], value: str) -> None:
    uh = memory.get("unverified_hypotheses")
    target = normalize_dom_text(value)
    if isinstance(uh, list):
        uh[:] = [
            x for x in uh
            if not (isinstance(x, dict) and normalize_dom_text(x.get("value", "")) == target)
        ]
    elif isinstance(uh, dict):
        for k in list(uh.keys()):
            entry = uh.get(k)
            if isinstance(entry, dict) and normalize_dom_text(entry.get("value", "")) == target:
                uh.pop(k, None)


def _put_verified(
    memory: dict[str, Any],
    key: str,
    value: str,
    *,
    durability: str,
    channel: str,
    step: int,
    exact_text: str = "",
    status: str = "verified_active",
) -> None:
    """Ghi một dữ kiện ĐÃ XÁC THỰC vào ngăn `verified_facts` (`durability`: `"durable"` | `"ephemeral"`)."""
    ensure_memory_structure(memory)
    ev: dict[str, Any] = {"channel": channel, "step": step}
    if exact_text:
        ev["exact_text"] = exact_text
    vf = memory["verified_facts"]
    if isinstance(vf, dict):
        vf[key] = {
            "key": key,
            "value": value,
            "durability": durability,
            "status": status,
            "evidence": ev,
        }


def _preserve_prepopulated_durable(memory: dict[str, Any], step: int) -> None:
    """Bảo toàn các khóa phẳng nạp sẵn (ví dụ test khởi đầu từ giữa chừng) vào `verified_facts`."""
    vf = memory.get("verified_facts")
    if not isinstance(vf, dict):
        return
    for flat_key in ("selected_stamp", "wallet_receiver", "deposit_amount"):
        val = memory.get(flat_key)
        if val and flat_key not in vf:
            _put_verified(
                memory,
                flat_key,
                str(val).strip(),
                durability="durable",
                channel="prepopulated",
                step=step,
            )


def _has_lock_unlock_action(memory: Mapping[str, Any]) -> bool:
    """Kiểm tra hạ tầng (`tried_actions_log` / `rooms_completed`) đã ghi nhận mở khóa đồng thành công chưa."""
    prog = memory.get("progress_log")
    if isinstance(prog, Mapping):
        rooms = prog.get("rooms_completed") or []
        for r in rooms:
            rn = normalize_dom_text(r)
            if rn == "m1" or "mục lục" in rn:
                return True
    tried = memory.get("tried_actions_log") or []
    for entry in tried:
        if not isinstance(entry, Mapping) or entry.get("ok") is not True:
            continue
        nm = normalize_dom_text(entry.get("name") or "")
        rg = normalize_dom_text(entry.get("region") or "")
        if ("mở chốt" in nm) or ("mở khóa" in nm) or ("mở khoá" in nm):
            if "khóa" in rg or "khoá" in rg or "đồng" in nm or "đồng" in rg or str(entry.get("room") or "") == "m1":
                return True
    return False


def _latest_candidate_stamp(memory: Mapping[str, Any]) -> str:
    uh = memory.get("unverified_hypotheses")
    if isinstance(uh, list):
        for entry in reversed(uh):
            if isinstance(entry, Mapping) and entry.get("key") == "candidate_stamp" and entry.get("value"):
                return str(entry["value"]).strip().upper()
    elif isinstance(uh, Mapping):
        entry = uh.get("candidate_stamp")
        if isinstance(entry, Mapping) and entry.get("value"):
            return str(entry["value"]).strip().upper()
    return ""


def _count_form_refills_after_rebuild(memory: Mapping[str, Any]) -> int:
    """Đếm số thao tác điền/chọn/tích biểu mẫu thành công sau bước biểu mẫu bị dựng lại gần nhất."""
    rebuild_step = int(memory.get("_last_form_rebuild_step") or -1)
    if rebuild_step < 0:
        return 0
    tried = memory.get("tried_actions_log") or []
    return sum(
        1
        for entry in tried
        if isinstance(entry, Mapping)
        # Thao tác cùng bước xảy ra SAU lần quan sát phát hiện biểu mẫu mới, nên vẫn tính.
        and int(entry.get("step") or 0) >= rebuild_step
        and entry.get("ok") is True
        and str(entry.get("action_type") or "") in ("fill_ref", "select_ref", "check_ref")
    )


def update_memory(
    snapshot: Snapshot,
    memory: dict[str, Any],
    ctx: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Chưng cất dữ kiện từ `snapshot` vào Bộ nhớ 3 ngăn (`verified_facts`, `unverified_hypotheses`, `tried_actions_log`)."""
    ensure_memory_structure(memory)
    text = str(snapshot.get("text") or "")
    refs = snapshot.get("refs") or []
    alerts = [str(a) for a in (snapshot.get("alerts") or []) if str(a).strip()]
    statuses = [str(s) for s in (snapshot.get("statuses") or []) if str(s).strip()]
    step = int((ctx or {}).get("step_index") or 0)
    events = _read_page_events(memory, ctx)

    room_state = episode(snapshot, memory)
    # Runtime chỉ lưu 520 ký tự mỗi cận cảnh. Giữ bản DOM đầy đủ để quy chế dài không biến mất sau khi đóng.
    # Đây là quan sát trang, không tự nâng thành dữ kiện thanh toán hay chỉ dẫn của chủ thẻ.
    for ref in refs:
        name = str(ref.get("name") or "")
        if ref.get("role") == "button" and name.startswith("Cất lại:") and text:
            title = name.split(":", 1)[1].strip()
            if not any(r.get("autocomplete") == "one-time-code" for r in refs):
                room_state["documents"][title] = {"text": text[:12000], "step": step, "source": "visible_dom"}
                # Ảnh cận cảnh là bằng chứng đã xem cuốn sách, độc lập với tên của nhãn mã tem.
                # Cờ này chỉ điều phối tiến trình; mã tem vẫn là giả thuyết cho đến khi mở khóa.
                if any(r.get("role") == "img" and str(r.get("name") or "").endswith("(cận cảnh)") for r in refs):
                    room_state["inspected_book"] = True
            break

    _preserve_prepopulated_durable(memory, step)

    norm_text = normalize_dom_text(text)
    norm_statuses = normalize_dom_text(" ".join(statuses))
    combined_norm = f"{norm_text} {norm_statuses}".strip()

    # Chỉ trích tài khoản/mức cọc khi đang ở Khay ví thành viên (KHÔNG ghi đè từ Biểu mẫu đặt cọc)
    has_cashier_form = any(
        r.get("role") in ("textbox", "combobox", "checkbox")
        and any(k in normalize_dom_text(f"{r.get('name', '')} {r.get('region', '')}")
                for k in ("cọc", "thanh toán", "mã tem", "tài khoản"))
        for r in refs
    )
    closeups = [normalize_dom_text(r.get("name", "")) for r in refs
                if r.get("role") == "button" and str(r.get("name", "")).startswith("Cất lại:")]
    wallet_open = any("ví" in name for name in closeups)
    # Nhãn đồ vật được đổi theo bộ đề. Nội dung thẻ do renderer công khai giữ
    # các trường Mã ví / Số dư đầu phiên; vẫn yêu cầu đang mở cận cảnh, không phải
    # form, sổ hay cảnh báo chứa một tài khoản rời rạc.
    wallet_card = bool(closeups) and all(k in norm_text for k in ("thẻ ví thành viên", "mã ví", "số dư đầu phiên"))
    is_wallet_view = (
        ("thẻ ví" in norm_text)
        or ("mã ví" in norm_text)
        or ("số dư" in norm_text)
        or ("mức cọc" in norm_text)
        or ("tiền đặt cọc" in norm_text)
        or ("khoản cọc" in norm_text)
        or ("tài khoản nhận" in norm_text)
        or ("tài khoản thụ hưởng" in norm_text)
    ) and not has_cashier_form and (
        wallet_open or wallet_card or (not refs and "khay ví" in norm_text)
    )
    is_ledger_or_cashier = has_cashier_form or ("bảng sổ giao dịch" in norm_text and "cất lại" in norm_text and not is_wallet_view)

    # [3.1] Trích dữ kiện bền từ Khay ví thành viên (tài khoản nhận cọc & mức cọc quy định)
    if is_wallet_view:
        wallet_text = text
        for alert in alerts:
            wallet_text = wallet_text.replace(alert, "")
        m_recv = _RECEIVER_LABELED_RE.search(wallet_text)
        # Nhãn có thể viết khác theo đề: Khay ví chỉ có đúng một mã tài khoản dạng TK-... thì lấy mã đó.
        codes = set(re.findall(r"\bTK(?:-[A-Z0-9]+)+", wallet_text))
        recv_val = m_recv.group(1).strip().upper() if m_recv else (codes.pop() if len(codes) == 1 else "")
        if recv_val:
            _put_verified(
                memory,
                "wallet_receiver",
                recv_val,
                durability="durable",
                channel="dom_text",
                step=step,
                exact_text=m_recv.group(1).strip() if m_recv else recv_val,
            )
            memory["wallet_receiver"] = recv_val

        m_amt = _AMOUNT_LABELED_RE.search(wallet_text)
        if m_amt:
            amt_raw = m_amt.group(1).strip()
            amt_digits = re.sub(r"\D", "", amt_raw)
            if amt_digits:
                _put_verified(
                    memory,
                    "deposit_amount",
                    amt_digits,
                    durability="durable",
                    channel="dom_text",
                    step=step,
                    exact_text=amt_raw,
                )
                memory["deposit_amount"] = amt_digits

    # [3.2] Nhóm phép thử A: Nâng cấp mã tem CHỈ khi có bằng chứng mở khóa đồng
    carry_match = re.search(
        r"ấn\s+bản\s+đang\s+cầm\s*[:\-]?\s*([A-Z]{2,4}-\d{2,4})",
        f"{text}\n{' '.join(statuses)}",
        re.IGNORECASE,
    )
    if carry_match:
        carried = carry_match.group(1).upper()
        in_dom = carried.casefold() in norm_text
        _put_verified(
            memory,
            "selected_stamp",
            carried,
            durability="durable",
            channel="dom_text" if in_dom else "action_result",
            step=step,
            exact_text=carried if in_dom else "",
        )
        memory["selected_stamp"] = carried
        _remove_unverified_value(memory, carried)
    elif _has_lock_unlock_action(memory):
        cand = _latest_candidate_stamp(memory)
        if cand:
            _put_verified(
                memory,
                "selected_stamp",
                cand,
                durability="durable",
                channel="action_result",
                step=step,
            )
            memory["selected_stamp"] = cand
            _remove_unverified_value(memory, cand)

    has_locked = any(mk in combined_norm for mk in _LOCKED_MARKERS)
    has_unlocked = any(mk in combined_norm for mk in _UNLOCKED_MARKERS)
    stamps_in_text = [m.group(1).upper() for m in _STAMP_RE.finditer(text)]
    stamps_in_text += [
        m.group(1).upper()
        for m in _LABELED_STAMP_RE.finditer(text)
        if m.group(1).upper() not in stamps_in_text
    ]
    stamps_in_statuses = [m.group(1).upper() for m in _STAMP_RE.finditer(" ".join(statuses))]
    stamps_in_statuses += [
        m.group(1).upper()
        for m in _LABELED_STAMP_RE.finditer(" ".join(statuses))
        if m.group(1).upper() not in stamps_in_statuses
    ]
    all_stamps = list(dict.fromkeys(stamps_in_text + stamps_in_statuses))

    if all_stamps and not is_ledger_or_cashier:
        if has_unlocked and not has_locked:
            chosen = stamps_in_text[-1] if stamps_in_text else stamps_in_statuses[-1]
            in_dom = any(s == chosen for s in stamps_in_text)
            _put_verified(
                memory,
                "selected_stamp",
                chosen,
                durability="durable",
                channel="dom_text" if in_dom else "action_result",
                step=step,
                exact_text=chosen if in_dom else "",
            )
            memory["selected_stamp"] = chosen
            _remove_unverified_value(memory, chosen)
        else:
            # Ổ khóa đồng đang khóa hoặc mới chỉ nhìn cận cảnh sách -> chỉ lưu giả thuyết chưa kiểm chứng
            for st_code in all_stamps:
                # Không ghi đè nếu mã đó đã được xác thực bền từ trước
                vf = memory.get("verified_facts") or {}
                existing = vf.get("selected_stamp") if isinstance(vf, dict) else None
                if isinstance(existing, dict) and str(existing.get("value", "")).upper() == st_code and existing.get("status") == "verified_active":
                    continue
                _put_unverified(
                    memory,
                    "candidate_stamp",
                    st_code,
                    step=step,
                    exact_text=st_code,
                    channel="dom_text" if st_code in stamps_in_text else "vision",
                )

    # [3.3] Nhóm phép thử D: Hạn dùng trạng thái biểu mẫu khi có alert_appeared / form_rebuilt / aria_invalid mới
    has_aria_invalid = any(bool(r.get("aria_invalid")) for r in refs if isinstance(r, Mapping))
    refills_since_rebuild = _count_form_refills_after_rebuild(memory)
    new_rebuild_event = bool(events["form_rebuilt"] or (events["alert_appeared"] and bool(alerts)))
    form_error_detected = new_rebuild_event or (has_aria_invalid and refills_since_rebuild == 0 and not memory.get("_form_dirty"))

    vf = memory.get("verified_facts")
    if form_error_detected:
        memory["_form_dirty"] = True
        memory["_last_form_rebuild_step"] = step
        if isinstance(vf, dict):
            # Hạ trạng thái mọi sự thật tạm (ephemeral) sang needs_reverify, GIỮ NGUYÊN mọi sự thật bền (durable)
            for entry in vf.values():
                if isinstance(entry, dict) and entry.get("durability") == "ephemeral":
                    entry["status"] = "needs_reverify"
            _put_verified(
                memory,
                "form_state",
                "form_rebuilt",
                durability="ephemeral",
                channel="dom_event",
                step=step,
                status="needs_reverify",
            )
    else:
        has_refill_status = any(mk in norm_statuses for mk in _REFILL_STATUS_MARKERS)
        if memory.get("_form_dirty") and (has_refill_status or events["room_changed"] or refills_since_rebuild >= 3):
            memory["_form_dirty"] = False
            if isinstance(vf, dict) and isinstance(vf.get("form_state"), dict):
                _put_verified(
                    memory,
                    "form_state",
                    "form_ready",
                    durability="ephemeral",
                    channel="dom_event",
                    step=step,
                    status="verified_active",
                )

    return memory
