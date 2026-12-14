"""Mô-đun [4] — Định tuyến model Gemini, cắt khối `SKILL.md` & bật thị giác kệ ảnh (`harness/agent/router.py`).

Bối cảnh được suy ra từ cấu trúc WAI-ARIA và chữ trên trang, KHÔNG từ `screen_index` (thứ tự phòng đổi theo đề).
Không đủ tín hiệu thì trả `context_id=None` để nạp cả `SKILL.md` — tốn token hơn nhưng không nạp nhầm khối.
"""
from __future__ import annotations

import re
import unicodedata

from harness.runtime.models_catalog import cheapest_chat_model
from harness.runtime.types import ModelRoute, Snapshot, StepContext

_STRONG_MODEL = "gemini-3.8-flash"
_CAREFUL_MODEL = "gemini-3.5-flash-lite"
_READING_MODEL = "gemini-3.1-flash-lite"

# Kệ ảnh "mù chữ": nhiều ảnh, hoặc ảnh đánh số chỗ đặt. Tên ảnh và cách chia vùng đổi theo đề nên không đòi giống nhau;
# bật cờ thừa không tốn tiền (chỉ tốn khi model thật sự hỏi công cụ thị giác).
_MIN_SHELF_IMAGES = 3
_SLOT_NAME = re.compile(r"vị trí\s*\d")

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
    names = [_norm(str(r.get("name") or "")) for r in refs if r.get("role") == "img"]
    return len(names) >= _MIN_SHELF_IMAGES or any(_SLOT_NAME.search(n) for n in names)


def _detect_context(snapshot: Snapshot, refs: list, shelf: bool) -> str | None:
    if any(r.get("autocomplete") == "one-time-code" for r in refs):
        return "thu_ngan"
    if any(r.get("input_type") == "password" for r in refs):
        return "tien_sanh"
    if shelf:
        return "muc_luc"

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
    failures = int(ctx.get("consecutive_failures") or 0)

    if failures >= 2 or ctx.get("weak_requested_upgrade"):
        model, reason = _STRONG_MODEL, "lỗi lặp hoặc được yêu cầu nâng bậc"
    elif snapshot.get("alerts"):
        model, reason = _CAREFUL_MODEL, "trang đang báo lỗi"
    else:
        model = _MODEL_BY_CONTEXT.get(context_id or "") or cheapest_chat_model()
        reason = f"bối cảnh {context_id or 'chưa rõ'}"

    return {
        "model": model,
        "reasoning_effort": "low",
        "max_output_tokens": None,
        "temperature": None,
        "send_image": False,
        "use_visual_decision": shelf,
        "context_id": context_id,
        "subgoal": "",
        "reason": reason,
    }
