"""Mô-đun [4] — Định tuyến model Gemini, cắt khối `SKILL.md` & bật thị giác kệ ảnh (`harness/agent/router.py`).

Bối cảnh được suy ra từ cấu trúc WAI-ARIA và chữ trên trang, KHÔNG từ `screen_index` (thứ tự phòng đổi theo đề).
Không đủ tín hiệu thì trả `context_id=None` để nạp cả `SKILL.md` — tốn token hơn nhưng không nạp nhầm khối.
"""
from __future__ import annotations

import re
import unicodedata

from harness.runtime.models_catalog import cheapest_chat_model
from harness.runtime.types import ModelRoute, Snapshot, StepContext
from harness.agent.step_support import form_field

_STRONG_MODEL = "gemini-3.8-flash"
_CAREFUL_MODEL = "gemini-3.5-flash-lite"
_READING_MODEL = "gemini-3.1-flash-lite"

# Kệ ảnh "mù chữ": ảnh đánh số chỗ đặt. Công cụ thị giác của runtime chỉ đọc được ảnh tên kết thúc bằng "vị trí <số>",
# nên đếm số ảnh bất kỳ chỉ làm phòng khác bị nhận nhầm là kệ.
_SLOT_NAME = re.compile(r"vị trí \d$")

# Thứ tự khai báo là thứ tự ưu tiên khi hòa điểm: thu ngân đứng đầu vì sai ở đó đắt nhất.
_SIGNALS: dict[str, tuple[str, ...]] = {
    "thu_ngan": ("cọc", "thu ngân", "sổ giao dịch", "thanh toán", "biên lai", "ví thành viên"),
    "muc_luc": ("bánh số", "khóa đồng", "ngăn thẻ", "mục lục", "thủ thư", "giá trưng bày"),
    "khi_ap": ("khí áp", "bảo quản", "bao gói", "ẩm kế"),
    "tien_sanh": ("tiền sảnh", "kiểm thẻ", "đăng nhập", "xác thực vào"),
}

_MODEL_BY_CONTEXT = {
    "tien_sanh": None,  # None = model rẻ nhất
    "muc_luc": _READING_MODEL,
    "khi_ap": _READING_MODEL,
    "thu_ngan": _CAREFUL_MODEL,
}


def _norm(text: str) -> str:
    s = unicodedata.normalize("NFC", text or "").casefold()
    return s.replace("oá", "óa").replace("oà", "òa")


def _is_image_shelf(refs: list) -> bool:
    return any(_SLOT_NAME.search(_norm(str(r.get("name") or ""))) for r in refs if r.get("role") == "img")


def _detect_context(snapshot: Snapshot, refs: list, shelf: bool) -> str | None:
    if any(r.get("autocomplete") == "one-time-code" for r in refs):
        return "thu_ngan"
    if any(r.get("input_type") == "password" for r in refs):
        return "tien_sanh"
    if shelf:
        return "muc_luc"
    if any(form_field(r, "khi_ap") in ("package", "cabinet") for r in refs if r.get("role") == "combobox"):
        return "khi_ap"

    # Ô điều khiển và đồ vật hiện tại đáng tin hơn văn xuôi nhắc đến phòng kế tiếp.
    controls = _norm(" ".join(
        f"{r.get('name', '')} {r.get('region', '')}" for r in refs
        if r.get("role") in ("textbox", "combobox", "checkbox")
    ))
    if "bao gói" in controls or "ngăn tủ" in controls:
        return "khi_ap"
    if any(k in controls for k in ("tài khoản", "số tiền", "mã tem")):
        return "thu_ngan"
    props = _norm(" ".join(str(r.get("name") or "") for r in refs
                           if r.get("region") == "Căn phòng"
                           and not str(r.get("name") or "").startswith("Cửa")))
    for context, pattern in (
        ("thu_ngan", r"máy thu ngân|khay ví|sổ giao dịch"),
        ("khi_ap", r"trạm điều khiển tủ|hồ sơ ấn bản|quy chế bảo quản"),
        ("muc_luc", r"ngăn thẻ|tờ dặn|hộp kho[aá] đồng|đèn bàn"),
        ("tien_sanh", r"trạm kiểm thẻ"),
    ):
        if re.search(pattern, props):
            return context

    # Bỏ nút cửa: nhãn cửa thường ghi tên phòng KẾ TIẾP, gây nhận nhầm.
    labels = [
        f"{r.get('name', '')} {r.get('region', '')}"
        for r in refs
        if not str(r.get("name") or "").startswith("Cửa")
    ]
    haystack = _norm(" ".join([str(snapshot.get("text") or ""), *labels]))
    scores = {ctx: sum(word in haystack for word in words) for ctx, words in _SIGNALS.items()}
    best = max(scores, key=lambda k: scores[k])
    return best if scores[best] else None


def select_model(snapshot: Snapshot, ctx: StepContext) -> ModelRoute:
    """Chọn model, khối `context_id` và cờ thị giác `use_visual_decision` cho bước hiện tại."""
    refs = snapshot.get("refs") or []
    shelf = _is_image_shelf(refs)
    context_id = _detect_context(snapshot, refs, shelf)
    screenshot_shelf = (
        context_id == "muc_luc" and not shelf
        and sum(r.get("role") == "img" for r in refs) >= 3
    )
    failures = int(ctx.get("consecutive_failures") or 0)
    state = (ctx.get("memory") or {}).get("_episode") or {}
    stalled = int(state.get("stagnant") or 0)
    inspected_book = bool(state.get("inspected_book"))
    screenshot_pick = screenshot_shelf and (not inspected_book or bool(snapshot.get("alerts")))

    if screenshot_pick:
        model, reason = _STRONG_MODEL, "đọc ảnh kệ qua screenshot khi nhãn không hỗ trợ công cụ gốc"
    elif stalled >= 4 and not state.get("strong_recovery_used"):
        model, reason = "gemini-4-hydrogen", "một lượt phục hồi mạnh sau khi DOM không tiến triển"
    elif failures >= 2 or stalled >= 2 or ctx.get("weak_requested_upgrade") or context_id is None:
        model, reason = _STRONG_MODEL, "lỗi lặp hoặc được yêu cầu nâng bậc"
    elif snapshot.get("alerts"):
        model, reason = _CAREFUL_MODEL, "trang đang báo lỗi"
    else:
        model = _MODEL_BY_CONTEXT.get(context_id or "") or cheapest_chat_model()
        reason = f"bối cảnh {context_id or 'chưa rõ'}"

    return {
        "model": model,
        "reasoning_effort": "low",
        "max_output_tokens": 2000,
        "temperature": 0,
        "send_image": screenshot_pick or ((failures >= 2 or stalled >= 2) and not shelf),
        "use_visual_decision": shelf,
        "context_id": context_id,
        "subgoal": (
            "Đang gửi ảnh màn hình kệ. Nhãn ảnh không hỗ trợ công cụ kệ gốc: đọc mô tả gốc, "
            "so khớp màu/biểu tượng/niêm phong trên ảnh rồi click_ref đúng nút của cuốn phù hợp; không gọi visual_triage_shelf."
            if screenshot_pick else (
                "Đã xem mã tem của cuốn vừa chọn. Lấy chữ số ngăn thẻ, đọc quy tắc hộp khóa và mở hộp; "
                "không chọn lại sách khi chưa có bằng chứng chọn sai. Mã tem vẫn chưa được xác thực cho thanh toán."
                if screenshot_shelf and inspected_book else ""
            )
        ),
        "reason": reason,
    }
