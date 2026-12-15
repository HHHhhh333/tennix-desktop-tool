# -*- coding: utf-8 -*-
"""批量任务：名字替换、头像替换、敏感字测试。

执行策略：全程不重启 App，只在开始时进入一次个人信息页，之后停留本页连续执行。
报告策略：一次运行 = 一份报告，报告内每条结果都带「结论 + 原因」。
"""

import base64
import json
import re
import time
from datetime import datetime
from pathlib import Path

from controller import PauseSignal
from profile_actions import (
    change_avatar_fast,
    get_current_name,
    open_profile,
    restore_ime,
    set_name_fast,
    test_sensitive_word_fast,
)
from runner import REPORTS, ROOT, take_screenshot

DATA = ROOT / "data"
DATA.mkdir(exist_ok=True)

FILES = {
    "names": DATA / "names.txt",
    "sensitive": DATA / "sensitive_words.txt",
}

KIND_LABEL = {
    "name": "批量修改名字",
    "avatar": "批量更换头像",
    "sensitive": "敏感字测试",
    "quick": "连续测试",
}


def read_list(kind):
    path = FILES.get(kind)
    if not path or not path.exists():
        return []
    return [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def write_list(kind, content):
    path = FILES.get(kind)
    if not path:
        raise RuntimeError("未知列表类型: " + str(kind))
    path.write_text(content, encoding="utf-8")
    return path.name


AVATAR_FOLDER = DATA / "avatars"
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp")
MAX_IMAGE_BYTES = 12 * 1024 * 1024  # 单张上限 12MB，避免超大文件撑爆内存
MIME_EXT = {
    "image/png": ".png", "image/jpeg": ".jpg",
    "image/webp": ".webp",
}


def avatar_files():
    folder = AVATAR_FOLDER
    if not folder.exists():
        return []
    return sorted(str(p) for p in folder.iterdir()
                  if p.is_file() and p.suffix.lower() in IMAGE_EXTS)


def _safe_name(raw):
    """把上传文件名洗干净，只保留安全字符，避免路径穿越。"""
    name = Path(str(raw or "")).name
    name = re.sub(r"[^0-9A-Za-z._\-\u4e00-\u9fff]", "_", name).strip("._")
    return name or "avatar.png"


def save_avatar_images(images):
    """保存网页上传的图片。

    images: [{"name": 原文件名, "base64": 纯 base64 字符串}, ...]
    返回 {"saved": [文件名], "failed": [{"name", "error"}]}。
    """
    AVATAR_FOLDER.mkdir(parents=True, exist_ok=True)
    saved, failed = [], []
    for item in images:
        if not isinstance(item, dict):
            continue
        raw_name = _safe_name(item.get("name"))
        b64 = str(item.get("base64") or "")
        # 允许前端带 data URL 前缀
        if "," in b64 and b64.strip().startswith("data:"):
            b64 = b64.split(",", 1)[1]
        try:
            data = base64.b64decode(b64, validate=True)
        except Exception:
            failed.append({"name": raw_name, "error": "图片数据无效"})
            continue
        if not data:
            failed.append({"name": raw_name, "error": "图片为空"})
            continue
        if len(data) > MAX_IMAGE_BYTES:
            failed.append({"name": raw_name, "error": "图片超过 12MB"})
            continue
        # 校验扩展名：原文件名合法则用原名，否则按 MIME 猜测
        ext = Path(raw_name).suffix.lower()
        if ext not in IMAGE_EXTS:
            failed.append({"name": raw_name, "error": "仅支持 png/jpg/jpeg/webp"})
            continue
        # 去重：同名但内容不同则加序号
        stem = Path(raw_name).stem
        candidate = AVATAR_FOLDER / (stem + ext)
        n = 1
        while candidate.exists() and candidate.read_bytes() != data:
            candidate = AVATAR_FOLDER / ("{}_{}{}".format(stem, n, ext))
            n += 1
        if candidate.exists():
            saved.append(candidate.name)  # 内容完全相同，视为已存在
            continue
        candidate.write_bytes(data)
        saved.append(candidate.name)
    return {"saved": saved, "failed": failed}


def delete_avatar_image(name):
    """删除 data/avatars 下指定图片，返回 (成功与否, 原因)。

    Windows 上图片若正被浏览器/看图软件占用，unlink 会抛 WinError 32；
    这里重试 3 次并把真实原因返回，避免"有时删不掉且不知道为什么"。
    """
    target = AVATAR_FOLDER / Path(str(name or "")).name
    if not target.is_file() or target.suffix.lower() not in IMAGE_EXTS:
        return False, "图片不存在"
    for attempt in range(3):
        try:
            target.unlink()
            return True, ""
        except Exception as exc:
            if attempt < 2:
                time.sleep(0.2 * (attempt + 1))
            else:
                return False, str(exc)


def verdict(status, kind, value, detail, original_name=None):
    """根据执行状态生成人类可读的「结论 + 原因」。"""
    if status == "PASS":
        if kind == "name":
            result = "通过"
            reason = "名字已成功修改为「{}」，页面回显与输入一致；全程停留在个人信息页，未重启 App。".format(value)
        elif kind == "avatar":
            result = "通过"
            reason = ("头像已成功更换为「{}」，且已确认选中的是这张目标图（不是图库旧图）；"
                      "页面仍停留在个人信息页，未重启 App。截图见下方证据。").format(value)
        else:
            result = "通过"
            reason = detail or "所有步骤执行成功。"
    elif status == "FAIL":
        result = "不通过"
        reason = detail or "执行过程中出现异常，未完成校验。"
    elif status == "BLOCKED":
        result = "通过"
        reason = "敏感词「{}」被 App 拦截，名字未能改成该词，说明敏感字过滤生效。".format(value)
    elif status == "ACCEPTED":
        result = "不通过"
        reason = ("敏感词「{}」未被 App 拦截，名字被成功改成了该词，说明敏感字过滤失效；"
                  "任务已自动把名字恢复为「{}」。").format(value, original_name)
    else:
        result = status
        reason = detail or ""
    return result, reason


def finalize_report(report):
    """给报告补上可读汇总，写盘并返回。"""
    run_id = report["run_id"]
    total = report["total"]
    passed = report["passed"]
    failed = report["failed"]
    stopped = report.get("stopped", False)
    label = KIND_LABEL.get(report.get("kind", ""), "冒烟/回归用例")
    if stopped:
        summary = "{}：已手动停止，已完成 {} 条（通过 {} / 不通过 {}），剩余未执行。".format(
            label, total, passed, failed)
    elif failed == 0:
        summary = "{}：共 {} 条，全部通过，通过率 100%。".format(label, total)
    else:
        summary = "{}：共 {} 条，通过 {} 条，不通过 {} 条，通过率 {:.1f}%。".format(
            label, total, passed, failed, passed * 100.0 / total if total else 0)
    report["title"] = label
    report["summary"] = summary
    path = REPORTS / (run_id + ".json")
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    report["report_file"] = path.name
    return report


def run_batch(kind, items, progress=None, run_id=None, control=None):
    """执行批量任务，返回报告。所有改名字/敏感字操作均不重启 App。"""
    if not run_id:
        run_id = "B" + datetime.now().strftime("%Y%m%d_%H%M%S")
    original_name = None
    if kind in ("name", "sensitive"):
        # 只进入一次个人信息页，之后全程停留本页
        try:
            original_name = get_current_name()
        except Exception:
            try:
                open_profile()
            except Exception:
                pass

    results = []
    total = len(items)

    for index, item in enumerate(items, start=1):
        # 一条数据可能被暂停打断多次；每次都从头重试，保证结果干净。
        while True:
            if control:
                control.wait()
                if control.stopped:
                    break
            label = Path(item).name if kind == "avatar" else str(item)
            if progress:
                progress(run_id, index, total, "执行中: " + label)
            entry = {"index": index, "value": label, "status": "", "result": "",
                     "reason": "", "detail": "", "screenshot": ""}
            try:
                if kind == "name":
                    ok, detail = set_name_fast(str(item), control=control)
                    status = "PASS" if ok else "FAIL"
                    entry["status"] = status
                    entry["detail"] = detail
                    entry["screenshot"] = take_screenshot(run_id, "name_" + str(index))
                    entry["result"], entry["reason"] = verdict(status, kind, label, detail)

                elif kind == "avatar":
                    ok, shot, detail = change_avatar_fast(str(item), run_id, control=control)
                    status = "PASS" if ok else "FAIL"
                    entry["status"] = status
                    entry["detail"] = detail
                    entry["screenshot"] = shot
                    entry["result"], entry["reason"] = verdict(status, kind, label, detail)

                elif kind == "sensitive":
                    status, shot, detail = test_sensitive_word_fast(
                        str(item), original_name, run_id, control=control)
                    entry["status"] = status
                    entry["detail"] = detail
                    entry["screenshot"] = shot
                    entry["result"], entry["reason"] = verdict(status, kind, label, detail, original_name)

                else:
                    raise RuntimeError("未知任务类型: " + str(kind))
            except PauseSignal:
                # 暂停发生在这条执行途中：界面已由下层清理，等恢复后从头重做这一条。
                if control:
                    if progress:
                        progress(run_id, index - 1, total, "已暂停，等待继续")
                    control.wait()
                    if control.stopped:
                        break
                continue
            except Exception as exc:
                entry["status"] = "FAIL"
                entry["detail"] = str(exc)
                entry["result"], entry["reason"] = verdict("FAIL", kind, label, str(exc))
            results.append(entry)
            break
        if control and control.stopped:
            break

    if original_name and kind in ("name", "sensitive"):
        try:
            set_name_fast(original_name)
        except Exception:
            pass
    restore_ime()

    passed = sum(1 for r in results if r["status"] in ("PASS", "BLOCKED"))
    report = {
        "run_id": run_id,
        "kind": kind,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "device": _device(),
        "total": len(results),
        "planned": total,
        "passed": passed,
        "failed": len(results) - passed,
        "stopped": bool(control and control.stopped),
        "original_name": original_name,
        "results": results,
    }
    return finalize_report(report)


def run_quick_batch(names, avatars, progress=None, run_id=None, control=None):
    """连续测试：只进一次个人信息页，之后不重启 App，连续改名字和头像。"""
    if not run_id:
        run_id = "Q" + datetime.now().strftime("%Y%m%d_%H%M%S")
    names = [str(n) for n in names if str(n).strip()]
    avatars = [str(a) for a in avatars if str(a).strip()]

    original_name = get_current_name()  # 仅此处进入一次个人信息页
    results = []
    total = max(len(names), len(avatars))

    for index in range(total):
        if control:
            control.wait()
            if control.stopped:
                break

        if index < len(names):
            name = names[index]
            while True:
                if control:
                    control.wait()
                    if control.stopped:
                        break
                if progress:
                    progress(run_id, index + 1, total, "连续修改名字: " + name)
                entry = {"index": len(results) + 1, "value": "名字: " + name,
                         "status": "", "result": "", "reason": "", "detail": "", "screenshot": ""}
                try:
                    ok, detail = set_name_fast(name, control=control)
                    status = "PASS" if ok else "FAIL"
                    entry["status"] = status
                    entry["detail"] = detail
                    entry["screenshot"] = take_screenshot(run_id, "quick_name_" + str(index + 1))
                    entry["result"], entry["reason"] = verdict(status, "name", name, detail)
                except PauseSignal:
                    if control:
                        if progress:
                            progress(run_id, index, total, "已暂停，等待继续")
                        control.wait()
                        if control.stopped:
                            break
                    continue
                except Exception as exc:
                    entry["status"] = "FAIL"
                    entry["detail"] = str(exc)
                    entry["result"], entry["reason"] = verdict("FAIL", "name", name, str(exc))
                results.append(entry)
                break
            if control and control.stopped:
                break

        if index < len(avatars):
            avatar = avatars[index]
            label = Path(avatar).name
            while True:
                if control:
                    control.wait()
                    if control.stopped:
                        break
                if progress:
                    progress(run_id, index + 1, total, "连续更换头像: " + label)
                entry = {"index": len(results) + 1, "value": "头像: " + label,
                         "status": "", "result": "", "reason": "", "detail": "", "screenshot": ""}
                try:
                    ok, shot, detail = change_avatar_fast(avatar, run_id, control=control)
                    status = "PASS" if ok else "FAIL"
                    entry["status"] = status
                    entry["detail"] = detail
                    entry["screenshot"] = shot
                    entry["result"], entry["reason"] = verdict(status, "avatar", label, detail)
                except PauseSignal:
                    if control:
                        if progress:
                            progress(run_id, index, total, "已暂停，等待继续")
                        control.wait()
                        if control.stopped:
                            break
                    continue
                except Exception as exc:
                    entry["status"] = "FAIL"
                    entry["detail"] = str(exc)
                    entry["result"], entry["reason"] = verdict("FAIL", "avatar", label, str(exc))
                results.append(entry)
                break
            if control and control.stopped:
                break

    if original_name:
        try:
            set_name_fast(original_name)
        except Exception:
            pass
    restore_ime()

    passed = sum(1 for r in results if r["status"] == "PASS")
    report = {
        "run_id": run_id,
        "kind": "quick",
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "device": _device(),
        "total": len(results),
        "planned": total,
        "passed": passed,
        "failed": len(results) - passed,
        "stopped": bool(control and control.stopped),
        "original_name": original_name,
        "results": results,
    }
    return finalize_report(report)


def _device():
    from runner import device_info
    try:
        return device_info()
    except Exception:
        return {}
