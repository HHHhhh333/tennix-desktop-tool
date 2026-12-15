# -*- coding: utf-8 -*-
"""TENNIX App 邮箱验证码注册/登录自动化。

流程：创建临时邮箱 → App 输入邮箱 → 点发送验证码 → 从邮箱取码 → 填码 → 勾选协议 → 提交。
邮箱验证码登录本身即"无账号自动注册"，因此不需要单独的注册入口。
"""

import re
import time

from email_service import (create_mailbox, get_messages, wait_for_code,
                           mailbox_for_session)
from backend_api import send_login_code
from profile_actions import clear_input, input_text
from runner import dump_ui_text, restart_app, take_screenshot, set_package

DEFAULT_PASSWORD = "a12345678"

# 登录后 App 弹出「设置密码」页（1272x2772），用控件树 text/desc 定位优先，坐标兜底
PWD_COORD = {
    "pwd_input":     (636, 1132),   # 密码输入框
    "confirm_input": (636, 1412),   # 确认密码输入框
    "submit":        (636, 1940),   # 「设置密码」按钮
    "skip":          (636, 2157),   # 「暂不设置」按钮
}

# 设备分辨率 1272x2772，登录页控件中心点
COORD = {
    "login_entry": (636, 2436),   # 游客首页「登录」
    "email_tab":   (459, 992),    # 「邮箱登录」标签
    "email_input": (636, 1237),   # 邮箱输入框
    "code_input":  (636, 1510),   # 验证码输入框（按钮在同一行右侧）
    "send_code":   (992, 1510),   # 「发送验证码」
    "agree":       (349, 2213),   # 隐私政策勾选框
    "submit":      (636, 2388),   # 「登录」
    # 已登录时退出登录路径：首页→个人中心→设置→退出登录→确认
    "profile_tab":   (893, 2611),
    "settings_item": (636, 2094),
    "logout_item":   (636, 2511),
    "logout_confirm":(864, 1546),
}

# 注册/设置密码后「完善资料」引导页底部「完成，开始训练」按钮（1272x2772）
ONBOARD_COORD = {"finish": (636, 2538)}


def _desc_nodes():
    """返回当前控件树里所有 (content-desc/text, 中心坐标, bounds)。"""
    from runner import dump_ui_nodes
    try:
        return dump_ui_nodes()
    except Exception:
        return []


def _find_by_desc(keyword, nodes=None):
    """按 content-desc / text 精确或包含匹配，返回中心坐标。"""
    nodes = nodes if nodes is not None else _desc_nodes()
    for n in nodes:
        label = (n.get("desc") or "") + " " + (n.get("text") or "")
        if keyword in label and n.get("x") is not None:
            return int(n["x"]), int(n["y"])
    return None


def ensure_login_page(progress=None):
    """确保进入游客登录页：已登录则先退出，再点「登录」。

    返回 True 表示已看到登录入口。使用控件树定位为主，坐标为兜底，
    兼容 dev / release / test 三个版本。
    """
    import time as _t

    def text():
        try:
            return dump_ui_text()
        except Exception:
            return ""

    # 状态驱动：根据当前页面逐步收敛到「邮箱登录」页，最多 8 轮
    for step in range(8):
        t = text()

        # 目标：已在登录页
        if "邮箱登录" in t:
            if progress:
                progress("已进入登录页")
            return True

        # 退出登录确认框
        if "请确认是否要退出登录" in t:
            nodes = _desc_nodes()
            pos = None
            for n in nodes:
                if (n.get("desc") == "确认" or n.get("text") == "确认") \
                        and n.get("x") is not None:
                    pos = (int(n["x"]), int(n["y"]))
                    break
            tap(*(pos or COORD["logout_confirm"]))
            _t.sleep(1.5)
            continue

        # 注册后「完善网球资料」引导页
        if "完善网球资料" in t or "完善资料" in t:
            nodes = _desc_nodes()
            pos = _find_by_desc("保存", nodes) or (1055, 2207)
            tap(*pos)
            _t.sleep(1.5)
            continue

        # 设置密码页残留：点「暂不设置」跳过
        if "设置密码" in t and "暂不设置" in t:
            nodes = _desc_nodes()
            pos = _find_by_desc("暂不设置", nodes) or PWD_COORD["skip"]
            tap(*pos)
            _t.sleep(1.5)
            continue

        # 已登录主界面：个人中心 → 设置 → 退出登录
        if "个人中心" in t:
            if progress:
                progress("当前已登录，先退出登录")
            nodes = _desc_nodes()
            tap(*(_find_by_desc("个人中心", nodes) or COORD["profile_tab"]))
            _t.sleep(1.3)
            nodes = _desc_nodes()
            tap(*(_find_by_desc("设置", nodes) or COORD["settings_item"]))
            _t.sleep(1.3)
            nodes = _desc_nodes()
            tap(*(_find_by_desc("退出登录", nodes) or COORD["logout_item"]))
            _t.sleep(1.3)
            continue

        # 游客首页：点「登录」
        if "登录" in t or "游客" in t:
            nodes = _desc_nodes()
            pos = _find_by_desc("登录", nodes) or COORD["login_entry"]
            tap(*pos)
            _t.sleep(2.0)
            continue

        # 未知页面：等待加载
        _t.sleep(1.0)

    if progress:
        progress("未能进入登录页，当前页面：" + text()[:80])
    return "邮箱登录" in text()


def tap(x, y):
    from runner import adb
    adb("shell", "input", "tap", str(x), str(y))


def wait_text(keyword, timeout=8):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if keyword in dump_ui_text():
            return True
        time.sleep(0.5)
    return False


def _extract_code(text):
    """兜底：直接从一段文本里抽 4-8 位数字验证码。"""
    found = re.findall(r"\b(\d{4,8})\b", text or "")
    return found[-1] if found else ""


def _node_by_label(keyword, nodes=None):
    """按 content-desc / text 找可点击节点，返回 (x, y) 或 None。"""
    from runner import dump_ui_nodes
    if nodes is None:
        try:
            nodes = dump_ui_nodes()
        except Exception:
            nodes = []
    for n in nodes:
        label = (n.get("text") or "") + " " + (n.get("desc") or "")
        if keyword in label and n.get("x") is not None:
            return int(n["x"]), int(n["y"])
    return None


def _password_hints():
    """从控件树 XML 按 hint 精确定位密码输入框，返回 {hint: (x, y)}。

    设置密码页两个框的 hint 分别是「密码」「确认密码」，
    用 hint 匹配比 text 模糊匹配可靠（避免「密码」命中「确认密码」）。
    """
    import re as _re
    import xml.etree.ElementTree as ET
    from runner import ART, adb
    result = {}
    try:
        adb("shell", "rm", "-f", "/sdcard/window.xml")
        adb("shell", "uiautomator", "dump", "/sdcard/window.xml")
        adb("pull", "/sdcard/window.xml", str(ART / "_pwd.xml"))
        tree = ET.parse(str(ART / "_pwd.xml"))
        for node in tree.iter("node"):
            hint = (node.attrib.get("hint") or "").strip()
            if hint not in ("密码", "确认密码"):
                continue
            m = _re.match(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]",
                          node.attrib.get("bounds", ""))
            if m:
                x1, y1, x2, y2 = map(int, m.groups())
                result[hint] = ((x1 + x2) // 2, (y1 + y2) // 2)
    except Exception:
        pass
    return result


def _set_password(progress, check, password=DEFAULT_PASSWORD):
    """登录后在「设置密码」页填入密码并确认；返回 (handled, ok, note)。

    没有该页面时返回 (False, True, '')，不视为失败。
    """
    state = dump_ui_text()
    if "设置密码" not in state and "确认密码" not in state:
        return False, True, ""

    progress("检测到「设置密码」弹窗，自动填入密码 " + password)

    # 用固定坐标（已从控件树验证：密码 1132 / 确认 1412）。
    # 不用 hint 定位：填入后 hint 会消失，导致二次定位错乱。
    pwd_pos = PWD_COORD["pwd_input"]
    confirm_pos = PWD_COORD["confirm_input"]

    def fill(pos):
        tap(*pos)
        time.sleep(0.6)          # 等焦点稳定
        clear_input()
        input_text(password)
        time.sleep(0.6)

    # 逐个填入（新页面输入框初始为空，不需要预先清空）
    fill(pwd_pos)
    fill(confirm_pos)
    check()

    # 验证并补填：hint 仍存在说明该框为空（填入后 hint 消失）
    for _ in range(3):
        hints = _password_hints()
        if not hints:
            break
        if "密码" in hints:
            fill(hints["密码"])
        if "确认密码" in hints:
            fill(hints["确认密码"])
        time.sleep(0.5)

    # 主动点击「设置密码」按钮，直到真正进入后续页面才算成功。
    # 注意：不能用「暂不设置 消失」判断离开——屏幕休眠/中间态时控件树会丢失按钮节点，
    # 导致误判「已离开」而跳过提交（表现为「密码填完却不动，一直停在密码页」）。
    from runner import dump_ui_nodes
    next_page_keys = ("完善资料", "让训练更适合你", "完成，开始训练",
                      "快速开始", "首页", "个人中心")
    for attempt in range(15):
        try:
            state_now = dump_ui_text()
            # 只有看到引导页/主界面特征，才认为提交成功
            if any(k in state_now for k in next_page_keys):
                progress("密码设置完成，已进入下一页")
                return True, True, "已自动设置密码 " + password
            nodes = dump_ui_nodes()
            btn = None
            for n in nodes:
                if (n.get("desc") == "设置密码" or n.get("text") == "设置密码") \
                        and n.get("clickable") and n.get("enabled") \
                        and n.get("x") is not None:
                    btn = (int(n["x"]), int(n["y"]))
                    break
            tap(*(btn or PWD_COORD["submit"]))
        except Exception:
            tap(*PWD_COORD["submit"])
        time.sleep(1.2)
        check()
    return True, False, "密码设置提交后仍停留在设置密码页（未进入引导页/主界面）"


def _finish_onboarding(progress, check):
    """设置密码后 App 进入「完善资料」引导页，点「完成，开始训练」进入主界面。

    若未出现引导页（已经在主界面或跳转中）则安静跳过；返回备注字符串。
    """
    import time as _t

    def state_has(s, *keywords):
        return any(k in s for k in keywords)

    # 最多等待若干轮，兼容跳转较慢的情况
    for attempt in range(10):
        try:
            s = dump_ui_text()
        except Exception:
            s = ""
        check()

        # 已到主界面：出现「首页」「个人中心」「训练」「实战」之一即可认为进入
        if state_has(s, "个人中心", "快速开始") and state_has(s, "首页", "训练", "实战"):
            progress("已进入 App 主界面")
            return "已进入主界面"

        # 出现「完善资料」引导页 → 点「完成，开始训练」
        if state_has(s, "完善资料", "让训练更适合你", "完成，开始训练", "开始训练"):
            nodes = _desc_nodes()
            pos = _find_by_desc("完成，开始训练", nodes) \
                or _find_by_desc("开始训练", nodes) \
                or _find_by_desc("完成", nodes) \
                or ONBOARD_COORD["finish"]
            progress("检测到「完善资料」引导页，点击「完成，开始训练」")
            tap(*pos)
            _t.sleep(2.5)
            check()
            # 再确认一次
            try:
                s2 = dump_ui_text()
            except Exception:
                s2 = ""
            if state_has(s2, "个人中心", "训练", "实战"):
                progress("已进入 App 主界面")
                return "已完成引导页并进入主界面"
            continue

        _t.sleep(1.0)

    return "未检测到完善资料引导页（可能已在主界面或跳转超时）"


def run_email_login(email=None, sid_token=None, timeout=90,
                    progress=None, control=None, run_id="manual", manual_code=None,
                    package=None, password=None):
    """执行完整邮箱注册/登录流程。

    返回 dict: {ok, email, sid_token, code, reason, screenshot, logs}
    """
    logs = []
    if package:
        set_package(package)
    password = password or DEFAULT_PASSWORD

    def log(msg):
        logs.append(msg)
        if progress:
            progress(msg)

    def check():
        if control:
            control.checkpoint()

    def done(ok, reason, code=""):
        shot = take_screenshot(run_id, "email_login_" + run_id)
        return {
            "ok": ok, "email": email, "sid_token": sid_token,
            "code": code, "reason": reason, "screenshot": shot,
            "logs": logs,
        }

    # 1. 准备邮箱
    if sid_token and not email:
        email = mailbox_for_session(sid_token)
        log("使用指定邮箱会话：" + sid_token + " -> " + email)
    elif not email or not sid_token:
        mailbox = create_mailbox()
        email = mailbox["email"]
        sid_token = mailbox["sid_token"]
        log("已创建新临时邮箱：" + email)
    else:
        log("使用指定邮箱：" + email)
    if not email:
        return done(False, "无法确定邮箱地址，请检查邮箱会话")
    check()

    # 2. 回到首页进入登录页（已登录则先自动退出）
    restart_app()
    time.sleep(1.0)
    check()
    ensure_login_page(log)
    check()
    if not wait_text("邮箱登录"):
        return done(False, "未进入登录页（找不到「邮箱登录」）")
    log("已进入登录页")
    check()

    # 3. 确认邮箱登录标签被选中
    tap(*COORD["email_tab"])
    time.sleep(0.4)
    check()

    # 4. 输入邮箱
    tap(*COORD["email_input"])
    time.sleep(0.4)
    clear_input()
    input_text(email)
    time.sleep(0.4)
    check()
    state = dump_ui_text()
    if email not in state:
        return done(False, "邮箱输入失败，页面回显：" + state[:120])
    log("邮箱已输入：" + email)

    # 5. 先勾选隐私协议（部分 App 未勾选时发送验证码不生效）
    tap(*COORD["agree"])
    time.sleep(0.4)
    log("已勾选隐私政策")
    check()

    # 6. 发验证码：App 内硬编码的发码接口在当前后端返回 404，
    #    改为直接调用后端可用接口发码到临时邮箱。
    try:
        old_ids = [m.get("mail_id") for m in get_messages(sid_token)]
    except Exception:
        old_ids = []
    sent_ok, sent_msg = send_login_code(email)
    log(sent_msg)
    if not sent_ok:
        return done(False, sent_msg)
    check()

    # 7. 取验证码：优先用手动填入的，否则等邮箱自动收
    if manual_code:
        code = str(manual_code).strip()
        log("使用手动填入的验证码：" + code)
    else:
        found = wait_for_code(
            sid_token, timeout=timeout, exclude_ids=old_ids,
            progress=log, control=control,
        )
        if not found:
            return done(False, "%d 秒内未收到验证码邮件（可尝试手动填入验证码）" % timeout)
        code = found["code"] or _extract_code(found.get("body", ""))
        if not code:
            return done(False, "邮件已收到但未能提取验证码：" + found.get("subject", ""))
        log("收到验证码：" + code + "（来自 " + found.get("subject", "") + "）")
    check()

    # 7. 填验证码
    tap(*COORD["code_input"])
    time.sleep(0.4)
    clear_input()
    input_text(code)
    time.sleep(0.4)
    check()

    # 8. 提交登录（协议已在发送前勾选）
    tap(*COORD["submit"])
    time.sleep(2.0)
    check()
    state = dump_ui_text()

    # 8a. 新用户注册后 App 会弹出「设置密码」页，自动填入固定密码
    pwd_ok = True
    pwd_note = ""
    handled = False
    if "设置密码" in state or "确认密码" in state:
        handled, pwd_ok, pwd_note = _set_password(log, check, password)
        if handled:
            log(pwd_note if pwd_note else "密码设置完成")
        state = dump_ui_text()

    # 8b. 设置密码/登录后 App 会进入「完善资料」引导页，自动点「完成，开始训练」进主界面
    if pwd_ok:
        try:
            onboard_note = _finish_onboarding(log, check)
            log(onboard_note)
        except Exception as ex:
            log("完善资料引导页处理异常（不影响登录判定）：" + str(ex))
        state = dump_ui_text()

    # 判断是否已离开登录页：只用「发送验证码」「邮箱登录」这类登录页独有特征，
    # 不能用「密码登录」（设置密码页文案「仍可使用密码登录账号」会误命中）。
    on_login_page = any(k in state for k in ("发送验证码", "邮箱登录"))
    # 若经历设置密码页，_set_password 已成功即可判定通过（此时可能仍在跳转）。
    if handled and pwd_ok:
        ok = True
    else:
        ok = (not on_login_page) and pwd_ok
    if ok:
        reason = "邮箱注册/登录成功" + ("，已设置密码" if handled else "，已离开登录页")
    elif not pwd_ok:
        reason = pwd_note
    else:
        reason = "提交后仍停留在登录页：" + state[:150]
    log(reason)
    return done(ok, reason, code)
