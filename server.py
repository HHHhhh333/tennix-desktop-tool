# -*- coding: utf-8 -*-
"""本地 Web 测试平台：设备状态、用例管理、一键执行、实时日志与报告。"""

import json
import mimetypes
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from cases import CASES, add_case, all_cases, delete_case, reset_builtin, update_case
from runner import (ART, REPORTS, ROOT, device_action, device_info,
                    dump_ui_nodes, run_suite, take_screenshot,
                    list_installed_apps, set_package)
from batch_runner import (avatar_files, delete_avatar_image, read_list, run_batch,
                          run_quick_batch, save_avatar_images, write_list)
from importer import import_file, template_csv
from controller import RunControl
from email_service import create_mailbox, get_messages, DOMAINS, random_prefix
from i18n_audit import LANGUAGES, PAGES, run_i18n_audit, switch_language

RUNS = {}
CONTROLS = {}
LOCK = threading.Lock()
PORT = 8768


def report_summaries():
    items = []
    for path in REPORTS.glob("*.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            total = data.get("total", 0)
            passed = data.get("passed", 0)
            rate = data.get("pass_rate")
            if rate is None and total:
                rate = round(passed * 100.0 / total, 1)
            items.append({
                "run_id": data.get("run_id"),
                "created_at": data.get("created_at"),
                "total": total,
                "passed": passed,
                "failed": data.get("failed", 0),
                "pass_rate": rate,
                "kind": data.get("kind", "smoke"),
                "summary": data.get("summary", ""),
                "report_file": path.name,
                "sort_key": str(data.get("created_at") or path.stem),
                "mtime": path.stat().st_mtime,
            })
        except Exception:
            continue
    # 按创建时间倒序（最新在前）；created_at 缺失时回退到文件修改时间
    def sort_key(item):
        return (item["sort_key"], item["mtime"])
    items.sort(key=sort_key, reverse=True)
    for item in items:
        item.pop("sort_key", None)
        item.pop("mtime", None)
    return items


class Handler(BaseHTTPRequestHandler):
    server_version = "TennixTestPlatform/1.0"

    def log_message(self, fmt, *args):
        pass

    def _send(self, status, body, content_type):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status, obj):
        self._send(status, json.dumps(obj, ensure_ascii=False), "application/json; charset=utf-8")

    def _download(self, filename, body, content_type):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Disposition", 'attachment; filename="' + filename + '"')
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _serve_file(self, path):
        if not path.exists() or not path.is_file():
            self._send(404, "Not Found", "text/plain; charset=utf-8")
            return
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if ctype.startswith("text/"):
            ctype += "; charset=utf-8"
        self._send(200, path.read_bytes(), ctype)

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/":
            self._serve_file(ROOT / "templates" / "index.html")
            return

        if path == "/api/device":
            self._json(200, device_info())
            return

        if path == "/api/cases":
            self._json(200, [
                {
                    "id": c["id"],
                    "name": c["name"],
                    "priority": c["priority"],
                    "desc": c["desc"],
                    "steps": len(c["steps"]),
                    "custom": bool(c.get("custom")),
                }
                for c in all_cases()
            ])
            return

        if path == "/api/cases/detail":
            """返回单个用例完整内容（含步骤），供编辑使用。"""
            query = parse_qs(parsed.query)
            case_id = query.get("id", [""])[0]
            found = next((c for c in all_cases() if c["id"] == case_id), None)
            if not found:
                self._json(404, {"error": "用例不存在"})
            else:
                self._json(200, found)
            return

        if path == "/api/device/live":
            """真机实时画面：截图 + 可交互控件列表，供录制用例使用。"""
            try:
                info = device_info()
                if not info.get("connected"):
                    self._json(200, {"connected": False, "error": info.get("error", "设备未连接"),
                                     "nodes": [], "texts": []})
                    return
                shot = take_screenshot("live", "screen")
                nodes = dump_ui_nodes()
                texts = []
                for n in nodes:
                    for key in ("text", "desc"):
                        if n.get(key) and n[key] not in texts:
                            texts.append(n[key])
                self._json(200, {"connected": True, "screenshot": shot,
                                 "nodes": nodes, "texts": texts, "device": info})
            except Exception as exc:
                self._json(400, {"error": str(exc)})
            return

        if path == "/api/runs":
            with LOCK:
                running = [dict(v) for v in RUNS.values() if v.get("status") != "DONE"]
            self._json(200, {"running": running, "reports": report_summaries()})
            return

        if path == "/api/run":
            query = parse_qs(parsed.query)
            run_id = query.get("id", [None])[0]
            with LOCK:
                state = RUNS.get(run_id)
            if not state:
                self._json(404, {"error": "run not found"})
            else:
                self._json(200, state)
            return

        if path == "/api/report":
            query = parse_qs(parsed.query)
            name = query.get("file", [None])[0]
            target = REPORTS / Path(name or "").name
            if not target.is_file():
                self._json(404, {"error": "report not found"})
            else:
                self._send(200, target.read_bytes(), "application/json; charset=utf-8")
            return

        if path == "/api/reports/count":
            self._json(200, {"count": len(list(REPORTS.glob("*.json")))})
            return

        if path == "/api/template":
            query = parse_qs(parsed.query)
            kind = query.get("kind", ["names"])[0]
            if kind not in ("names", "sensitive", "avatars"):
                kind = "names"
            self._download(kind + "_template.csv", template_csv(kind),
                           "text/csv; charset=utf-8")
            return

        if path == "/api/imports":
            from pathlib import Path as _Path
            self._json(200, {
                "names": read_list("names"),
                "sensitive": read_list("sensitive"),
                "avatars": [_Path(p).name for p in avatar_files()],
            })
            return

        if path == "/api/batch":
            query = parse_qs(parsed.query)
            run_id = query.get("id", [None])[0]
            with LOCK:
                state = RUNS.get(run_id)
            if not state:
                self._json(404, {"error": "batch not found"})
            else:
                self._json(200, state)
            return

        if path == "/api/i18n/config":
            self._json(200, {
                "languages": LANGUAGES,
                "pages": PAGES,
            })
            return

        if path == "/api/apps":
            """列出设备上已安装的 TENNIX 版本，供邮箱登录等页面选择。"""
            try:
                self._json(200, list_installed_apps())
            except Exception as exc:
                self._json(200, {"packages": [], "current": "", "error": str(exc)})
            return

        if path == "/api/email/domains":
            """可选邮箱后缀 + 随机前缀。"""
            self._json(200, {"domains": DOMAINS, "random_prefix": random_prefix()})
            return

        if path == "/api/email/messages":
            sid = parse_qs(parsed.query).get("sid", [""])[0]
            if not sid:
                self._json(400, {"error": "缺少邮箱会话 sid"})
                return
            try:
                self._json(200, {"messages": get_messages(sid)})
            except Exception as exc:
                self._json(400, {"error": str(exc)})
            return

        if path.startswith("/artifacts/"):
            name = Path(unquote(path[len("/artifacts/"):])).name
            self._serve_file(ART / name)
            return

        if path.startswith("/avatars/"):
            name = Path(unquote(path[len("/avatars/"):])).name
            from batch_runner import AVATAR_FOLDER
            self._serve_file(AVATAR_FOLDER / name)
            return

        if path.startswith("/image-templates/"):
            name = Path(unquote(path[len("/image-templates/"):])).name
            from image_match import TPL_DIR
            self._serve_file(TPL_DIR / name)
            return

        if path == "/api/image/templates":
            from image_match import list_templates
            self._json(200, {"templates": list_templates()})
            return

        self._send(404, "Not Found", "text/plain; charset=utf-8")

    def do_POST(self):
        parsed = urlparse(self.path)
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw.decode("utf-8"))
        except Exception:
            self._json(400, {"error": "invalid json"})
            return

        if parsed.path == "/api/import/file":
            try:
                result = import_file(
                    kind=str(body.get("kind", "")),
                    filename=str(body.get("filename", "")),
                    text=body.get("text"),
                    base64_text=body.get("base64"),
                    column=body.get("column", 0),
                    has_header=body.get("has_header", True),
                    mode=str(body.get("mode", "replace")),
                )
                self._json(200, result)
            except Exception as exc:
                self._json(400, {"error": str(exc)})
            return

        if parsed.path == "/api/avatar/upload":
            """网页上传图片到 data/avatars，供批量换头像使用。"""
            images = body.get("images")
            if not isinstance(images, list) or not images:
                self._json(400, {"error": "没有可上传的图片"})
                return
            try:
                result = save_avatar_images(images)
                self._json(200, result)
            except Exception as exc:
                self._json(400, {"error": str(exc)})
            return

        if parsed.path == "/api/avatars/delete":
            """批量删除导入图片：body = {"files": [文件名, ...]} 或 {"all": true}。"""
            names = body.get("files")
            if body.get("all") is True:
                names = [Path(p).name for p in avatar_files()]
            if not isinstance(names, list) or not names:
                self._json(400, {"error": "请选择要删除的图片"})
                return
            removed, failed = [], []
            for name in names[:500]:
                safe = Path(str(name)).name
                ok, reason = delete_avatar_image(safe)
                if ok:
                    removed.append(safe)
                else:
                    failed.append({"name": safe, "error": reason})
            self._json(200, {"deleted": len(removed), "removed": removed,
                             "failed": failed, "remaining": len(avatar_files())})
            return

        if parsed.path == "/api/email/create":
            """创建临时邮箱，可指定前缀（留空随机）和后缀域名。"""
            try:
                prefix = str(body.get("prefix") or "").strip()
                domain = str(body.get("domain") or "").strip()
                self._json(200, create_mailbox(prefix or None, domain or None))
            except Exception as exc:
                self._json(400, {"error": "创建邮箱失败：" + str(exc)})
            return

        if parsed.path == "/api/email/login":
            """异步执行 App 邮箱注册/登录：创建邮箱 → 收验证码 → 填表提交。"""
            from datetime import datetime
            email = str(body.get("email") or "")
            sid = str(body.get("sid_token") or "")
            timeout = max(10, min(180, int(body.get("timeout") or 90)))
            manual_code = str(body.get("code") or "").strip()
            package = str(body.get("package") or "").strip()
            password = str(body.get("password") or "").strip()
            run_id = "E" + datetime.now().strftime("%Y%m%d_%H%M%S")
            ctrl = RunControl()
            with LOCK:
                CONTROLS[run_id] = ctrl
                RUNS[run_id] = {
                    "run_id": run_id, "status": "RUNNING", "current": 0,
                    "total": 1, "message": "准备邮箱注册登录", "logs": [],
                    "report": None, "kind": "email_login",
                }

            def email_worker():
                def progress(msg):
                    with LOCK:
                        state = RUNS.get(run_id)
                        if state:
                            state["message"] = msg
                            state.setdefault("logs", []).append(msg)
                try:
                    from auth_actions import run_email_login
                    result = run_email_login(
                        email or None, sid or None, timeout,
                        progress, ctrl, run_id, manual_code or None,
                        package=package or None, password=password or None,
                    )
                    report = {
                        "run_id": run_id, "kind": "email_login",
                        "created_at": datetime.now().isoformat(timespec="seconds"),
                        "total": 1,
                        "passed": 1 if result["ok"] else 0,
                        "failed": 0 if result["ok"] else 1,
                        "results": [{
                            "index": 1, "value": result["email"] or "",
                            "status": "PASS" if result["ok"] else "FAIL",
                            "result": "通过" if result["ok"] else "不通过",
                            "reason": result["reason"],
                            "detail": "；".join(result["logs"]),
                            "screenshot": Path(result["screenshot"]).name
                                          if result["screenshot"] else "",
                        }],
                        "title": "邮箱注册登录",
                        "summary": "邮箱注册登录：{}；邮箱 {}；验证码 {}。".format(
                            result["reason"], result["email"], result["code"] or "未取得"),
                    }
                    path = REPORTS / (run_id + ".json")
                    path.write_text(json.dumps(report, ensure_ascii=False, indent=2),
                                    encoding="utf-8")
                    report["report_file"] = path.name
                    with LOCK:
                        state = RUNS.get(run_id)
                        if state:
                            state.update({
                                "status": "DONE", "current": 1,
                                "message": result["reason"], "report": report,
                            })
                except Exception as exc:
                    with LOCK:
                        state = RUNS.get(run_id)
                        if state:
                            state.update({"status": "ERROR", "message": str(exc)})
                            state.setdefault("logs", []).append("异常：" + str(exc))

            threading.Thread(target=email_worker, daemon=True).start()
            self._json(200, {"run_id": run_id, "status": "RUNNING"})
            return

        if parsed.path == "/api/reports/delete":
            """批量删除指定报告：body = {"files": [文件名, ...]}。"""
            files = body.get("files")
            if not isinstance(files, list) or not files:
                self._json(400, {"error": "请选择要删除的报告"})
                return
            removed = []
            for name in files:
                target = REPORTS / Path(str(name)).name
                if target.exists():
                    try:
                        target.unlink()
                        removed.append(target.name)
                    except Exception:
                        pass
            if removed:
                with LOCK:
                    removed_set = set(removed)
                    stale = [rid for rid, state in RUNS.items()
                             if isinstance(state.get("report"), dict)
                             and state["report"].get("report_file") in removed_set]
                    for rid in stale:
                        RUNS.pop(rid, None)
                        CONTROLS.pop(rid, None)
            self._json(200, {"deleted": len(removed), "files": removed})
            return

        if parsed.path == "/api/cases":
            """新增自定义用例（真机录制）。"""
            try:
                item = add_case(body)
                self._json(200, {"case": item})
            except ValueError as exc:
                self._json(400, {"error": str(exc)})
            except Exception as exc:
                self._json(500, {"error": str(exc)})
            return

        if parsed.path == "/api/device/action":
            """真机调试：执行单个设备动作。"""
            action = str(body.get("action", ""))
            try:
                message = device_action(
                    action,
                    x=body.get("x"), y=body.get("y"),
                    seconds=body.get("seconds"), text=body.get("text"),
                    name=body.get("name"),
                    rid=body.get("rid"), cls=body.get("cls"),
                    desc=body.get("desc"), exact=body.get("exact"),
                    clickable=body.get("clickable"), enabled=body.get("enabled"),
                    template=body.get("template"), threshold=body.get("threshold"),
                )
                self._json(200, {"message": message})
            except Exception as exc:
                self._json(400, {"error": str(exc)})
            return

        if parsed.path == "/api/image/template/save":
            """保存真机框选生成的图像特征模板。"""
            try:
                from image_match import save_template
                info = save_template(body.get("name"), body.get("image"))
                self._json(200, {"template": info})
            except Exception as exc:
                self._json(400, {"error": str(exc)})
            return

        if parsed.path == "/api/image/template/delete":
            from image_match import delete_template
            delete_template(body.get("file"))
            self._json(200, {"ok": True})
            return

        if parsed.path == "/api/control":
            """暂停 / 继续 / 停止当前运行任务。"""
            run_id = str(body.get("run_id", ""))
            action = str(body.get("action", ""))
            with LOCK:
                ctrl = CONTROLS.get(run_id)
                state = RUNS.get(run_id)
            if not ctrl or not state:
                self._json(404, {"error": "任务不存在或已结束"})
                return
            if state.get("status") not in ("RUNNING", "PAUSED"):
                self._json(400, {"error": "任务已结束，无法控制"})
                return
            if action == "pause":
                ctrl.pause()
                with LOCK:
                    state["status"] = "PAUSED"
                    state["message"] = "已暂停（当前操作会立即停下，继续后从这一步重做）"
                    state.setdefault("logs", []).append("已暂停")
                self._json(200, {"status": "PAUSED"})
            elif action == "resume":
                ctrl.resume()
                with LOCK:
                    state["status"] = "RUNNING"
                    state["message"] = "已继续"
                    state.setdefault("logs", []).append("已继续")
                self._json(200, {"status": "RUNNING"})
            elif action == "stop":
                ctrl.stop()
                with LOCK:
                    state["message"] = "正在停止（当前这条执行完后退出）"
                    state.setdefault("logs", []).append("收到停止指令")
                self._json(200, {"status": "STOPPING"})
            else:
                self._json(400, {"error": "未知操作"})
            return

        if parsed.path in ("/api/imports/names", "/api/imports/sensitive"):
            kind = "names" if parsed.path.endswith("names") else "sensitive"
            try:
                saved = write_list(kind, str(body.get("content", "")))
                self._json(200, {"saved": saved})
            except Exception as exc:
                self._json(400, {"error": str(exc)})
            return

        if parsed.path == "/api/quick":
            names = body.get("names", [])
            avatars = body.get("avatars", [])
            if not isinstance(names, list) or not isinstance(avatars, list):
                self._json(400, {"error": "参数格式错误"})
                return
            names = [str(x) for x in names if str(x).strip()][:100]
            avatars = [str(x) for x in avatars if str(x).strip()][:100]
            if not names and not avatars:
                self._json(400, {"error": "请至少导入名字或头像"})
                return
            from datetime import datetime
            run_id = "Q" + datetime.now().strftime("%Y%m%d_%H%M%S")
            ctrl = RunControl()
            with LOCK:
                CONTROLS[run_id] = ctrl
                RUNS[run_id] = {
                    "run_id": run_id,
                    "status": "RUNNING",
                    "current": 0,
                    "total": max(len(names), len(avatars)),
                    "message": "准备开始连续测试",
                    "logs": [],
                    "report": None,
                    "kind": "quick",
                }

            def quick_worker():
                def progress(rid, index, total, message):
                    with LOCK:
                        state = RUNS.get(rid)
                        if state:
                            state.update({"current": index, "total": total, "message": message})
                            state["logs"].append(message)

                try:
                    report = run_quick_batch(names, avatars, progress, run_id, ctrl)
                    with LOCK:
                        state = RUNS.get(run_id)
                        if state:
                            stopped = bool(ctrl.stopped)
                            state.update({
                                "status": "STOPPED" if stopped else "DONE",
                                "current": state["total"],
                                "message": "已手动停止（已完成部分已保存）" if stopped
                                           else "连续测试完成（未重启 App）",
                                "report": report,
                            })
                            state["logs"].append(
                                ("停止: " if stopped else "完成: ") +
                                "{} 成功 / {} 失败".format(report["passed"], report["failed"])
                            )
                except Exception as exc:
                    with LOCK:
                        state = RUNS.get(run_id)
                        if state:
                            state.update({"status": "ERROR", "message": str(exc)})
                            state["logs"].append("连续测试异常: " + str(exc))

            threading.Thread(target=quick_worker, daemon=True).start()
            self._json(200, {"run_id": run_id, "status": "RUNNING"})
            return

        if parsed.path == "/api/i18n/switch":
            """手动切换单个语言（不改报告，仅切 App 语言）。"""
            lang = str(body.get("language") or "").strip()
            valid = {l["ui"] for l in LANGUAGES}
            if lang not in valid:
                self._json(400, {"error": "语言无效"})
                return
            try:
                ok = switch_language(lang)
                self._json(200, {"ok": bool(ok), "language": lang})
            except Exception as exc:
                self._json(400, {"error": str(exc)})
            return

        if parsed.path == "/api/i18n/run":
            """启动多语言走查任务。"""
            languages = body.get("languages")
            pages = body.get("pages")
            checks = body.get("checks")
            if not isinstance(languages, list) or not languages:
                self._json(400, {"error": "请至少选择一种语言"})
                return
            valid_lang = {l["ui"] for l in LANGUAGES}
            languages = [str(x) for x in languages if str(x) in valid_lang][:20]
            if not languages:
                self._json(400, {"error": "语言无效"})
                return
            if not isinstance(pages, list) or not pages:
                self._json(400, {"error": "请至少选择一个页面"})
                return
            valid_page = {p["id"] for p in PAGES}
            pages = [str(x) for x in pages if str(x) in valid_page]
            if not pages:
                self._json(400, {"error": "页面无效"})
                return
            if not isinstance(checks, dict):
                checks = {"chinese": True, "key": True, "placeholder": True}
            email_sid = str(body.get("email_sid") or "324757855")

            from datetime import datetime
            run_id = "I" + datetime.now().strftime("%Y%m%d_%H%M%S")
            ctrl = RunControl()
            with LOCK:
                CONTROLS[run_id] = ctrl
                RUNS[run_id] = {
                    "run_id": run_id,
                    "status": "RUNNING",
                    "current": 0,
                    "total": len(languages) * len(pages),
                    "message": "准备开始多语言走查",
                    "logs": [],
                    "report": None,
                    "kind": "i18n",
                }

            def i18n_worker():
                def progress(info):
                    if isinstance(info, dict):
                        message = info.get("message", "")
                        current = info.get("current")
                        total = info.get("total")
                    else:
                        message, current, total = str(info), None, None
                    with LOCK:
                        state = RUNS.get(run_id)
                        if state:
                            if current is not None:
                                state["current"] = current
                            if total is not None:
                                state["total"] = total
                            state["message"] = message
                            state["logs"].append(message)

                try:
                    report = run_i18n_audit(
                        languages, pages, checks, progress, ctrl, run_id, email_sid)
                    with LOCK:
                        state = RUNS.get(run_id)
                        if state:
                            stopped = bool(ctrl.stopped)
                            state.update({
                                "status": "STOPPED" if stopped else "DONE",
                                "current": state["total"],
                                "message": "已手动停止（已完成部分已保存）" if stopped
                                           else report["summary"],
                                "report": report,
                            })
                except Exception as exc:
                    with LOCK:
                        state = RUNS.get(run_id)
                        if state:
                            state.update({"status": "ERROR", "message": str(exc)})
                            state["logs"].append("走查异常: " + str(exc))

            threading.Thread(target=i18n_worker, daemon=True).start()
            self._json(200, {"run_id": run_id, "status": "RUNNING"})
            return

        if parsed.path == "/api/batch":
            kind = body.get("kind")
            items = body.get("items")
            if kind not in ("name", "avatar", "sensitive"):
                self._json(400, {"error": "任务类型无效"})
                return
            if not isinstance(items, list) or not items:
                self._json(400, {"error": "请至少导入一项数据"})
                return
            items = [str(x) for x in items if str(x).strip()][:200]
            from datetime import datetime
            run_id = "B" + datetime.now().strftime("%Y%m%d_%H%M%S")
            ctrl = RunControl()
            with LOCK:
                CONTROLS[run_id] = ctrl
                RUNS[run_id] = {
                    "run_id": run_id,
                    "status": "RUNNING",
                    "current": 0,
                    "total": len(items),
                    "message": "准备开始批量任务",
                    "logs": [],
                    "report": None,
                    "kind": kind,
                }

            def batch_worker():
                def progress(rid, index, total, message):
                    with LOCK:
                        state = RUNS.get(rid)
                        if state:
                            state.update({"current": index, "total": total, "message": message})
                            state["logs"].append(message)

                try:
                    report = run_batch(kind, items, progress, run_id, ctrl)
                    with LOCK:
                        state = RUNS.get(run_id)
                        if state:
                            stopped = bool(ctrl.stopped)
                            state.update({
                                "status": "STOPPED" if stopped else "DONE",
                                "current": state["total"],
                                "message": "已手动停止（已完成部分已保存）" if stopped
                                           else "批量任务完成",
                                "report": report,
                            })
                            state["logs"].append(
                                ("停止: " if stopped else "完成: ") +
                                "{} 成功 / {} 失败".format(report["passed"], report["failed"])
                            )
                except Exception as exc:
                    with LOCK:
                        state = RUNS.get(run_id)
                        if state:
                            state.update({"status": "ERROR", "message": str(exc)})
                            state["logs"].append("批量任务异常: " + str(exc))

            threading.Thread(target=batch_worker, daemon=True).start()
            self._json(200, {"run_id": run_id, "status": "RUNNING"})
            return

        if parsed.path != "/api/run":
            self._send(404, "Not Found", "text/plain; charset=utf-8")
            return

        case_ids = body.get("case_ids")
        if not isinstance(case_ids, list) or not case_ids:
            self._json(400, {"error": "请至少选择一个用例"})
            return

        valid = {c["id"] for c in all_cases()}
        case_ids = [cid for cid in case_ids if cid in valid]
        if not case_ids:
            self._json(400, {"error": "用例 ID 无效"})
            return
        try:
            repeat = max(1, min(20, int(body.get("repeat", 1))))
        except (TypeError, ValueError):
            repeat = 1

        from datetime import datetime
        run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
        ctrl = RunControl()
        with LOCK:
            CONTROLS[run_id] = ctrl
            RUNS[run_id] = {
                "run_id": run_id,
                "status": "RUNNING",
                "current": 0,
                "total": len(case_ids) * repeat,
                "message": "准备开始",
                "logs": [],
                "report": None,
                "repeat": repeat,
            }

        def worker():
            def progress(rid, index, total, message):
                with LOCK:
                    state = RUNS.get(rid)
                    if state:
                        state.update({"current": index, "total": total, "message": message})
                        state["logs"].append(message)

            try:
                report = run_suite(case_ids, progress, ctrl, repeat=repeat)
                with LOCK:
                    state = RUNS.get(run_id)
                    if state:
                        stopped = bool(ctrl.stopped)
                        state.update({
                            "status": "STOPPED" if stopped else "DONE",
                            "current": state["total"],
                            "message": "已手动停止（已完成部分已保存）" if stopped
                                       else "执行完成",
                            "report": report,
                        })
                        state["logs"].append(
                            ("停止: " if stopped else "完成: ") +
                            "{} 通过 / {} 失败，通过率 {}%".format(
                                report["passed"], report["failed"], report["pass_rate"]
                            )
                        )
            except Exception as exc:
                with LOCK:
                    state = RUNS.get(run_id)
                    if state:
                        state.update({"status": "ERROR", "message": str(exc)})
                        state["logs"].append("执行异常: " + str(exc))

        threading.Thread(target=worker, daemon=True).start()
        self._json(200, {"run_id": run_id, "status": "RUNNING"})

    def do_PUT(self):
        """更新用例：/api/cases?id=xxx，body 为完整用例。"""
        parsed = urlparse(self.path)
        if parsed.path != "/api/cases":
            self._send(404, "Not Found", "text/plain; charset=utf-8")
            return
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw.decode("utf-8"))
        except Exception:
            self._json(400, {"error": "invalid json"})
            return
        query = parse_qs(parsed.query)
        case_id = query.get("id", [str(body.get("id", ""))])[0]
        try:
            item = update_case(case_id, body)
            self._json(200, {"case": item})
        except ValueError as exc:
            self._json(400, {"error": str(exc)})
        except Exception as exc:
            self._json(500, {"error": str(exc)})

    def do_DELETE(self):
        """删除用例 / 报告：/api/cases?id=xxx 删除用例；?file=xxx 删除单个报告；/api/reports 删除全部。"""
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/api/avatar":
            query = parse_qs(parsed.query)
            name = query.get("file", [""])[0]
            ok, reason = delete_avatar_image(name)
            if ok:
                self._json(200, {"deleted": name})
            else:
                self._json(400, {"error": "删除失败：" + reason})
            return

        if path == "/api/cases":
            query = parse_qs(parsed.query)
            case_id = query.get("id", [""])[0]
            if not case_id:
                self._json(400, {"error": "缺少用例 ID"})
                return
            # 内置用例被编辑后，删除即恢复出厂默认
            if query.get("reset", ["0"])[0] == "1" and reset_builtin(case_id):
                self._json(200, {"reset": case_id})
                return
            if delete_case(case_id):
                self._json(200, {"deleted": case_id})
            else:
                self._json(404, {"error": "用例不存在"})
            return

        if path == "/api/report":
            query = parse_qs(parsed.query)
            name = query.get("file", [None])[0]
            target = REPORTS / Path(name or "").name
            if not target.exists():
                self._json(404, {"error": "报告不存在"})
                return
            try:
                target.unlink()
                # 同步清理运行态记录，避免状态栏残留
                with LOCK:
                    stale = []
                    for rid, state in RUNS.items():
                        rep = state.get("report")
                        if isinstance(rep, dict) and rep.get("report_file") == target.name:
                            stale.append(rid)
                    for rid in stale:
                        RUNS.pop(rid, None)
                        CONTROLS.pop(rid, None)
            except Exception as exc:
                self._json(500, {"error": "删除失败: " + str(exc)})
                return
            self._json(200, {"deleted": target.name})
            return

        if path == "/api/reports":
            removed = 0
            for p in REPORTS.glob("*.json"):
                try:
                    p.unlink()
                    removed += 1
                except Exception:
                    pass
            with LOCK:
                RUNS.clear()
                CONTROLS.clear()
            self._json(200, {"deleted": removed})
            return

        self._send(404, "Not Found", "text/plain; charset=utf-8")


if __name__ == "__main__":
    print("TENNIX 自动化测试平台已启动: http://127.0.0.1:" + str(PORT))
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
