# -*- coding: utf-8 -*-
"""个人信息自动化：名字、头像、敏感字测试。使用 Appium Unicode IME 输入中文。"""

import base64
import os
import re
import subprocess
import time
import xml.etree.ElementTree as ET
from pathlib import Path

from controller import PauseSignal
from runner import ART, adb, dump_ui_text, restart_app, take_screenshot, wake_and_unlock

ORIGINAL_IME = "com.baidu.input_oppo/.ImeService"
UNICODE_IME = "io.appium.settings/.UnicodeIME"
AVATAR_DIR = "/sdcard/DCIM/TennixTest"


def _adb_env():
    env = os.environ.copy()
    env["MSYS_NO_PATHCONV"] = "1"
    return env


# 图库按文件修改时间(datetaken/date_modified)倒序排列。新 push 的图片若没有
# EXIF，datetaken 为 NULL、is_pending=1，会排在旧图之后，导致"点第一张"选错图。
# 解决办法：push 后把文件 mtime 设为一个持续递增的未来时间，并用标准
# MediaScanner 广播重新登记，确保目标图排在图库第一张。
_avatar_seq = 0


def prepare_avatar_in_gallery(src):
    """把本地图片 push 到设备并登记到媒体库，使其排在图库第一张。

    src: 本地图片 Path。返回设备上的远程路径。
    """
    global _avatar_seq
    remote = AVATAR_DIR + "/" + src.name
    subprocess.run(["adb", "push", str(src), remote],
                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True,
                   timeout=30, env=_adb_env())

    # 每次递增的未来时间：2035-01-01 起，每张 +1 分钟，保证最新一张排最前
    # touch -d 接受 YYYYMMDDhhmm.ss（12 位日期时间 + .秒）
    _avatar_seq += 1
    total_minutes = _avatar_seq
    hour = 1 + (total_minutes - 1) // 60          # 从 01:00 起
    minute = (total_minutes - 1) % 60
    if hour >= 24:                                 # 超过一天就往后推日期
        day = 1 + hour // 24
        hour = hour % 24
    else:
        day = 1
    stamp = "203501{:02d}{:02d}{:02d}.00".format(day, hour, minute)
    adb("shell", "touch", "-d", stamp, remote)

    # 标准扫描让 MediaStore 用新的 mtime 重新登记（datetaken 缺省时按 date_modified 排）
    adb("shell", "am", "broadcast", "-a",
        "android.intent.action.MEDIA_SCANNER_SCAN_FILE",
        "-d", "file://" + remote)
    time.sleep(1.2)
    return remote


def _run(cmd):
    return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True, encoding="utf-8", errors="replace",
                          timeout=25, env=_adb_env())


def utf7_encode(text):
    """Modified UTF-7 (& ... -)，供 Appium UnicodeIME 解码。"""
    out = []
    run = []

    def flush():
        if run:
            raw = "".join(run).encode("utf-16-be")
            # IMAP Modified UTF-7 的 base64 字母表用 ',' 代替 '/'
            encoded = base64.b64encode(raw).decode().rstrip("=").replace("/", ",")
            out.append("&" + encoded + "-")
            run.clear()

    for ch in text:
        if ord(ch) < 128 and ch.isprintable():
            flush()
            out.append(ch)
        else:
            run.append(ch)
    flush()
    return "".join(out)


def shell_quote(text):
    return "'" + text.replace("'", "'\\''") + "'"


def input_text(text):
    """用 Unicode IME 输入任意文本（含中文/敏感字）。"""
    adb("shell", "ime", "enable", UNICODE_IME)
    adb("shell", "ime", "set", UNICODE_IME)
    time.sleep(0.2)
    encoded = utf7_encode(text)
    # adb shell 会把参数交给远端 sh，必须整体加单引号，尤其 & 是特殊字符
    _run(["adb", "shell", "input", "text", shell_quote(encoded)])


def restore_ime():
    adb("shell", "ime", "set", ORIGINAL_IME)


def current_ime():
    try:
        return adb("shell", "settings", "get", "secure", "default_input_method")
    except Exception:
        return ""


def parse_bounds(node):
    raw = node.attrib.get("bounds", "")
    match = re.match(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", raw)
    if not match:
        return None
    x1, y1, x2, y2 = map(int, match.groups())
    return (x1 + x2) // 2, (y1 + y2) // 2


def find_node(class_name=None, desc=None, desc_contains=None, text=None, retries=3):
    """在当前控件树中查找节点，返回 (中心坐标, 节点)，dump 带重试。"""
    local = ART / "_profile.xml"
    root = None
    last = None
    for attempt in range(retries):
        try:
            try:
                adb("shell", "rm", "-f", "/sdcard/window.xml")
            except Exception:
                pass
            adb("shell", "uiautomator", "dump", "/sdcard/window.xml")
            adb("pull", "/sdcard/window.xml", str(local))
            root = ET.parse(str(local)).getroot()
            break
        except Exception as exc:
            last = exc
            time.sleep(0.5 * (attempt + 1))
    if root is None:
        raise last
    for node in root.iter("node"):
        if class_name and node.attrib.get("class", "").endswith(class_name):
            return parse_bounds(node), node
        if desc is not None and node.attrib.get("content-desc", "") == desc:
            return parse_bounds(node), node
        if desc_contains is not None and desc_contains in node.attrib.get("content-desc", ""):
            return parse_bounds(node), node
        if text is not None and node.attrib.get("text", "") == text:
            return parse_bounds(node), node
    return None, None


def _gallery_image_nodes(retries=3):
    """抓取当前控件树，按界面顺序返回图库里的图片节点（desc 含「照片拍摄于」）。"""
    local = ART / "_profile.xml"
    for attempt in range(retries):
        try:
            try:
                adb("shell", "rm", "-f", "/sdcard/window.xml")
            except Exception:
                pass
            adb("shell", "uiautomator", "dump", "/sdcard/window.xml")
            adb("pull", "/sdcard/window.xml", str(local))
            root = ET.parse(str(local)).getroot()
            nodes = [n for n in root.iter("node")
                     if "照片拍摄于" in n.attrib.get("content-desc", "")]
            return nodes
        except Exception:
            time.sleep(0.5 * (attempt + 1))
    return []


def tap(x, y):
    adb("shell", "input", "tap", x, y)


def back():
    adb("shell", "input", "keyevent", "4")


def clear_input():
    # 一次 adb 调用发送全部删除键，避免 40 次进程启动导致卡顿
    adb("shell", "input", "keyevent", "123")  # MOVE_END
    subprocess.run(
        ["adb", "shell", "input", "keyevent"] + ["67"] * 40,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30, env=_adb_env(),
    )


def foreground_activity():
    """返回当前前台窗口的类名（用 dumpsys，不依赖 uiautomator dump）。"""
    try:
        out = adb("shell", "dumpsys", "window")
        for line in out.splitlines():
            if "mCurrentFocus=" in line or "mFocusedApp=" in line:
                for token in ("photopicker", "PhotoPicker", "com.android.documentsui",
                              "com.android.camera", "Gallery", "gallery"):
                    if token in line:
                        return "SYSTEM_PICKER"
                if "com.tenniix.app.dev" in line:
                    return "APP"
        return ""
    except Exception:
        return ""


def dismiss_overlays(max_back=8):
    """退出可能残留的系统浮层（图库/相机/文档选择器）。

    上次任务若在头像选择步骤被暂停或异常中断，界面会停在系统 Photo Picker。
    注意：图库页控件很多，uiautomator dump 会被系统杀掉（exit 137），
    因此这里只用 dumpsys 判断前台，命中系统选择器就直接按 back，绝不 dump。
    """
    for _ in range(max_back):
        fg = foreground_activity()
        if fg == "SYSTEM_PICKER":
            back()
            time.sleep(0.6)
            continue
        if fg == "APP":
            return
        # 无法判断时按 back 一次再试，避免卡死
        back()
        time.sleep(0.5)


def _ensure_profile_page():
    """若当前已在个人信息页则返回 True，否则返回 False。"""
    try:
        text = dump_ui_text()
    except Exception:
        return False
    return "个人信息" in text and "名字" in text


def _page_kind():
    """判断当前 App 页面：profile（个人信息页）/ center（个人中心）/ home（首页）/ other。"""
    try:
        text = dump_ui_text()
    except Exception:
        return "other", ""
    if "个人信息" in text and "名字" in text:
        return "profile", text
    if "修改密码" in text or "App版本" in text or "用户反馈" in text:
        return "center", text
    if "训练" in text and "实战" in text:
        return "home", text
    return "other", text


def open_profile():
    """从任意页面回到个人信息页（含系统图库残留的自愈）。"""
    wake_and_unlock()
    dismiss_overlays()
    restart_app()
    time.sleep(1.0)
    dismiss_overlays()

    kind, text = _page_kind()
    if kind == "profile":
        return
    if kind == "center":
        # 已在个人中心页，直接点顶部昵称区域进入个人信息
        tap(636, 500)
        time.sleep(1.0)
    elif kind == "home":
        tap(899, 2620)          # 首页底部 -> 个人中心
        time.sleep(1.0)
        k2, _ = _page_kind()
        if k2 == "center":
            tap(636, 500)
            time.sleep(1.0)
    else:
        # 未知页：兜底依次尝试
        tap(899, 2620)
        time.sleep(0.9)
        k2, _ = _page_kind()
        if k2 == "center":
            tap(636, 500)
            time.sleep(1.0)

    kind, text = _page_kind()
    if kind != "profile":
        raise RuntimeError("未能进入个人信息页: " + text[:200])


def set_name(name, verify=True):
    """修改名字，返回 (是否成功, 详情)。"""
    open_profile()
    tap(636, 755)           # 名字行
    time.sleep(0.6)

    center, node = find_node(class_name="EditText")
    if not center:
        raise RuntimeError("未找到名字输入框")
    tap(*center)
    clear_input()
    input_text(name)
    time.sleep(0.3)

    if verify:
        _, check = find_node(class_name="EditText")
        actual = check.attrib.get("text", "") if check is not None else ""
        if actual != name:
            return False, "输入不符: {} != {}".format(actual, name)

    center, node = find_node(desc="确认")
    if not center:
        raise RuntimeError("未找到确认按钮")
    tap(*center)
    time.sleep(0.8)

    restore_ime()
    text = dump_ui_text()
    ok = ("名字\n" + name) in text
    return ok, text if not ok else "名字已更新为: " + name


def get_current_name():
    open_profile()
    text = dump_ui_text()
    m = re.search(r"名字\n([^\n]+)", text)
    return m.group(1) if m else None


def push_avatars(local_dir):
    """把本地图片推送到设备并触发媒体扫描。"""
    src = Path(local_dir)
    if not src.exists():
        raise RuntimeError("头像目录不存在: " + str(src))
    files = [p for p in src.iterdir() if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")]
    if not files:
        raise RuntimeError("目录中没有图片: " + str(src))

    adb("shell", "mkdir", "-p", AVATAR_DIR)
    pushed = []
    for path in files:
        pushed.append(prepare_avatar_in_gallery(path))
    return pushed


def open_avatar_picker():
    open_profile()
    tap(1120, 519)          # 头像行右侧箭头
    time.sleep(1.2)
    return dump_ui_text()


def change_avatar(image_path, run_id="manual"):
    """推送图片并在系统图库中选择，完成头像更新。"""
    src = Path(image_path)
    if not src.exists():
        raise RuntimeError("头像文件不存在: " + str(src))
    prepare_avatar_in_gallery(src)

    open_profile()
    tap(1120, 519)          # 头像行右侧箭头
    time.sleep(1.2)
    tap(552, 225)           # 照片标签
    time.sleep(0.6)

    nodes = _gallery_image_nodes()
    if not nodes:
        raise RuntimeError("图库中未找到可选择的图片")
    target_desc = nodes[0].attrib.get("content-desc", "")
    if "2035" not in target_desc:
        raise RuntimeError("目标图片未排到图库首位（当前首张: " + target_desc + "）")
    tap(*parse_bounds(nodes[0]))   # 选择刚推送的最新图片
    time.sleep(0.6)

    center, node = find_node(text="确定")
    if not center:
        raise RuntimeError("未找到图片预览的确定按钮")
    tap(*center)
    time.sleep(1.0)

    shot = take_screenshot(run_id, "avatar_" + src.stem)
    text = dump_ui_text()
    ok = "个人信息" in text and "头像" in text
    return ok, shot, ("头像已更新为「" + src.name + "」" if ok
                      else "未回到个人信息页: " + text[:120])


def set_name_fast(name, verify=True, control=None):
    """不重启 App：假设当前已在个人信息页，直接改名字并停留在本页。

    control 不为空时，在操作的多个原子步骤之间检查暂停；一旦收到暂停
    信号会立刻关闭可能残留的「编辑名字」弹窗，避免手机界面卡在弹窗上。
    """
    def check(dialog_open=False):
        if control:
            try:
                control.checkpoint()
            except PauseSignal:
                if dialog_open:
                    back()
                    time.sleep(0.2)
                raise

    state = dump_ui_text()
    if "编辑名字" in state:      # 清理上次可能残留的弹窗
        back()
        time.sleep(0.3)
    if "个人信息" not in state:  # 异常时兜底回个人信息页
        open_profile()
    check()

    # 必须先切输入法再点输入框，否则 UnicodeIME 不生效
    adb("shell", "ime", "enable", UNICODE_IME)
    adb("shell", "ime", "set", UNICODE_IME)
    time.sleep(0.4)
    check()

    tap(636, 755)           # 名字行
    time.sleep(0.6)
    check(dialog_open=True)  # 此刻编辑弹窗已打开

    center, node = find_node(class_name="EditText")
    if not center:
        back()
        raise RuntimeError("未找到名字输入框")
    tap(*center)
    clear_input()
    input_text(name)
    time.sleep(0.3)
    check(dialog_open=True)

    if verify:
        _, check_node = find_node(class_name="EditText")
        actual = check_node.attrib.get("text", "") if check_node is not None else ""
        if actual != name:
            back()          # 输入不符也要关弹窗，不能留到下一次
            return False, "输入不符: {} != {}".format(actual, name)

    center, node = find_node(desc="确认")
    if not center:
        back()
        raise RuntimeError("未找到确认按钮")
    check(dialog_open=True)  # 点确认前最后一个暂停点
    tap(*center)
    time.sleep(0.8)
    restore_ime()

    text = dump_ui_text()
    ok = ("名字\n" + name) in text
    return ok, ("名字已更新为: " + name) if ok else ("未更新: " + text[:120])


def change_avatar_fast(image_path, run_id="manual", control=None):
    """不重启 App：假设当前已在个人信息页，直接换头像并停留在本页。

    control 不为空时在关键步骤检查暂停；暂停会关闭可能残留的系统图库/
    预览浮层，保证下次继续时能从干净的个人信息页开始。
    """
    def check():
        if control:
            try:
                control.checkpoint()
            except PauseSignal:
                dismiss_overlays()
                raise

    src = Path(image_path)
    if not src.exists():
        raise RuntimeError("头像文件不存在: " + str(src))

    # push + 设未来时间 + 标准媒体扫描，确保目标图排在图库第一张
    prepare_avatar_in_gallery(src)
    check()

    tap(1120, 519)          # 头像行右侧箭头
    time.sleep(1.0)
    check()
    tap(552, 225)           # 照片标签
    time.sleep(0.6)
    check()

    # 找第一个图片节点（目标图已被顶到最前）；校验描述含未来年份 2035，
    # 若第一张不是目标图则等待重试，避免误选旧图。
    center, node = None, None
    target_desc = ""
    for attempt in range(4):
        nodes = _gallery_image_nodes()
        if nodes:
            target_desc = nodes[0].attrib.get("content-desc", "")
            center = parse_bounds(nodes[0])
            if "2035" in target_desc:
                break
        time.sleep(0.6)
    if not center:
        dismiss_overlays()
        raise RuntimeError("图库中未找到可选择的图片")
    if "2035" not in target_desc:
        # 第一张仍不是目标图，宁可失败也不要悄悄换成旧图
        dismiss_overlays()
        raise RuntimeError("目标图片未排到图库首位（当前首张: " + target_desc + "）")
    tap(*center)
    time.sleep(0.5)
    check()

    center, node = find_node(text="确定")
    if not center:
        dismiss_overlays()
        raise RuntimeError("未找到图片预览的确定按钮")
    check()
    tap(*center)
    time.sleep(0.8)

    shot = take_screenshot(run_id, "quick_avatar_" + src.stem)
    text = dump_ui_text()
    ok = "个人信息" in text and "头像" in text
    return ok, shot, ("头像已更新为「" + src.name + "」（已确认选中目标图）" if ok
                      else "未回到个人信息页: " + text[:120])


def test_sensitive_word(word, original_name, run_id="manual"):
    """测试敏感字是否被 App 拦截。返回 (状态, 证据截图, 详情)。"""
    ok, detail = set_name(word)
    shot = take_screenshot(run_id, "sensitive_" + str(abs(hash(word)) % 100000))
    if ok:
        status = "ACCEPTED"     # App 未拦截，名字被改成敏感词
        set_name(original_name)  # 立即恢复
        detail = "敏感字被接受，名字已改回原值"
    else:
        status = "BLOCKED"      # App 拦截或输入被拒
        back()                  # 关闭可能残留的编辑弹窗
        time.sleep(0.3)
        restore_ime()
    return status, shot, detail


def test_sensitive_word_fast(word, original_name, run_id="manual", control=None):
    """不重启 App 测试敏感字；假设当前已在个人信息页，全程停留本页。"""
    ok, detail = set_name_fast(word, control=control)
    shot = take_screenshot(run_id, "sensitive_" + str(abs(hash(word)) % 100000))
    if ok:
        status = "ACCEPTED"              # App 未拦截，名字被改成敏感词
        try:
            set_name_fast(original_name, control=control)  # 立即恢复，仍不重启
        except PauseSignal:
            raise                        # 暂停信号必须上抛，不能吞掉
        except Exception:
            pass
    else:
        status = "BLOCKED"               # App 拦截或输入被拒
        if "编辑名字" in dump_ui_text():
            back()
            time.sleep(0.3)
        restore_ime()
    return status, shot, detail
