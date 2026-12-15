# -*- coding: utf-8 -*-
"""ADB 执行器：在当前 USB 连接的 Android 设备上执行测试用例。"""

import os
import subprocess
import time
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

from cases import all_cases

# 设备上有多个 TENNIX 版本，包名/启动 Activity 各不相同。
# 默认仍用 dev 版，页面可通过 set_package() 切换后执行自动化。
APP_ACTIVITIES = {
    "com.tenniix.app.dev": "com.example.tennis_robot_app.MainActivity",
    "com.cloudhearing.tennix": "com.example.tennis_robot_app.MainActivity",
    "com.cloudhearing.tennix.test": "com.cloudhearing.tennix.tennix.MainActivity",
}
PKG = "com.tenniix.app.dev"
ACTIVITY = PKG + "/" + APP_ACTIVITIES[PKG]
ROOT = Path(__file__).resolve().parent
ART = ROOT / "artifacts"
REPORTS = ROOT / "reports"
ART.mkdir(exist_ok=True)
REPORTS.mkdir(exist_ok=True)


def _adb_env():
    """构造 adb 调用环境。

    Git Bash(MSYS) 会把 '/sdcard/...' 当成 Windows 路径做转换，
    导致 uiautomator dump 把文件写到错误位置。MSYS_NO_PATHCONV=1 可禁用该转换。
    """
    env = os.environ.copy()
    env["MSYS_NO_PATHCONV"] = "1"
    return env


def adb(*args, timeout=20):
    """调用 adb，返回 stdout；失败时抛异常。"""
    cmd = ["adb"] + [str(a) for a in args]
    proc = subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        env=_adb_env(),
    )
    if proc.returncode != 0:
        raise RuntimeError("adb 命令失败: " + " ".join(cmd) + " -> " + proc.stderr.strip())
    return proc.stdout.strip()


def set_package(pkg=None):
    """切换当前操作的 App 版本；传 None 时恢复默认 dev 版。

    返回 (package, activity)。未知包名会尝试用 pm dump 解析 launcher Activity。
    """
    global PKG, ACTIVITY
    if not pkg or pkg == "com.tenniix.app.dev":
        PKG = "com.tenniix.app.dev"
        ACTIVITY = PKG + "/" + APP_ACTIVITIES[PKG]
        return PKG, ACTIVITY

    PKG = pkg
    activity = APP_ACTIVITIES.get(pkg)
    if not activity:
        # 自动解析该包的 launcher Activity
        try:
            out = adb("shell", "cmd", "package", "resolve-activity", "--brief", pkg)
            for line in reversed(out.splitlines()):
                if line.startswith(pkg + "/"):
                    activity = line.split("/", 1)[1].strip()
                    break
        except Exception:
            activity = None
        activity = activity or "com.example.tennis_robot_app.MainActivity"
        APP_ACTIVITIES[pkg] = activity
    ACTIVITY = pkg + "/" + activity
    return PKG, ACTIVITY


def list_installed_apps():
    """列出设备上已安装的 TENNIX 版本，供页面下拉选择。"""
    try:
        out = adb("shell", "pm", "list", "packages")
    except Exception:
        out = ""
    packages = []
    for line in out.splitlines():
        if line.startswith("package:"):
            pkg = line.split(":", 1)[1].strip()
            if "tenni" in pkg.lower():
                packages.append(pkg)
    return {
        "packages": packages,
        "current": PKG,
        "activities": {p: APP_ACTIVITIES.get(p, "") for p in packages},
    }


def device_info():
    """读取已连接设备信息。"""
    try:
        out = adb("devices", "-l")
    except Exception as exc:
        return {"connected": False, "error": str(exc), "package": PKG}

    serial = None
    for line in out.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "device":
            serial = parts[0]
            break
    if not serial:
        return {"connected": False, "error": "未发现已授权的 Android 设备", "package": PKG}

    def prop(name):
        try:
            return adb("-s", serial, "shell", "getprop", name)
        except Exception:
            return ""

    return {
        "connected": True,
        "serial": serial,
        "model": prop("ro.product.model") or "未知机型",
        "android": prop("ro.build.version.release") or "未知版本",
        "package": PKG,
        "activity": ACTIVITY,
    }


def dump_ui_text(retries=3):
    """导出控件树并返回所有可断言文本（带重试，规避系统图库页偶发 dump 失败）。"""
    local = ART / "_current.xml"
    last = None
    for attempt in range(retries):
        try:
            # 先删旧文件，避免 dump 失败时 pull 到过期内容
            try:
                adb("shell", "rm", "-f", "/sdcard/window.xml")
            except Exception:
                pass
            result = adb("shell", "uiautomator", "dump", "/sdcard/window.xml")
            adb("pull", "/sdcard/window.xml", str(local))
            tree = ET.parse(str(local))
            texts = []
            for node in tree.iter("node"):
                for key in ("text", "content-desc"):
                    value = node.attrib.get(key, "").strip()
                    if value:
                        texts.append(value)
            return "\n".join(texts)
        except Exception as exc:
            last = exc
            time.sleep(0.5 * (attempt + 1))
    raise last


def dump_ui_nodes(retries=3):
    """导出当前控件树节点（含 text / content-desc / 可点击 / 中心坐标），供真机录制用例使用。"""
    local = ART / "_live_nodes.xml"
    last = None
    for attempt in range(retries):
        try:
            try:
                adb("shell", "rm", "-f", "/sdcard/window.xml")
            except Exception:
                pass
            adb("shell", "uiautomator", "dump", "/sdcard/window.xml")
            adb("pull", "/sdcard/window.xml", str(local))
            tree = ET.parse(str(local))
            nodes = []
            for node in tree.iter("node"):
                text = node.attrib.get("text", "").strip()
                desc = node.attrib.get("content-desc", "").strip()
                cls = node.attrib.get("class", "").split(".")[-1]
                rid = node.attrib.get("resource-id", "").strip()
                pkg = node.attrib.get("package", "").strip()
                checkable = node.attrib.get("checkable") == "true"
                checked = node.attrib.get("checked") == "true"
                clickable = node.attrib.get("clickable") == "true"
                enabled = node.attrib.get("enabled") == "true"
                bounds = node.attrib.get("bounds", "")
                m = __import__("re").match(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", bounds)
                x = y = None
                w = h = 0
                if m:
                    x1, y1, x2, y2 = map(int, m.groups())
                    x, y = (x1 + x2) // 2, (y1 + y2) // 2
                    w, h = x2 - x1, y2 - y1
                if not (text or desc or clickable or rid):
                    continue
                nodes.append({
                    "text": text, "desc": desc, "cls": cls,
                    "rid": rid, "package": pkg,
                    "checkable": checkable, "checked": checked,
                    "clickable": clickable, "enabled": enabled,
                    "x": x, "y": y, "w": w, "h": h,
                })
            return nodes
        except Exception as exc:
            last = exc
            time.sleep(0.4 * (attempt + 1))
    raise last


def find_text_node(keyword, exact=False, nodes=None):
    """按文本/描述在控件树中查找节点：精确优先、可点击优先；找不到返回 None。"""
    kw = str(keyword or "").strip()
    if not kw:
        return None
    if nodes is None:
        try:
            nodes = dump_ui_nodes()
        except Exception:
            nodes = []
    matched = []
    for n in nodes:
        text = (n.get("text") or "").strip()
        desc = (n.get("desc") or "").strip()
        if text == kw:
            score = 0
        elif desc == kw:
            score = 1
        elif not exact and kw in text:
            score = 2
        elif not exact and kw in desc:
            score = 3
        else:
            continue
        priority = 0 if (n.get("clickable") and n.get("x") is not None) else 1
        matched.append(((priority, score), n))
    if not matched:
        return None
    matched.sort(key=lambda pair: pair[0])
    return matched[0][1]


def find_node_by_attrs(rid=None, cls=None, text=None, desc=None,
                       clickable=None, enabled=None, exact=True, nodes=None):
    """按控件特征组合定位节点（控件特征定位）。

    支持 resource-id / class / text / content-desc / 可点击 / 可用 组合匹配。
    rid/text/desc 默认精确匹配，exact=False 时为包含匹配。
    返回 (node, matched_attrs_desc)；找不到返回 (None, reason)。
    """
    def norm(v):
        return str(v or "").strip()

    rid, cls, text, desc = norm(rid), norm(cls), norm(text), norm(desc)
    if not any((rid, cls, text, desc)) and clickable is None and enabled is None:
        return None, "未提供任何控件特征"

    if nodes is None:
        try:
            nodes = dump_ui_nodes()
        except Exception:
            nodes = []

    def match_value(actual, expected, is_exact):
        a = norm(actual)
        if is_exact:
            # resource-id 允许带包名前缀的完整形式与短名互换
            if expected and (":" in expected or ":" in a) and expected.split("/")[-1] == a.split("/")[-1]:
                return True
            return a == expected
        return bool(expected) and expected in a

    candidates = []
    for n in nodes:
        if rid and not match_value(n.get("rid"), rid, exact):
            continue
        if cls and not match_value(n.get("cls"), cls.split(".")[-1], exact):
            continue
        if text and not match_value(n.get("text"), text, exact):
            continue
        if desc and not match_value(n.get("desc"), desc, exact):
            continue
        if clickable is not None and bool(n.get("clickable")) != bool(clickable):
            continue
        if enabled is not None and bool(n.get("enabled")) != bool(enabled):
            continue
        if n.get("x") is None:
            continue
        # 打分：可点击优先，resource-id 精确优先
        score = 0
        if n.get("clickable"):
            score -= 10
        if rid and norm(n.get("rid")) == rid:
            score -= 5
        if text and norm(n.get("text")) == text:
            score -= 3
        candidates.append((score, n))

    if not candidates:
        parts = []
        for k, v in (("resource-id", rid), ("class", cls), ("text", text), ("desc", desc)):
            if v:
                parts.append("{}={}".format(k, v))
        if clickable is not None:
            parts.append("clickable={}".format(clickable))
        if enabled is not None:
            parts.append("enabled={}".format(enabled))
        return None, "未匹配到控件：" + ", ".join(parts)
    candidates.sort(key=lambda p: p[0])
    node = candidates[0][1]
    label = node.get("rid") or node.get("text") or node.get("desc") or node.get("cls") or "控件"
    return node, "控件特征命中：" + str(label) + " ({},{})".format(node["x"], node["y"])


def tap_node_node(rid=None, cls=None, text=None, desc=None,
                  clickable=None, enabled=None, exact=True, nodes=None):
    """按控件特征定位并点击，返回日志字符串，找不到则抛异常。"""
    node, info = find_node_by_attrs(rid, cls, text, desc, clickable, enabled, exact, nodes)
    if not node:
        raise AssertionError(info)
    x, y = int(node["x"]), int(node["y"])
    adb("shell", "input", "tap", x, y)
    return info + "，已点击 ({},{})".format(x, y)


def tap_text_node(keyword, exact=False, nodes=None):
    """按文字定位并点击节点中心，返回日志；找不到或不可点击则抛 AssertionError。"""
    node = find_text_node(keyword, exact=exact, nodes=nodes)
    if not node or node.get("x") is None:
        raise AssertionError("未找到可点击的文字: " + str(keyword))
    x, y = int(node["x"]), int(node["y"])
    adb("shell", "input", "tap", x, y)
    label = node.get("text") or node.get("desc") or str(keyword)
    return "已按文字点击「{}」({},{})".format(label, x, y)


def text_exists(keyword, exact=False, nodes=None):
    """判断控件树中是否存在指定文字（不要求可点击）。"""
    return find_text_node(keyword, exact=exact, nodes=nodes) is not None


def device_action(action, x=None, y=None, seconds=None, text=None, name=None, **kw):
    """真机调试：执行单个设备动作并写入日志字符串。"""
    if action == "restart":
        restart_app()
        return "已重启 App"
    if action == "wake":
        wake_and_unlock()
        return "已唤醒并解锁屏幕"
    if action == "tap":
        adb("shell", "input", "tap", int(x), int(y))
        return "点击坐标 ({}, {})".format(x, y)
    if action == "tap_text":
        return tap_text_node(text, exact=bool(kw.get("exact", False)))
    if action == "tap_node":
        return tap_node_node(
            rid=kw.get("rid"), cls=kw.get("cls"), text=kw.get("text"),
            desc=kw.get("desc"),
            clickable=kw.get("clickable"), enabled=kw.get("enabled"),
            exact=bool(kw.get("exact", True)),
        )
    if action == "find_node":
        node, info = find_node_by_attrs(
            rid=kw.get("rid"), cls=kw.get("cls"), text=kw.get("text"),
            desc=kw.get("desc"),
            clickable=kw.get("clickable"), enabled=kw.get("enabled"),
            exact=bool(kw.get("exact", True)),
        )
        return info
    if action == "tap_image":
        from image_match import tap_image as _tap_image
        res = _tap_image(kw.get("template"), threshold=float(kw.get("threshold", 0.85)))
        return "图像点击：模板 {} 相似度 {} 坐标 ({},{})".format(
            res.get("template"), res.get("score"), res.get("x"), res.get("y"))
    if action == "find_image":
        from image_match import find_image as _find_image
        res = _find_image(kw.get("template"), threshold=float(kw.get("threshold", 0.85)))
        return "图像定位：模板 {} 相似度 {}（阈值 {}）{} 坐标 ({},{})".format(
            res.get("template"), res.get("score"), res.get("threshold"),
            "命中" if res.get("found") else "未命中", res.get("x"), res.get("y"))
    if action == "back":
        adb("shell", "input", "keyevent", "4")
        return "返回上一页"
    if action == "home":
        adb("shell", "input", "keyevent", "3")
        return "回到桌面"
    if action == "sleep":
        time.sleep(float(seconds or 1))
        return "等待 {} 秒".format(seconds or 1)
    if action == "dump":
        return dump_ui_text()
    if action == "screenshot":
        return "截图: " + take_screenshot("live", name or "screen")
    raise ValueError("未知设备动作: " + str(action))


def take_screenshot(run_id, name):
    """保存截图，返回文件名。"""
    safe = "".join(c for c in name if c.isalnum() or c in "_-")
    filename = "{}_{}.png".format(run_id, safe)
    path = ART / filename
    with open(str(path), "wb") as fh:
        subprocess.run(
            ["adb", "exec-out", "screencap", "-p"],
            stdout=fh,
            stderr=subprocess.PIPE,
            check=True,
            timeout=25,
        )
    return filename


def wake_and_unlock():
    """唤醒屏幕；无密码锁屏时直接解锁。"""
    power = adb("shell", "dumpsys", "power")
    if "mWakefulness=Awake" not in power:
        adb("shell", "input", "keyevent", "26")
        time.sleep(0.4)
    adb("shell", "input", "keyevent", "82")
    time.sleep(0.3)


def restart_app():
    wake_and_unlock()
    adb("shell", "am", "force-stop", PKG)
    time.sleep(0.3)
    adb("shell", "am", "start", "-n", ACTIVITY)
    time.sleep(0.8)


def execute_step(step, ctx):
    """执行单个步骤，并把日志写入 ctx。"""
    action = step.get("action")
    log = ctx["log"]

    if action == "restart_app":
        restart_app()
        log.append("重启 App 到首页")

    elif action == "sleep":
        time.sleep(float(step.get("seconds", 1)))

    elif action == "tap":
        x, y = int(step["x"]), int(step["y"])
        adb("shell", "input", "tap", x, y)
        log.append("点击坐标 ({}, {})".format(x, y))

    elif action == "back":
        adb("shell", "input", "keyevent", "4")
        log.append("返回上一页")

    elif action == "tap_text":
        log.append(tap_text_node(step["text"], exact=bool(step.get("exact", False))))

    elif action == "tap_if_text":
        # 判断文字存在才点击：when 存在→点 text；不存在→点 else_text 或跳过
        nodes = dump_ui_nodes()
        when = str(step.get("when", ""))
        target = str(step.get("text") or when)
        if find_text_node(when, nodes=nodes):
            log.append(tap_text_node(target, nodes=nodes))
            log.append("条件点击：文字「{}」存在，已点击「{}」".format(when, target))
        else:
            alt = str(step.get("else_text") or "").strip()
            if alt:
                log.append(tap_text_node(alt, nodes=nodes))
                log.append("条件点击：文字「{}」不存在，改点击「{}」".format(when, alt))
            else:
                log.append("条件点击：文字「{}」不存在，已跳过".format(when))

    elif action == "assert_text":
        keyword = str(step.get("text", ""))
        want = bool(step.get("exists", True))
        got = text_exists(keyword)
        if got != want:
            raise AssertionError("文字断言失败：「{}」{}".format(
                keyword, "应当存在但未找到" if want else "不应存在但出现了"))
        log.append("UI 断言通过: 文字「{}」{}".format(keyword, "存在" if want else "不存在"))

    elif action == "tap_any":
        # 弹窗候选：依次尝试多个候选文字，命中第一个可点击的
        nodes = dump_ui_nodes()
        keywords = [str(k) for k in step.get("texts", []) if str(k).strip()]
        hit = None
        for kw in keywords:
            node = find_text_node(kw, nodes=nodes)
            if node and node.get("x") is not None:
                x, y = int(node["x"]), int(node["y"])
                adb("shell", "input", "tap", x, y)
                hit = kw
                log.append("弹窗候选点击：命中「{}」({},{})".format(kw, x, y))
                break
        if not hit:
            raise AssertionError("弹窗候选均未出现: " + ", ".join(keywords))

    elif action == "dump":
        text = dump_ui_text()
        keywords = step.get("assert_contains", [])
        missing = [k for k in keywords if k not in text]
        if missing:
            raise AssertionError("控件树缺少关键词: " + ", ".join(missing))
        log.append("UI 断言通过: " + " / ".join(keywords))

    elif action == "tap_node":
        # 控件特征定位点击：按 resource-id / class / text / desc 等组合定位
        node, info = find_node_by_attrs(
            rid=step.get("rid"), cls=step.get("cls"), text=step.get("text"),
            desc=step.get("desc"),
            clickable=step.get("clickable"), enabled=step.get("enabled"),
            exact=bool(step.get("exact", True)),
        )
        if not node:
            raise AssertionError(info)
        x, y = int(node["x"]), int(node["y"])
        adb("shell", "input", "tap", x, y)
        log.append(info + "，已点击 ({},{})".format(x, y))

    elif action == "assert_node":
        # 控件特征断言：按属性判断控件存在/不存在
        node, info = find_node_by_attrs(
            rid=step.get("rid"), cls=step.get("cls"), text=step.get("text"),
            desc=step.get("desc"),
            clickable=step.get("clickable"), enabled=step.get("enabled"),
            exact=bool(step.get("exact", True)),
        )
        want = bool(step.get("exists", True))
        got = node is not None
        if got != want:
            raise AssertionError("控件断言失败：" + info if want else "控件断言失败：控件不应存在但出现了")
        log.append("控件断言通过：" + ("存在" if want else "不存在") + "（" + info + "）")

    elif action == "tap_image":
        # 图像特征定位点击：在真机截图中匹配模板图
        from image_match import tap_image as _tap_image
        res = _tap_image(step.get("template"), threshold=float(step.get("threshold", 0.85)))
        log.append("图像匹配点击：模板 {} 相似度 {} 坐标 ({},{})".format(
            res.get("template"), res.get("score"), res.get("x"), res.get("y")))

    elif action == "assert_image":
        # 图像特征断言：判断模板图是否出现在当前画面
        from image_match import find_image as _find_image
        res = _find_image(step.get("template"), threshold=float(step.get("threshold", 0.85)))
        want = bool(step.get("exists", True))
        got = bool(res.get("found"))
        if got != want:
            raise AssertionError("图像断言失败：模板 {} 相似度 {}（阈值 {}，期望{}）".format(
                res.get("template"), res.get("score"), res.get("threshold"),
                "存在" if want else "不存在"))
        log.append("图像断言通过：模板 {} 相似度 {}（{}）".format(
            res.get("template"), res.get("score"), "存在" if want else "不存在"))

    elif action == "screenshot":
        filename = take_screenshot(ctx["run_id"], step["name"])
        ctx["screenshots"].append(filename)
        log.append("截图: " + filename)

    elif action == "app_alive":
        out = adb("shell", "dumpsys", "activity", "activities")
        if PKG not in out:
            raise AssertionError("App 未处于前台")
        log.append("App 进程存活且在前台")

    else:
        raise ValueError("未知动作: " + str(action))


def run_case(case, run_id):
    """执行单个用例，返回结果字典（含结论与原因）。"""
    started = time.time()
    ctx = {"run_id": run_id, "screenshots": [], "log": []}
    status = "PASS"
    error = None

    try:
        for step in case["steps"]:
            execute_step(step, ctx)
    except Exception as exc:
        status = "FAIL"
        error = str(exc)
        ctx["log"].append("失败: " + error)

    if status == "PASS":
        result = "通过"
        # 从日志里提取断言信息，说明为什么通过
        asserts = [line.split("UI 断言通过: ", 1)[1]
                   for line in ctx["log"] if line.startswith("UI 断言通过: ")]
        alive = any("App 进程存活且在前台" in line for line in ctx["log"])
        reasons = []
        if asserts:
            reasons.append("页面控件树包含预期关键元素（" + "；".join(asserts) + "）")
        text_taps = [line for line in ctx["log"]
                     if line.startswith("已按文字点击") or line.startswith("条件点击")
                     or line.startswith("弹窗候选点击")]
        if text_taps:
            reasons.append("按文字定位并点击了目标（" + "；".join(text_taps[:2]) + "）")
        if alive:
            reasons.append("App 进程存活且处于前台")
        if not reasons:
            reasons.append("全部步骤按顺序执行成功，未出现异常")
        reason = "；".join(reasons) + "，故判定通过。"
    else:
        result = "不通过"
        reason = "执行过程中出现异常：" + error + "，故判定不通过。"

    return {
        "id": case["id"],
        "name": case["name"],
        "priority": case["priority"],
        "status": status,
        "result": result,
        "reason": reason,
        "error": error,
        "duration": round(time.time() - started, 2),
        "screenshots": ctx["screenshots"],
        "log": ctx["log"],
    }


def run_suite(case_ids, progress=None, control=None, repeat=1):
    """执行一批用例，生成报告文件。control 支持暂停/停止；repeat 为重复轮次。"""
    run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    try:
        repeat = max(1, min(20, int(repeat)))
    except (TypeError, ValueError):
        repeat = 1
    all_cases_list = all_cases()
    selected = [c for c in all_cases_list if c["id"] in case_ids] if case_ids else all_cases_list
    results = []
    total = len(selected) * repeat          # 总步数 = 用例数 × 轮次

    for rnd in range(1, repeat + 1):
        for index, case in enumerate(selected, start=1):
            if control:
                control.wait()
                if control.stopped:
                    break
            done = len(results) + 1
            if progress:
                label = ("第{}/{}轮 · ".format(rnd, repeat) if repeat > 1 else "")
                progress(run_id, done, total, label + "运行中: " + case["id"] + " " + case["name"])
            result = run_case(case, run_id)
            if repeat > 1:
                result["round"] = rnd          # 标记轮次，报告里区分同一用例的不同执行
            results.append(result)
        if control and control.stopped:
            break

    executed = len(results)
    actually_passed = sum(1 for r in results if r["status"] == "PASS")
    stopped = bool(control and control.stopped)
    rate = round(actually_passed * 100.0 / executed, 1) if executed else 0

    # 每轮通过率（重复运行时单独统计，便于发现偶发失败）
    per_round = []
    if repeat > 1:
        for rnd in range(1, repeat + 1):
            items = [r for r in results if r.get("round") == rnd]
            p = sum(1 for r in items if r["status"] == "PASS")
            per_round.append({"round": rnd, "total": len(items), "passed": p,
                              "failed": len(items) - p})

    prefix = "冒烟/回归（重复 {} 轮）：".format(repeat) if repeat > 1 else "冒烟/回归："
    if stopped:
        summary = prefix + "已手动停止，已完成 {} 条（通过 {} / 不通过 {}），剩余未执行。".format(
            executed, actually_passed, executed - actually_passed)
    elif actually_passed == executed and executed:
        summary = prefix + "共 {} 条，全部通过，通过率 100%。".format(executed)
    else:
        summary = prefix + "共 {} 条，通过 {} 条，不通过 {} 条，通过率 {}%。".format(
            executed, actually_passed, executed - actually_passed, rate)
    report = {
        "run_id": run_id,
        "kind": "smoke",
        "title": "冒烟/回归用例",
        "summary": summary,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "device": device_info(),
        "total": executed,
        "planned": total,
        "passed": actually_passed,
        "failed": executed - actually_passed,
        "pass_rate": rate,
        "stopped": stopped,
        "repeat": repeat,
        "per_round": per_round,
        "results": results,
    }
    path = REPORTS / (run_id + ".json")
    with open(str(path), "w", encoding="utf-8") as fh:
        import json
        json.dump(report, fh, ensure_ascii=False, indent=2)
    report["report_file"] = path.name
    return report
