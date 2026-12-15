# -*- coding: utf-8 -*-
"""图像特征定位：用 OpenCV 模板匹配在真机截图中找到图片位置。

模板图由「真机录制」页面框选截图区域生成，保存到 data/image_templates/。
执行用例时 tap_image / assert_image 步骤调用本模块定位并点击。
"""

import base64
import json
import re
import subprocess
import time
from pathlib import Path

from runner import ROOT, ART

TPL_DIR = ROOT / "data" / "image_templates"
TPL_DIR.mkdir(parents=True, exist_ok=True)
META_FILE = TPL_DIR / "index.json"


def _safe_name(name):
    """保留中文、字母、数字、下划线、短横线，去掉危险字符。"""
    name = str(name or "").strip()
    name = re.sub(r"[^\w\u4e00-\u9fff_-]", "_", name)
    return name[:60] or "tpl"


def _load_meta():
    try:
        return json.loads(META_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_meta(meta):
    META_FILE.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")


def save_template(name, data_url):
    """保存一张模板图。data_url 为 base64 dataURL 或纯 base64。返回元信息 dict。"""
    import cv2
    import numpy as np

    safe = _safe_name(name)
    raw = str(data_url or "")
    if "," in raw and raw.strip().startswith("data:"):
        raw = raw.split(",", 1)[1]
    img_bytes = base64.b64decode(raw)
    arr = np.frombuffer(img_bytes, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("图片数据无法解码，请确认是有效的 PNG/JPG")

    filename = safe + ".png"
    # 用 imencode + 二进制写入，规避 OpenCV 在 Windows 中文路径下 imwrite 失效
    ok, buf = cv2.imencode(".png", img)
    if not ok:
        raise ValueError("模板图编码失败")
    (TPL_DIR / filename).write_bytes(buf.tobytes())
    meta = _load_meta()
    meta[filename] = {
        "name": str(name or "").strip() or safe,
        "file": filename,
        "w": int(img.shape[1]),
        "h": int(img.shape[0]),
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    _save_meta(meta)
    return meta[filename]


def list_templates():
    meta = _load_meta()
    items = []
    for fn, info in meta.items():
        path = TPL_DIR / fn
        if not path.exists():
            continue
        item = dict(info)
        item["file"] = fn
        items.append(item)
    items.sort(key=lambda x: x.get("created_at", ""), reverse=True)
    return items


def delete_template(filename):
    fn = Path(str(filename or "")).name
    meta = _load_meta()
    if fn in meta:
        del meta[fn]
        _save_meta(meta)
    path = TPL_DIR / fn
    if path.exists():
        try:
            path.unlink()
        except Exception:
            pass
    return True


def capture_screen():
    """截取当前真机画面到内存，返回 cv2 图像。"""
    import cv2
    import numpy as np

    out = subprocess.run(
        ["adb", "exec-out", "screencap", "-p"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=25,
    )
    if out.returncode != 0 or not out.stdout:
        raise RuntimeError("截图失败：" + out.stderr.decode("utf-8", "ignore")[:200])
    arr = np.frombuffer(out.stdout, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        raise RuntimeError("截图解码失败")
    return img


def find_image(template_file, threshold=0.85, screen=None, scale_range=(0.5, 1.0)):
    """在 screen（默认当前截图）中查找模板图，返回 (x, y, confidence)。

    x/y 为匹配区域中心点（设备像素坐标）。找不到时 confidence < threshold，
    仍返回结果由调用方判断。threshold 越高越严格。
    """
    import cv2
    import numpy as np

    fn = Path(str(template_file or "")).name
    tpl_path = TPL_DIR / fn
    if not tpl_path.exists() and not fn.lower().endswith((".png", ".jpg", ".jpeg")):
        # 兼容只传模板名（无后缀）的情况
        fn = fn + ".png"
        tpl_path = TPL_DIR / fn
    if not tpl_path.exists():
        raise FileNotFoundError("图像模板不存在：" + fn)

    # 同样用二进制读取 + imdecode，兼容中文路径
    tpl_arr = np.frombuffer(tpl_path.read_bytes(), dtype=np.uint8)
    tpl = cv2.imdecode(tpl_arr, cv2.IMREAD_COLOR)
    if tpl is None:
        raise ValueError("图像模板无法读取：" + fn)

    screen = screen if screen is not None else capture_screen()
    if screen is None:
        raise RuntimeError("没有可匹配的屏幕画面")

    best_val = -1.0
    best_center = None
    best_size = None
    # 多尺度匹配：先按模板原尺寸，再尝试若干缩放，兼容分辨率/密度变化
    th, tw = tpl.shape[:2]
    scales = [1.0]
    lo, hi = scale_range
    for s in (0.75, 0.875, 1.125, 1.25, lo):
        if lo <= s <= hi and s not in scales:
            scales.append(s)

    for s in scales:
        cur = tpl if s == 1.0 else cv2.resize(tpl, None, fx=s, fy=s,
                                              interpolation=cv2.INTER_AREA)
        ch, cw = cur.shape[:2]
        if ch > screen.shape[0] or cw > screen.shape[1]:
            continue
        try:
            res = cv2.matchTemplate(screen, cur, cv2.TM_CCOEFF_NORMED)
        except Exception:
            continue
        _, max_val, _, max_loc = cv2.minMaxLoc(res)
        if max_val > best_val:
            best_val = float(max_val)
            best_center = (int(max_loc[0] + cw / 2), int(max_loc[1] + ch / 2))
            best_size = (cw, ch)

    if best_center is None:
        return {"found": False, "score": 0.0, "x": None, "y": None,
                "threshold": threshold, "template": fn}
    return {
        "found": best_val >= float(threshold),
        "score": round(best_val, 4),
        "x": best_center[0], "y": best_center[1],
        "w": best_size[0], "h": best_size[1],
        "threshold": threshold, "template": fn,
    }


def tap_image(template_file, threshold=0.85, dry_run=False, screenshot=None):
    """在当前屏幕查找图像模板并点击其中心。dry_run=True 只定位不点击。"""
    result = find_image(template_file, threshold, screenshot)
    if not result.get("found"):
        raise AssertionError(
            "图像未匹配到：{}（最高相似度 {}，阈值 {}）".format(
                result.get("template"), result.get("score"), result.get("threshold")))
    if not dry_run:
        from runner import adb
        adb("shell", "input", "tap", result["x"], result["y"])
    result["tapped"] = not dry_run
    return result
