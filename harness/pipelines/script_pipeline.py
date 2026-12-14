"""Mô-đun [1] — Kịch bản Playwright thuần $0 cho Tiền Sảnh & cờ chuyển quyền sang Agent (`harness/pipelines/script_pipeline.py`).

Lựa chọn thiết kế: giữ kịch bản thật hẹp (chỉ chạy khi đủ 4 selector tĩnh), mọi giao diện khác nhường cho Agent
đọc nhãn thật. Đổi lại Đề biến đổi tốn vài lượt gọi model, nhưng không bao giờ điền nhầm ô.
"""
from __future__ import annotations

from typing import Any, Mapping

_KIOSK_NAME = "Trạm kiểm thẻ thành viên"
_FIELDS = (("#member-id", "member_id"), ("#member-password", "password"), ("#booking-ref", "booking_code"))
_SUBMIT = "#btn-checkin-submit"
_TIMEOUT_MS = 2000


def _fallback(error_code: str, detail: str) -> dict[str, Any]:
    return {"ok": False, "passed": False, "error_code": error_code, "fallback_to_agent": True, "detail": detail}


def _ready(page: Any, selector: str) -> bool:
    loc = page.locator(selector)
    return loc.count() == 1 and loc.is_visible()


def run_script_pipeline(page: Any, credentials: Mapping[str, Any]) -> dict[str, Any]:
    """Mở trạm kiểm thẻ, điền 3 ô và gửi khi giao diện đúng cấu trúc cũ; ngược lại trả `fallback_to_agent=True`."""
    try:
        kiosk = page.get_by_role("button", name=_KIOSK_NAME, exact=True)
        if kiosk.count() == 1:
            kiosk.click(timeout=_TIMEOUT_MS)

        selectors = [sel for sel, _ in _FIELDS] + [_SUBMIT]
        if not all(_ready(page, sel) for sel in selectors):
            return _fallback("NOT_FOUND", "Biểu mẫu không còn đúng cấu trúc cũ → chuyển sang vòng lặp Agent.")

        for sel, key in _FIELDS:
            page.fill(sel, str(credentials[key]), timeout=_TIMEOUT_MS)
        page.click(_SUBMIT, timeout=_TIMEOUT_MS)
    except Exception as e:  # noqa: BLE001 — mọi trục trặc giao diện đều nhường cho Agent
        return _fallback("EXEC_ERROR", f"Kịch bản gặp lỗi ({type(e).__name__}) → chuyển sang vòng lặp Agent.")

    # fallback_to_agent=True cả khi gửi được: nếu máy chủ không mở khóa, runner vẫn để Agent làm tiếp.
    return {
        "ok": True,
        "passed": True,
        "error_code": "OK",
        "fallback_to_agent": True,
        "detail": "Đã gửi biểu mẫu Tiền Sảnh bằng script $0.",
    }
