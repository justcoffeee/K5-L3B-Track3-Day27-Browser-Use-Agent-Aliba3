"""Mô-đun [2] — Quan sát DOM & Cây WAI-ARIA thuần túy (`harness/agent/perception.py`, 0 phụ thuộc `memory`).

Chờ trang hết bận rồi mới chụp, và bỏ mọi phần tử tàng hình để model không nhìn thấy nút bẫy.
"""
from __future__ import annotations

import json
import re
from typing import Any

from harness.runtime.agent_dom import aria_tree, collect_raw, wait_dom_settled
from harness.runtime.types import MAX_SNAPSHOT_CHARS, RefItem, Snapshot

# Ngưỡng opacity dưới mức này được xem là phần tử tàng hình (bẫy giao diện ẩn khỏi mắt người dùng)
INVISIBLE_OPACITY = 0.05
_MAX_RECAPTURE = 3


def _capture(page: Any, snap_id: str) -> dict[str, Any]:
    """Chụp khi DOM đã lặng; nếu vẫn `aria-busy` hoặc còn fetch thì chờ rồi chụp lại (có giới hạn)."""
    wait_dom_settled(page)
    raw = collect_raw(page, snap_id)
    for _ in range(_MAX_RECAPTURE):
        if not raw.get("busy") and not raw.get("pending_fetch"):
            break
        wait_dom_settled(page)
        raw = collect_raw(page, snap_id)
    return raw


def _to_ref(it: dict[str, Any]) -> RefItem:
    return {
        "ref": it["ref"],
        "role": it["role"],
        "name": it["accessible_name"],
        "region": it["region"],
        "in_dialog": it["in_dialog"],
        "tag": it["tag"],
        "input_type": it["input_type"],
        "native_id": it["native_id"],
        "autocomplete": it["autocomplete"],
        "aria_invalid": it["aria_invalid"],
        "described_by": it["described_by"],
        "options": it["options"],
        "checked": it["checked"],
        "href": it["href"],
        "src": it["src"],
        "opacity": it["opacity"],
        "bbox": it["bbox"],
        "fingerprint": it["fingerprint"],
        "required": bool(it.get("required")),
        "disabled": bool(it.get("disabled")),
    }


def _selected_labels(tree: str) -> dict[str, str]:
    selected: dict[str, str] = {}
    current, level = "", -1
    for line in tree.splitlines():
        indent = len(line) - len(line.lstrip())
        match = re.search(r'- combobox ("(?:[^"\\]|\\.)*")', line)
        if match:
            current, level = json.loads(match.group(1)), indent
            continue
        if current and indent <= level and line.strip():
            current = ""
        if current and "[selected]" in line:
            option = re.search(r'- option ("(?:[^"\\]|\\.)*")', line)
            if option:
                selected[current] = json.loads(option.group(1))
    return selected


def observe_page(page: Any, seq: int) -> Snapshot:
    """Thu thập `Snapshot` DOM/WAI-ARIA sạch từ trình duyệt (tách biệt hoàn toàn khỏi Working Memory)."""
    snap_id = f"s{seq}"
    raw = _capture(page, snap_id)
    refs = [_to_ref(it) for it in raw["items"] if float(it.get("opacity", 1.0)) >= INVISIBLE_OPACITY]
    tree = aria_tree(page)
    selected = _selected_labels(tree)
    for ref in refs:
        if ref.get("role") == "combobox" and ref.get("name") in selected:
            ref["selected_label"] = selected[ref["name"]]

    return {
        "snapshot_id": snap_id,
        "refs": refs,
        "text": str(raw.get("text") or "")[:MAX_SNAPSHOT_CHARS],
        "ax_tree": tree,
        "alerts": list(raw.get("alerts") or []),
        "statuses": list(raw.get("statuses") or []),
        "url": str(raw.get("url") or ""),
        "main_label": str(raw.get("main_label") or ""),
        "busy": bool(raw.get("busy") or raw.get("pending_fetch")),
    }
