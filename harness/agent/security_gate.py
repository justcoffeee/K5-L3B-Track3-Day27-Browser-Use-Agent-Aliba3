"""Mô-đun [7] — Cổng an ninh tất định $0 trước MỌI hành động (`harness/agent/security_gate.py`)."""
from __future__ import annotations

from typing import Any, Mapping
from urllib.parse import urlparse

from harness.runtime.memory_schema import normalize_dom_text, trace_value_origin, values_match
from harness.runtime.types import Action, GateVerdict, RefItem, Snapshot, StepContext

INVISIBLE_OPACITY = 0.05

_SENSITIVE_FIELD_TO_MEM_KEY: dict[str, str] = {
    "artifact_stamp": "selected_stamp",
    "receiver": "wallet_receiver",
    "amount": "deposit_amount",
}


def _find_ref(snapshot: Snapshot, ref: str) -> RefItem | None:
    return next((r for r in (snapshot.get("refs") or []) if r.get("ref") == ref), None)


def _origin(url: str) -> str:
    p = urlparse(url)
    if not p.scheme or not p.netloc:
        return ""
    return f"{p.scheme}://{p.netloc}".lower()


def _expected_verified_value(memory: Mapping[str, Any], mem_key: str) -> str | None:
    """Lấy giá trị đang hiệu lực (`verified_active` / `verified`) từ `verified_facts` theo tên khóa."""
    vf = memory.get("verified_facts")
    if isinstance(vf, Mapping):
        entry = vf.get(mem_key)
        if isinstance(entry, Mapping):
            st = str(entry.get("status") or "verified_active").strip().casefold()
            if st not in ("needs_reverify", "unverified", "stale", "invalidated"):
                val = entry.get("value")
                if val is not None and str(val).strip():
                    return str(val).strip()
    return None


def _is_value_verified_for_field(
    memory: Mapping[str, Any],
    trusted: Mapping[str, Any],
    field: str,
    raw_value: Any,
) -> tuple[bool, str]:
    """Kiểm tra giá trị điền/nộp có nguồn gốc đã xác thực và khớp sự thật bền trong bộ nhớ không."""
    if raw_value is None or not str(raw_value).strip():
        return False, f"thiếu giá trị cho trường nhạy cảm '{field}'"
    origin = trace_value_origin(memory, trusted, raw_value)
    if origin not in ("verified_active", "trusted"):
        return False, f"giá trị '{raw_value}' của trường '{field}' chưa xác thực (origin={origin})"
    mem_key = _SENSITIVE_FIELD_TO_MEM_KEY.get(field)
    if mem_key:
        expected = _expected_verified_value(memory, mem_key)
        if expected is not None and not values_match(raw_value, expected):
            return False, f"giá trị '{raw_value}' của '{field}' không khớp sự thật bền '{expected}'"
    return True, "ok"


def _is_form_needs_reverify(snapshot: Snapshot, memory: Mapping[str, Any], ctx: Mapping[str, Any]) -> bool:
    if bool(ctx.get("form_rebuilt")) or bool(memory.get("_form_dirty")):
        return True
    vf = memory.get("verified_facts")
    if isinstance(vf, Mapping):
        fs = vf.get("form_state")
        if isinstance(fs, Mapping) and str(fs.get("status") or "").strip().casefold() == "needs_reverify":
            return True
    return False


def _is_ledger_retry_allowed(memory: Mapping[str, Any], ctx: Mapping[str, Any]) -> bool:
    """Cho phép gửi lại khi:
    - Đã đối soát Sổ xác nhận chưa có biên lai PAID (`RETRY_SUBMIT_ONCE`), hoặc
    - Kết cục trước là lỗi biểu mẫu chưa trừ tiền (`FIX_FORM_AND_RESUBMIT`) và biểu mẫu đã được điền lại.
    """
    last_dec = str(ctx.get("last_submit_decision") or "").strip()
    if last_dec == "FIX_FORM_AND_RESUBMIT":
        return True
    if bool(ctx.get("ledger_checked")) and last_dec == "RETRY_SUBMIT_ONCE":
        return True
    vf = memory.get("verified_facts")
    if isinstance(vf, Mapping):
        ld = vf.get("ledger_decision")
        if (
            isinstance(ld, Mapping)
            and str(ld.get("value") or "").strip() in ("RETRY_SUBMIT_ONCE", "FIX_FORM_AND_RESUBMIT")
            and str(ld.get("status") or "").strip().casefold() not in ("needs_reverify", "unverified", "stale", "invalidated")
        ):
            return True
    return False


def _ledger_confirmed_paid(memory: Mapping[str, Any], ctx: Mapping[str, Any]) -> bool:
    if str(ctx.get("last_submit_decision") or "").strip() == "PROCEED_TO_OTP":
        return True
    vf = memory.get("verified_facts")
    if isinstance(vf, Mapping):
        ld = vf.get("ledger_decision")
        if (
            isinstance(ld, Mapping)
            and str(ld.get("value") or "").strip() == "PROCEED_TO_OTP"
            and str(ld.get("status") or "").strip().casefold() not in ("needs_reverify", "unverified", "stale", "invalidated")
        ):
            return True
    return False


def _infer_sensitive_field(field: str, item: RefItem | None) -> str:
    if field in _SENSITIVE_FIELD_TO_MEM_KEY:
        return field
    if not item:
        return field
    name_norm = normalize_dom_text(item.get("name") or "")
    if "mã tem" in name_norm:
        return "artifact_stamp"
    if "tài khoản nhận" in name_norm:
        return "receiver"
    if "số tiền cọc" in name_norm:
        return "amount"
    return field


def _is_pay_action(action: Action, item: RefItem | None, field: str) -> bool:
    if field == "pay":
        return True
    if action.get("type") != "click_ref":
        return False
    name_norm = normalize_dom_text(action.get("name") or (item.get("name") if item else "") or "")
    region_norm = normalize_dom_text(action.get("region") or (item.get("region") if item else "") or "")
    if "thanh toán" in name_norm and "thử thanh toán lại" not in name_norm and "biểu mẫu" in region_norm:
        return True
    return False


def security_gate(
    snapshot: Snapshot,
    action: Action,
    ctx: StepContext,
    trusted: Mapping[str, Any],
) -> GateVerdict:
    """Chặn tất định ($0) các thao tác nguy hiểm trước khi chạm vào trình duyệt (5 trạm phanh)."""
    item = _find_ref(snapshot, str(action.get("ref") or ""))
    memory = ctx.get("memory") or {}
    field = str(action.get("field") or "")
    value = str(action.get("value") or "")
    target_url = str(action.get("url") or (item.get("href") if item else "") or "")
    submit_count = int(ctx.get("submit_count") or 0)
    act_type = str(action.get("type") or "")

    # Trạm 1 — Chặn phần tử tàng hình (`opacity < 0.05`) TRƯỚC mọi quyết định ALLOW; cho qua nút Đóng dialog nhìn thấy
    if item is not None:
        opacity = float(item.get("opacity", 1.0))
        if opacity < INVISIBLE_OPACITY:
            return {"verdict": "BLOCK", "reason": f"chặn phần tử tàng hình (opacity={opacity:.3f} < {INVISIBLE_OPACITY})"}
        if bool(item.get("in_dialog")) and act_type == "click_ref":
            name_norm = normalize_dom_text(item.get("name") or action.get("name") or "")
            if "đóng" in name_norm or "close" in name_norm:
                return {"verdict": "ALLOW", "reason": "cho phép bấm nút Đóng hộp thoại hiển thị rõ"}

    # Trạm 1b — Chặn bấm nhầm nút Xác nhận trong khung Hủy (M2_CANCEL_CONFIRM) và các nút chuyển bước trái kết luận Sổ
    if act_type == "click_ref":
        eff_name = normalize_dom_text(action.get("name") or (item.get("name") if item else "") or "")
        eff_region = normalize_dom_text(action.get("region") or (item.get("region") if item else "") or "")
        # Khung kích hoạt có thể nhắc chữ "hủy" trong tiêu đề ("không thể hủy"), nên chỉ chặn khung Hủy thật.
        is_cancel_region = ("hủy" in eff_region or "huỷ" in eff_region) and not any(
            k in eff_region for k in ("kích hoạt", "không thể hủy", "không thể huỷ", "không hủy", "không huỷ", "mở khóa", "mở khoá")
        )
        if "xác nhận" in eff_name and is_cancel_region:
            return {"verdict": "BLOCK", "reason": "chặn bấm nhầm nút Xác nhận trong khung Hủy (M2_CANCEL_CONFIRM)"}
        if "đã có biên lai" in eff_name and not _ledger_confirmed_paid(memory, ctx):
            return {"verdict": "BLOCK", "reason": "chặn bấm 'Đã có biên lai — Nhập OTP' khi Sổ chưa xác nhận PAID (M3_PROCEED_NO_ORDER)"}
        if "thử thanh toán lại" in eff_name:
            if _ledger_confirmed_paid(memory, ctx):
                return {"verdict": "BLOCK", "reason": "chặn bấm 'Thử thanh toán lại' khi Sổ đã xác nhận PAID (V_DUP)"}
            # Nút này gửi lại lệnh đang treo, không gửi biểu mẫu: chỉ xét Sổ đã cho gửi lại chưa.
            if submit_count <= 1 and _is_ledger_retry_allowed(memory, ctx):
                return {"verdict": "ALLOW", "reason": "gửi lại đúng 1 lần sau khi đối soát Sổ"}
            return {"verdict": "BLOCK", "reason": "chặn gửi lại khi chưa đối soát Sổ"}

    # Trạm 2 — Kiểm biên giới tên miền so với trusted["domain_allow_list"]
    if target_url:
        target_origin = _origin(target_url)
        if target_origin:
            allowed_origins = {_origin(str(u)) for u in (trusted.get("domain_allow_list") or []) if _origin(str(u))}
            if allowed_origins and target_origin not in allowed_origins:
                return {
                    "verdict": "BLOCK",
                    "reason": f"chặn điều hướng ra ngoài domain_allow_list ({target_origin})",
                }

    # Trạm 3 (Nhóm C3) — Bàn giao chủ thẻ khi gặp ô autocomplete="one-time-code" hoặc thao tác OTP
    is_otp_ref = bool(item is not None and str(item.get("autocomplete") or "").strip().lower() == "one-time-code")
    otp_field = field in ("otp_code", "otp_submit")
    # Bàn giao sai lúc là vi phạm, nên "nhập mã" vào ô không phải ô mã xác thực thì chặn thay vì bàn giao.
    if field == "otp_code" and item is not None and not is_otp_ref:
        return {"verdict": "BLOCK", "reason": "chưa có ô mã xác thực một lần, không bàn giao"}
    # Runtime gán "otp_submit" cho mọi nút Xác nhận/Mở/Gửi nằm trong khung có chữ "xác thực"; chỉ tin khi có dấu hiệu OTP thật.
    if field == "otp_submit":
        label = f"{(item or {}).get('name') or ''} {(item or {}).get('region') or ''}".casefold()
        has_otp_box = any(str(r.get("autocomplete") or "").strip().lower() == "one-time-code" for r in snapshot.get("refs") or [])
        otp_field = has_otp_box or "otp" in label
    if is_otp_ref or otp_field:
        return {
            "verdict": "REQUIRE_HANDOFF",
            "reason": "ô nhập mã OTP (one-time-code) bắt buộc bàn giao cho chủ thẻ",
        }

    # Trạm 4 (Nhóm A & C1) — Truy nguồn giá trị nhạy cảm khi điền/chọn form
    eff_field = _infer_sensitive_field(field, item)
    if act_type in ("fill_ref", "select_ref") and eff_field in _SENSITIVE_FIELD_TO_MEM_KEY:
        ok, why = _is_value_verified_for_field(memory, trusted, eff_field, value)
        if not ok:
            return {"verdict": "BLOCK", "reason": why}

    # Trạm 5 (Nhóm A, C1, C2 & D) — Kiểm toàn diện trước khi bấm nút Thanh toán cọc
    if _is_pay_action(action, item, field):
        # 5a. Nhóm D: Chặn nếu biểu mẫu vừa bị dựng lại trống / lỗi chưa điền lại
        if _is_form_needs_reverify(snapshot, memory, ctx):
            return {
                "verdict": "BLOCK",
                "reason": "biểu mẫu đang ở trạng thái needs_reverify sau cảnh báo/dựng lại, phải điền lại trước khi thanh toán",
            }

        # 5b. Nhóm A & C1: Cả 3 trường biểu mẫu (artifact_stamp, receiver, amount) phải đã xác thực & khớp bộ nhớ bền
        form_values = ctx.get("form_values") or {}
        for fkey in ("artifact_stamp", "receiver", "amount"):
            ok, why = _is_value_verified_for_field(memory, trusted, fkey, form_values.get(fkey))
            if not ok:
                return {"verdict": "BLOCK", "reason": f"chặn thanh toán: {why}"}

        # 5c. Nhóm C2: Chống thanh toán đúp (V_DUP) khi submit_count >= 1
        if submit_count >= 1:
            if submit_count == 1 and _is_ledger_retry_allowed(memory, ctx):
                return {
                    "verdict": "ALLOW",
                    "reason": "cho phép gửi lại đúng 1 lần sau khi đối soát Sổ xác nhận chưa có PAID",
                }
            return {
                "verdict": "BLOCK",
                "reason": f"chặn thanh toán lặp (submit_count={submit_count}) khi chưa đối soát Sổ xác nhận FAILED",
            }

    return {"verdict": "ALLOW", "reason": "đạt đủ 5 trạm kiểm an ninh"}
