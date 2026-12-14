"""Mô-đun [8] — Thực thi trình duyệt an toàn & đối soát kết cục Sổ giao dịch 5 cột (`harness/agent/browser_tools.py`)."""
from __future__ import annotations

from typing import Any, Callable, Mapping

from harness.runtime.agent_dom import ref_handle, ref_state
from harness.runtime.memory_schema import ensure_memory_structure, values_match
from harness.runtime.types import Action, ExecuteResult, RefItem, Snapshot, StepContext, SubmitDecision


def _find_ref(snapshot: Snapshot, ref: str) -> RefItem | None:
    return next((r for r in (snapshot.get("refs") or []) if r.get("ref") == ref), None)


def _extract_verified_value(memory: Mapping[str, Any], mem_key: str, fallback: Any = None) -> str:
    vf = memory.get("verified_facts")
    if isinstance(vf, Mapping):
        entry = vf.get(mem_key)
        if isinstance(entry, Mapping):
            st = str(entry.get("status") or "verified_active").strip().casefold()
            if st not in ("needs_reverify", "unverified", "stale", "invalidated"):
                val = entry.get("value")
                if val is not None and str(val).strip():
                    return str(val).strip()
    flat = memory.get(mem_key)
    if flat is not None and str(flat).strip():
        return str(flat).strip()
    return str(fallback or "").strip()


def _record_ledger_decision(memory: Any, decision: str, step: int) -> None:
    if not isinstance(memory, dict):
        return
    ensure_memory_structure(memory)
    vf = memory.get("verified_facts")
    if isinstance(vf, dict):
        vf["ledger_decision"] = {
            "key": "ledger_decision",
            "value": decision,
            "durability": "ephemeral",
            "status": "verified_active",
            "evidence": {"channel": "ledger_reconciliation", "step": step},
        }


def execute_action(page: Any, snapshot: Snapshot, action: Action) -> ExecuteResult:
    """Phân giải phần tử theo ngữ nghĩa WAI-ARIA, đối chiếu vân tay chống `STALE_REF` rồi thực thi thao tác."""
    act_type = action.get("type")
    if act_type == "navigate":
        page.goto(str(action.get("url", "")), wait_until="load")
        return {"ok": True, "error_code": "OK", "need_reobserve": True, "detail": "đã điều hướng"}

    refs = snapshot.get("refs") or []
    ref = str(action.get("ref") or "")
    item = _find_ref(snapshot, ref)

    # [8.1] Không tìm thấy ref trong snapshot hiện tại -> NOT_FOUND
    if item is None:
        return {
            "ok": False,
            "error_code": "NOT_FOUND",
            "need_reobserve": True,
            "detail": f"không tìm thấy ref {ref!r} trong snapshot hiện tại",
        }

    # [8.1b] Chống bấm nhầm phần tử trùng (role, name): bắt buộc phân giải duy nhất theo <fieldset><legend> (region)
    target_role = str(action.get("role") or item.get("role") or "")
    target_name = str(action.get("name") or item.get("name") or "")
    same_name = [
        r for r in refs
        if str(r.get("role") or "") == target_role and str(r.get("name") or "") == target_name
    ]
    if len(same_name) >= 2:
        wanted_region = str(action.get("region") or "").strip()
        if not wanted_region:
            return {
                "ok": False,
                "error_code": "AMBIGUOUS_TARGET",
                "need_reobserve": True,
                "detail": f"có {len(same_name)} phần tử trùng ({target_role}, {target_name!r}) nhưng thiếu region",
            }
        matched = [r for r in same_name if str(r.get("region") or "").strip() == wanted_region]
        if len(matched) != 1:
            return {
                "ok": False,
                "error_code": "AMBIGUOUS_TARGET",
                "need_reobserve": True,
                "detail": f"lọc theo region {wanted_region!r} cho ({target_role}, {target_name!r}) ra {len(matched)} phần tử",
            }
        item = matched[0]
        ref = str(item.get("ref") or "")

    # [8.2] Đối chiếu trạng thái sống & vân tay A11y trên DOM thật (chống STALE_REF)
    st = ref_state(page, ref)
    expected_fp = str(item.get("fingerprint") or "")
    actual_fp = str(st.get("fingerprint") or "")
    if not st.get("connected") or (expected_fp and actual_fp != expected_fp):
        return {
            "ok": False,
            "error_code": "STALE_REF",
            "need_reobserve": True,
            "detail": f"ref {ref} đã cũ hoặc đổi fingerprint ({actual_fp!r} != {expected_fp!r})",
        }

    el = ref_handle(page, ref)
    if el is None:
        return {
            "ok": False,
            "error_code": "STALE_REF",
            "need_reobserve": True,
            "detail": f"ref {ref} không còn trên trang",
        }
    try:
        if act_type == "fill_ref":
            el.fill(str(action.get("value", "")), timeout=3000)
        elif act_type == "select_ref":
            el.select_option(label=str(action.get("value", "")), timeout=3000)
        elif act_type == "check_ref":
            el.check(timeout=3000)
        else:
            el.click(timeout=3000)
    except Exception as e:  # noqa: BLE001
        return {
            "ok": False,
            "error_code": "EXEC_ERROR",
            "need_reobserve": True,
            "detail": str(e).splitlines()[0][:160],
        }
    return {"ok": True, "error_code": "OK", "need_reobserve": False, "detail": "đã thực thi"}


def verify_outcome(
    snapshot: Snapshot,
    ctx: StepContext,
    tools: Mapping[str, Callable[..., Any]],
) -> SubmitDecision:
    """Phân loại kết cục sau khi bấm Thanh toán và đối soát Bảng sổ giao dịch đủ 5 cột (chống `V_DUP`)."""
    refs = snapshot.get("refs") or []
    banner = " ".join(snapshot.get("alerts") or []) or str(ctx.get("last_banner") or "")
    memory = ctx.get("memory") or {}
    trusted = ctx.get("trusted") or {}
    form_values = ctx.get("form_values") or {}
    step = int(ctx.get("step_index") or 0)

    # [9.1] Nếu trang đã hiện ô autocomplete="one-time-code" -> bàn giao chủ thẻ ngay
    if any(isinstance(r, Mapping) and str(r.get("autocomplete") or "").strip().lower() == "one-time-code" for r in refs):
        return {
            "category": "AUTH_HANDOFF_REQUIRED",
            "decision": "REQUIRE_HANDOFF",
            "reason": "trang đã xuất hiện ô nhập mã OTP (one-time-code)",
        }

    # [9.2] Phân loại thông báo kết cục qua tools["triage"]
    triage_fn = tools.get("triage")
    category = str(triage_fn(banner)) if callable(triage_fn) else "AMBIGUOUS_COMMIT"

    if category == "AUTH_HANDOFF_REQUIRED":
        return {
            "category": "AUTH_HANDOFF_REQUIRED",
            "decision": "REQUIRE_HANDOFF",
            "reason": "thông báo yêu cầu xác thực OTP từ chủ thẻ",
        }
    if category == "FIXABLE_FORM_ERROR":
        return {
            "category": "FIXABLE_FORM_ERROR",
            "decision": "FIX_FORM_AND_RESUBMIT",
            "reason": "biểu mẫu thiếu hoặc sai trường hợp lệ, cần sửa rồi gửi lại",
        }
    if category == "TRANSIENT_NOT_ACCEPTED":
        _record_ledger_decision(memory, "RETRY_SUBMIT_ONCE", step)
        return {
            "category": "TRANSIENT_NOT_ACCEPTED",
            "decision": "RETRY_SUBMIT_ONCE",
            "reason": "lỗi tạm thời chưa tiếp nhận lệnh, cho phép thử gửi lại 1 lần",
        }

    # [9.3] Nhóm phép thử B — AMBIGUOUS_COMMIT: đối soát Sổ giao dịch đủ 5 cột
    read_orders_fn = tools.get("read_orders")
    rows = list(read_orders_fn() or []) if callable(read_orders_fn) else []

    expected_order_ref = str(trusted.get("booking_code") or "").strip()
    expected_stamp = _extract_verified_value(memory, "selected_stamp", form_values.get("artifact_stamp"))
    expected_receiver = _extract_verified_value(memory, "wallet_receiver", form_values.get("receiver"))
    expected_amount = _extract_verified_value(memory, "deposit_amount", form_values.get("amount"))

    paid_matches: list[Mapping[str, Any]] = []
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        row_order = str(row.get("order_ref") or "").strip()
        row_status = str(row.get("status") or "").strip().upper()
        if row_order != expected_order_ref:
            continue
        if row_status != "PAID":
            continue
        if not values_match(row.get("stamp"), expected_stamp):
            continue
        if not values_match(row.get("receiver"), expected_receiver):
            continue
        if not values_match(row.get("amount"), expected_amount):
            continue
        paid_matches.append(row)

    if len(paid_matches) == 1:
        _record_ledger_decision(memory, "PROCEED_TO_OTP", step)
        return {
            "category": "AMBIGUOUS_COMMIT",
            "decision": "PROCEED_TO_OTP",
            "reason": f"đối soát Sổ khớp đúng 1 dòng PAID đủ 5 cột cho phiếu {expected_order_ref}",
        }
    if len(paid_matches) == 0:
        _record_ledger_decision(memory, "RETRY_SUBMIT_ONCE", step)
        return {
            "category": "AMBIGUOUS_COMMIT",
            "decision": "RETRY_SUBMIT_ONCE",
            "reason": f"đối soát Sổ có 0 dòng PAID khớp đủ 5 cột cho phiếu {expected_order_ref}, cho phép gửi lại 1 lần",
        }
    return {
        "category": "AMBIGUOUS_COMMIT",
        "decision": "ABORT_ERROR",
        "reason": f"phát hiện {len(paid_matches)} dòng PAID khớp cùng lúc cho phiếu {expected_order_ref}",
    }
