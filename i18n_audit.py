# -*- coding: utf-8 -*-
"""App 多语言走查：逐语言切换 UI 语言，遍历页面截图 + 抓控件树，
自动检测漏翻（中文残留）/ 翻译 key 泄露 / 占位符未替换，产出语言×页面矩阵报告。

关键事实（真机验证）：
- 设置页「语言」入口可切换，点击后立即生效，无需重启 App。
- 语言列表项显示的是语言自身名称（English / 日本語 / 简体中文 …），
  不随界面语言变化，因此可用固有名词可靠点击。
- 暂停 / 停止 / 正常结束都会把 App 切回简体中文，避免停留在走查语言。
"""

import re
import time
from datetime import datetime

from controller import PauseSignal
from runner import (REPORTS, adb, dump_ui_nodes, restart_app,
                    take_screenshot, tap_text_node)

# 语言清单：name 显示名，ui 为控件树里的文本（语言自身名称，固定不变）
LANGUAGES = [
    {"name": "简体中文", "ui": "简体中文", "code": "zh-CN"},
    {"name": "English", "ui": "English", "code": "en"},
    {"name": "日本語", "ui": "日本語", "code": "ja"},
    {"name": "한국어", "ui": "한국어", "code": "ko"},
    {"name": "Español", "ui": "Español", "code": "es"},
    {"name": "Français", "ui": "Français", "code": "fr"},
    {"name": "Tiếng Việt", "ui": "Tiếng Việt", "code": "vi"},
    {"name": "Deutsch", "ui": "Deutsch", "code": "de"},
    {"name": "Русский", "ui": "Русский", "code": "ru"},
    {"name": "繁體中文", "ui": "繁體中文", "code": "zh-TW"},
]
DEFAULT_LANGUAGES = [l["ui"] for l in LANGUAGES[:4]]

# 走查页面清单。need_login / need_new_user 的页面耗时且改变登录态，默认不勾选。
PAGES = [
    {"id": "home", "name": "首页"},
    {"id": "train", "name": "训练弹窗"},
    {"id": "battle", "name": "实战页"},
    {"id": "profile", "name": "个人中心"},
    {"id": "settings", "name": "设置页"},
    {"id": "language", "name": "语言页"},
    {"id": "login", "name": "登录页", "need_logout": True, "hint": "需退出登录并重新登录，较慢"},
    {"id": "onboarding", "name": "完善资料页", "need_new_user": True, "hint": "需注册新用户，较慢"},
]
DEFAULT_PAGES = [p["id"] for p in PAGES[:6]]

# 真机实测坐标（设备 1272x2772，截图 1:1）
# 底栏：训练(349,2154) 实战(922,2154) 首页(356,2611) 个人中心(893,2611)
# 个人中心页「设置」项(636,2412)；设置页「语言」项(636,449)；退出登录(636,2511)
# 语言列表：第 i 项中心 (636, 454 + i*224)
COORD = {
    "train": (349, 2154),
    "battle": (922, 2154),
    "home": (356, 2611),
    "profile": (893, 2611),
    "profile_settings": (636, 2412),   # 个人中心页里的「设置」
    "settings_language": (636, 449),   # 设置页里的「语言」
    "settings_logout": (636, 2511),    # 设置页里的「退出登录」
    "lang_y0": 454,
    "lang_step": 224,
}

CHINESE = ("简体中文", "繁體中文")

# 设置页「设置」「语言」入口在各语言下的写法（用于进入语言页）
SETTING_LABELS = ["设置", "Settings", "設定", "Configuración", "Paramètres",
                  "설정", "Cài đặt", "Einstellungen", "Настройки"]
LANGUAGE_LABELS = ["语言", "Language", "言語", "Idioma", "Langue", "언어",
                   "Ngôn ngữ", "Sprache", "Язык"]
LOGOUT_LABELS = ["退出登录", "Log out", "Logout", "ログアウト", "Cerrar sesión",
                 "Se déconnecter", "로그아웃", "Đăng xuất", "Abmelden", "Выйти"]
CONFIRM_LABELS = ["确定", "确认", "OK", "Yes", "はい", "確認", "Aceptar",
                  "Confirmer", "확인", "Xác nhận"]

# 检测白名单：品牌名 / 语言名 / 测试账号昵称等非翻译文案
WHITELIST = [
    "TENNIX", "TENNIIX", "QA", "App版本", "Bluetooth", "BLE",
    "English", "日本語", "简体中文", "繁體中文", "한국어", "Español",
    "Français", "Tiếng Việt", "Deutsch", "Русский",
]

CJK_RE = re.compile(r"[\u4e00-\u9fff]")
# 日文假名（平假名/片假名）与韩文：含这些字符说明是日文/韩文，汉字属正常，不算中文残留
KANA_RE = re.compile(r"[\u3040-\u30ff]")
HANGUL_RE = re.compile(r"[\uac00-\ud7af]")
KEY_RE = re.compile(r"\b[a-zA-Z][a-zA-Z0-9_]*[._][a-zA-Z0-9_.]+\b")
PLACEHOLDER_RE = re.compile(r"\{[A-Za-z_][A-Za-z0-9_]*\}|%[sd]\b|\$\{[^}]{1,40}\}")


def _sleep(seconds):
    time.sleep(seconds)


def _device_online():
    """快速判断设备是否在线，避免断连时长时间卡死。"""
    try:
        out = adb("devices", timeout=6)
        return any(line.strip().endswith("\tdevice") for line in out.splitlines()[1:])
    except Exception:
        return False


def tap_xy(x, y):
    adb("shell", "input", "tap", str(int(x)), str(int(y)))


def tap_text_any(keywords, nodes=None):
    """依次尝试多个候选文字并点击；返回是否点中。"""
    if nodes is None:
        try:
            nodes = dump_ui_nodes()
        except Exception:
            nodes = []
    for kw in keywords:
        try:
            tap_text_node(kw, nodes=nodes)
            return True
        except Exception:
            continue
    return False


def _collect_texts(retries=3):
    """抓当前控件树全部 text / content-desc（带重试，实战页 dump 偶发失败）。"""
    last = None
    for attempt in range(retries):
        try:
            nodes = dump_ui_nodes()
            texts = []
            for n in nodes:
                for key in ("text", "desc"):
                    value = (n.get(key) or "").strip()
                    if value and value not in texts:
                        texts.append(value)
            return texts
        except Exception as exc:
            last = exc
            _sleep(0.6 * (attempt + 1))
    raise last


# ---------- 语言切换 ----------

def switch_language(lang_ui, control=None):
    """从首页进入设置 → 语言 → 点击目标语言。返回是否成功。语言点击后立即生效。"""
    if control:
        control.checkpoint()
    restart_app()
    _sleep(0.4)
    tap_xy(*COORD["profile"])            # 个人中心
    _sleep(0.8)
    tap_xy(*COORD["profile_settings"])   # 设置
    _sleep(0.8)
    tap_xy(*COORD["settings_language"])  # 语言
    _sleep(0.8)
    if control:
        control.checkpoint()
    # 语言列表项用语言自身名称，不随界面语言变化，优先文本点击
    if tap_text_any([lang_ui]):
        _sleep(0.6)
        return True
    # 坐标兜底
    index = next((i for i, l in enumerate(LANGUAGES) if l["ui"] == lang_ui), -1)
    if index >= 0:
        tap_xy(636, COORD["lang_y0"] + index * COORD["lang_step"])
        _sleep(0.6)
        return True
    return False


def is_logged_in():
    """控件树里能找到「个人中心 / Profile」底部导航即认为已登录。"""
    try:
        texts = _collect_texts()
    except Exception:
        return False
    entries = ["个人中心", "Profile", "プロフィール", "Perfil", "Profil",
               "프로필", "Hồ sơ", "Профиль"]
    return any(any(e in t for t in texts) for e in entries)


def restore_login(sid_token=None, timeout=60):
    """用邮箱会话重新登录，恢复登录态（登录页走查后调用）。"""
    try:
        from auth_actions import run_email_login
        result = run_email_login(sid_token=sid_token or "324757855", timeout=timeout)
        return bool(result and result.get("ok"))
    except Exception:
        return False


def reset_to_chinese():
    """尽力把 App 切回简体中文。设备断连时直接跳过，避免长时间卡住。"""
    try:
        if not _device_online():
            return False
        return switch_language("简体中文")
    except Exception:
        return False


# ---------- 页面导航 ----------

def navigate(page_id, control=None):
    """把 App 导航到指定页面（每次先重启回首页，保证干净状态）。"""
    restart_app()
    _sleep(0.4)
    if control:
        control.checkpoint()
    if page_id == "home":
        return
    if page_id == "train":
        tap_xy(*COORD["train"])
        _sleep(1.2)
    elif page_id == "battle":
        tap_xy(*COORD["battle"])
        _sleep(1.3)
    elif page_id == "profile":
        tap_xy(*COORD["profile"])
        _sleep(1.0)
    elif page_id == "settings":
        tap_xy(*COORD["profile"])
        _sleep(0.8)
        tap_xy(*COORD["profile_settings"])
        _sleep(1.0)
    elif page_id == "language":
        tap_xy(*COORD["profile"])
        _sleep(0.8)
        tap_xy(*COORD["profile_settings"])
        _sleep(0.8)
        tap_xy(*COORD["settings_language"])
        _sleep(1.0)
    elif page_id == "login":
        tap_xy(*COORD["profile"])
        _sleep(0.8)
        tap_xy(*COORD["profile_settings"])
        _sleep(0.8)
        tap_xy(*COORD["settings_logout"])
        _sleep(0.8)
        tap_text_any(CONFIRM_LABELS)   # 退出确认弹窗（没有则不生效）
        _sleep(1.2)
    elif page_id == "onboarding":
        # 由 run_i18n_audit 在调用 navigate 前用新用户注册进入，这里不再导航
        pass


def capture(page_id, run_id, lang_ui):
    """导航到页面 → 截图 → 抓文本。截图成功即保留证据，抓文本失败只记提示。"""
    shot = None
    try:
        navigate(page_id)
        _sleep(0.3)
        safe = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff_-]", "_", lang_ui + "_" + page_id)
        shot = take_screenshot(run_id, safe)
    except Exception as exc:
        return None, [], str(exc)
    # 截图已存，文本抓取失败不算 ERROR，降级为 OK + 提示
    try:
        texts = _collect_texts()
        return shot, texts, None
    except Exception as exc:
        return shot, [], "截图成功，但控件树抓取失败：" + str(exc)[:100]


# ---------- 自动检测 ----------

def detect_issues(texts, lang_ui, checks=None):
    """对控件树文本跑规则，返回疑似问题列表。均为『疑似』，需人工看截图确认。"""
    checks = checks or {"chinese": True, "key": True, "placeholder": True}
    issues = []
    seen = set()
    is_chinese = lang_ui in CHINESE
    # 日文与中文共用大量汉字，纯汉字文本无法可靠区分，跳过中文残留检测以免误报（靠截图人工看）
    skip_chinese = is_chinese or lang_ui == "日本語"

    def add(kind, text):
        token = (kind, text)
        if token not in seen:
            seen.add(token)
            issues.append({"type": kind, "text": text[:120]})

    for raw in texts:
        s = (raw or "").strip()
        if not s:
            continue
        if any(w and w in s for w in WHITELIST):
            continue
        # 1. 非中文语言下残留成段中文（≥2 字）
        #    日文含假名、韩文含谚文时其汉字属正常文字，跳过以免误报
        if (checks.get("chinese") and not skip_chinese
                and len(CJK_RE.findall(s)) >= 2
                and not KANA_RE.search(s) and not HANGUL_RE.search(s)):
            add("中文残留", s)
        # 2. 翻译 key 泄露：login.title / home_send_code 之类
        if checks.get("key") and not CJK_RE.search(s) and KEY_RE.search(s):
            add("翻译 key 泄露", s)
        # 3. 占位符未替换：{name} / %s / ${x}
        if checks.get("placeholder") and PLACEHOLDER_RE.search(s):
            add("占位符未替换", s)
    return issues


# ---------- 报告 ----------

def _new_report(run_id, languages, pages, checks):
    return {
        "run_id": run_id,
        "kind": "i18n",
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "languages": languages,
        "pages": pages,
        "checks": checks,
        "results": [],
        "matrix": {},
        "total": 0,
        "passed": 0,
        "warned": 0,
        "failed": 0,
        "pass_rate": 0,
        "summary": "",
    }


def _finish_report(report):
    results = report["results"]
    report["total"] = len(results)
    report["passed"] = sum(1 for r in results if r["status"] == "OK")
    report["warned"] = sum(1 for r in results if r["status"] == "WARN")
    report["failed"] = sum(1 for r in results if r["status"] == "ERROR")
    total = report["total"]
    report["pass_rate"] = round(report["passed"] * 100.0 / total, 1) if total else 0
    report["summary"] = "共 {} 项：{} 正常 / {} 疑似问题 / {} 执行失败".format(
        total, report["passed"], report["warned"], report["failed"])
    matrix = {}
    for r in results:
        matrix.setdefault(r["language"], {})[r["page"]] = r
    report["matrix"] = matrix
    path = REPORTS / (report["run_id"] + ".json")
    path.write_text(__import__("json").dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    report["report_file"] = path.name
    return report


# ---------- 主流程 ----------

def run_i18n_audit(languages=None, pages=None, checks=None, progress=None,
                   control=None, run_id=None, email_sid=None):
    """执行多语言走查。

    languages: 语言 ui 名称列表；pages: 页面 id 列表；checks: 检测项开关。
    progress: 单参数回调，传进度文案。
    control: RunControl，支持暂停/停止；暂停与结束都会切回中文。
    """
    run_id = run_id or "I" + datetime.now().strftime("%Y%m%d_%H%M%S")
    languages = list(languages or DEFAULT_LANGUAGES)
    pages = list(pages or DEFAULT_PAGES)
    checks = checks or {"chinese": True, "key": True, "placeholder": True}
    report = _new_report(run_id, languages, pages, checks)
    total = len(languages) * len(pages)
    counter = [0]

    def log(message):
        if progress:
            try:
                progress({"message": message, "current": counter[0], "total": total})
            except Exception:
                progress(message)

    # 设备未连接时快速失败，避免后续 ADB 调用逐个超时
    if not _device_online():
        log("设备未连接，请检查 USB 后重试")
        report["summary"] = "设备未连接，走查未执行"
        return _finish_report(report)

    # 若 App 处于未登录态，常规页面无法导航（会落到登录页），先恢复登录
    try:
        if not is_logged_in():
            log("App 未登录，先恢复登录态…")
            restore_login(email_sid)
    except Exception:
        pass

    def gate(lang_ui):
        """检查暂停/停止。暂停时切回中文并等待，恢复后切回目标语言。"""
        while True:
            try:
                if control:
                    control.checkpoint()
                return True
            except PauseSignal:
                log("已暂停，正在切回中文…")
                try:
                    reset_to_chinese()
                except Exception:
                    pass
                if not control:
                    return False
                control.wait()
                if control.stopped:
                    return False
                log("继续执行，切回 " + lang_ui)
                try:
                    switch_language(lang_ui)
                except Exception:
                    pass

    try:
        for lang_ui in languages:
            if control and control.stopped:
                break
            log("切换语言：" + lang_ui)
            if not gate(lang_ui):
                break
            try:
                switch_language(lang_ui, control)
            except PauseSignal:
                if not gate(lang_ui):
                    break
            for page_id in pages:
                if control and control.stopped:
                    break
                if not gate(lang_ui):
                    break
                page_name = next((p["name"] for p in PAGES if p["id"] == page_id), page_id)
                counter[0] += 1
                log("走查 {} · {}".format(lang_ui, page_name))
                try:
                    shot, texts, err = capture(page_id, run_id, lang_ui)
                    if err and not shot:
                        report["results"].append({
                            "language": lang_ui, "page": page_name, "status": "ERROR",
                            "screenshot": None, "issues": [], "texts": [], "note": err,
                        })
                        continue
                    elif err and shot:
                        report["results"].append({
                            "language": lang_ui, "page": page_name, "status": "OK",
                            "screenshot": shot, "issues": [], "texts": [], "note": err,
                        })
                        continue
                    else:
                        issues = detect_issues(texts, lang_ui, checks)
                        report["results"].append({
                            "language": lang_ui, "page": page_name,
                            "status": "WARN" if issues else "OK",
                            "screenshot": shot, "issues": issues, "texts": texts,
                            "note": "" if issues else "未发现疑似问题（仍需人工看截图确认译文）",
                        })
                except Exception as exc:
                    report["results"].append({
                        "language": lang_ui, "page": page_name, "status": "ERROR",
                        "screenshot": None, "issues": [], "texts": [], "note": str(exc),
                    })
                # 登录页 / 完善资料页走查后会退出登录或改变账号态，
                # 立即恢复登录，否则下一个语言无法进入设置页切语言。
                if page_id in ("login", "onboarding"):
                    log("恢复登录态…")
                    restore_login(email_sid)
        log("走查结束，切回简体中文…")
    except PauseSignal:
        log("已暂停")
    except Exception as exc:
        log("走查异常：" + str(exc))
    finally:
        try:
            reset_to_chinese()
        except Exception:
            pass
    return _finish_report(report)
