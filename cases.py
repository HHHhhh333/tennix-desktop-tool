# -*- coding: utf-8 -*-
"""TENNIX App 冒烟/回归测试用例（内置 + 真机录制的自定义用例）。"""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CUSTOM_FILE = ROOT / "data" / "custom_cases.json"

# 内置用例（只读，不可删除）
CASES = [
    {
        "id": "TC001",
        "name": "冷启动首页关键元素",
        "priority": "P0",
        "desc": "启动 App 后首页应展示训练、实战、个人中心及设备卡片。",
        "steps": [
            {"action": "restart_app"},
            {"action": "sleep", "seconds": 1.5},
            {"action": "dump", "assert_contains": ["训练", "实战", "个人中心", "校准"]},
            {"action": "screenshot", "name": "TC001_home"},
            {"action": "app_alive"},
        ],
    },
    {
        "id": "TC002",
        "name": "训练入口可打开并返回",
        "priority": "P0",
        "desc": "点击训练卡片应弹出训练模式选择，返回后回到首页。",
        "steps": [
            {"action": "restart_app"},
            {"action": "sleep", "seconds": 1.2},
            {"action": "tap", "x": 350, "y": 2155},
            {"action": "sleep", "seconds": 1.2},
            {"action": "screenshot", "name": "TC002_train_modal"},
            {"action": "back"},
            {"action": "sleep", "seconds": 0.8},
            {"action": "dump", "assert_contains": ["训练", "实战"]},
            {"action": "screenshot", "name": "TC002_back_home"},
        ],
    },
    {
        "id": "TC003",
        "name": "实战入口页元素",
        "priority": "P0",
        "desc": "点击实战应进入对手选择页，展示进攻型、难度与开始对战。",
        "steps": [
            {"action": "restart_app"},
            {"action": "sleep", "seconds": 1.2},
            {"action": "tap", "x": 939, "y": 2151},
            {"action": "sleep", "seconds": 1.3},
            {"action": "dump", "assert_contains": ["进攻型", "布雷兹", "难度", "开始对战"]},
            {"action": "screenshot", "name": "TC003_battle"},
            {"action": "back"},
        ],
    },
    {
        "id": "TC004",
        "name": "实战难度切换 LV.2",
        "priority": "P1",
        "desc": "在实战页点击 LV.2，页面不崩溃且仍可继续操作。",
        "steps": [
            {"action": "restart_app"},
            {"action": "sleep", "seconds": 1.2},
            {"action": "tap", "x": 939, "y": 2151},
            {"action": "sleep", "seconds": 1.0},
            {"action": "tap", "x": 636, "y": 2000},
            {"action": "sleep", "seconds": 0.7},
            {"action": "dump", "assert_contains": ["LV.2", "开始对战"]},
            {"action": "screenshot", "name": "TC004_lv2"},
            {"action": "back"},
        ],
    },
    {
        "id": "TC005",
        "name": "个人中心入口元素",
        "priority": "P0",
        "desc": "点击个人中心应展示客服、设置、用户反馈和版本号。",
        "steps": [
            {"action": "restart_app"},
            {"action": "sleep", "seconds": 1.2},
            {"action": "tap", "x": 899, "y": 2620},
            {"action": "sleep", "seconds": 1.0},
            {"action": "dump", "assert_contains": ["tenniix的客服", "设置", "用户反馈", "App版本"]},
            {"action": "screenshot", "name": "TC005_profile"},
            {"action": "back"},
        ],
    },
    {
        "id": "TC006",
        "name": "设置页打开与返回",
        "priority": "P1",
        "desc": "个人中心进入设置页，可见语言/账号安全/退出登录，返回后回到首页。",
        "steps": [
            {"action": "restart_app"},
            {"action": "sleep", "seconds": 1.2},
            {"action": "tap", "x": 899, "y": 2620},
            {"action": "sleep", "seconds": 0.8},
            {"action": "tap", "x": 636, "y": 1699},
            {"action": "sleep", "seconds": 0.9},
            {"action": "dump", "assert_contains": ["语言", "账号安全", "退出登录"]},
            {"action": "screenshot", "name": "TC006_settings"},
            {"action": "back"},
            {"action": "sleep", "seconds": 0.6},
            {"action": "tap", "x": 356, "y": 2620},
            {"action": "sleep", "seconds": 0.6},
            {"action": "dump", "assert_contains": ["训练", "实战"]},
        ],
    },
]


# ---------- 自定义用例（真机录制）持久化 ----------

ALLOWED_ACTIONS = {
    "restart_app", "sleep", "tap", "back", "dump", "screenshot", "app_alive",
    "tap_text", "tap_if_text", "assert_text", "tap_any",
}


def _read_custom():
    if not CUSTOM_FILE.exists():
        return []
    try:
        data = json.loads(CUSTOM_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _write_custom(items):
    CUSTOM_FILE.parent.mkdir(exist_ok=True)
    CUSTOM_FILE.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")


def all_cases():
    """内置用例 + 自定义用例；custom_cases.json 中同 ID 的条目会覆盖内置用例（用于编辑）。"""
    custom = _read_custom()
    by_id = {c.get("id"): c for c in custom}
    builtin_ids = {c["id"] for c in CASES}
    result = [by_id.get(c["id"], c) for c in CASES]
    result.extend(c for c in custom if c.get("id") not in builtin_ids)
    return result


def validate_case(case):
    """校验用例结构，返回规范化后的用例，失败抛 ValueError。"""
    if not isinstance(case, dict):
        raise ValueError("用例格式错误")
    name = str(case.get("name", "")).strip()
    steps = case.get("steps")
    if not name:
        raise ValueError("用例名称不能为空")
    if not isinstance(steps, list) or not steps:
        raise ValueError("用例至少需要一个步骤")
    clean = []
    for step in steps:
        if not isinstance(step, dict) or step.get("action") not in ALLOWED_ACTIONS:
            raise ValueError("存在不支持的步骤动作")
        item = {"action": step["action"]}
        act = item["action"]
        if act == "sleep":
            item["seconds"] = float(step.get("seconds", 1))
        elif act == "tap":
            item["x"] = int(step["x"])
            item["y"] = int(step["y"])
        elif act == "tap_text":
            kw = str(step.get("text", "")).strip()
            if not kw:
                raise ValueError("按文字点击步骤需要填写文字")
            item["text"] = kw
            item["exact"] = bool(step.get("exact", False))
        elif act == "tap_if_text":
            when = str(step.get("when", "")).strip()
            if not when:
                raise ValueError("条件点击步骤需要填写判断文字")
            item["when"] = when
            item["text"] = str(step.get("text", "")).strip()
            item["else_text"] = str(step.get("else_text", "")).strip()
        elif act == "assert_text":
            kw = str(step.get("text", "")).strip()
            if not kw:
                raise ValueError("文字断言步骤需要填写文字")
            item["text"] = kw
            item["exists"] = bool(step.get("exists", True))
        elif act == "tap_any":
            kws = [str(k).strip() for k in step.get("texts", []) if str(k).strip()]
            if not kws:
                raise ValueError("弹窗候选点击步骤至少需要一个候选文字")
            item["texts"] = kws
        elif act == "dump":
            kws = [str(k).strip() for k in step.get("assert_contains", []) if str(k).strip()]
            if not kws:
                raise ValueError("UI 断言步骤至少需要一个关键词")
            item["assert_contains"] = kws
        elif act == "screenshot":
            item["name"] = str(step.get("name", "shot")).strip() or "shot"
        clean.append(item)
    return {
        "id": str(case.get("id", "")).strip(),
        "name": name,
        "priority": str(case.get("priority", "P1")).strip() or "P1",
        "desc": str(case.get("desc", "")).strip(),
        "steps": clean,
        "custom": bool(case.get("custom", True)),
    }


def add_case(case):
    """新增自定义用例，自动分配 ID，返回用例。"""
    item = validate_case(case)
    items = _read_custom()
    used = {c["id"] for c in all_cases()}
    if not item["id"]:
        n = 1
        while "TC{:03d}".format(n) in used:
            n += 1
        item["id"] = "TC{:03d}".format(n)
    elif item["id"] in used:
        raise ValueError("用例 ID 已存在: " + item["id"])
    items.append(item)
    _write_custom(items)
    return item


def update_case(case_id, case):
    """更新用例（内置或自定义）：写入 custom_cases.json，同 ID 覆盖内置用例。"""
    if not case_id:
        raise ValueError("缺少用例 ID")
    exists = any(c["id"] == case_id for c in all_cases())
    if not exists:
        raise ValueError("用例不存在: " + case_id)
    item = validate_case(case)
    item["id"] = case_id
    items = [c for c in _read_custom() if c.get("id") != case_id]
    items.append(item)
    _write_custom(items)
    return item


def delete_case(case_id):
    """删除自定义用例 / 恢复被编辑覆盖的内置用例。返回是否删除成功。"""
    items = _read_custom()
    remain = [c for c in items if c.get("id") != case_id]
    if len(remain) == len(items):
        return False
    _write_custom(remain)
    return True


def reset_builtin(case_id):
    """把被编辑覆盖的内置用例恢复为出厂默认。"""
    if not any(c["id"] == case_id for c in CASES):
        return False
    items = [c for c in _read_custom() if c.get("id") != case_id]
    _write_custom(items)
    return True
