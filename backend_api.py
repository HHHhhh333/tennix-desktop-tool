# -*- coding: utf-8 -*-
"""TENNIX 后端开放接口调用。

App 内硬编码的发码路径 /tennis/open/account/login/send-code/1.0.0 在当前
UAT 网关返回 404（App 版本与后端不匹配），实际可用的发码接口是
/tennis/open/account/send-code/1.0.0，参数 scene=login + email。
本模块绕过 App 的失效路径，直接从后端发验证码到临时邮箱。
"""

import json
import urllib.error
import urllib.request

BASE = "https://tennix.uat.xenhanced.top"
SEND_CODE = "/tennis/open/account/send-code/1.0.0"
LOGIN_CODE = "/tennis/open/account/login/code/1.0.0"


def _post(path, body, timeout=15):
    req = urllib.request.Request(
        BASE + path,
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "User-Agent": "Mozilla/5.0",
            "Accept": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def send_login_code(email, scene="login"):
    """向后端请求发送登录验证码到指定邮箱。

    返回 (ok: bool, message: str)。
    """
    try:
        data = _post(SEND_CODE, {"scene": scene, "email": email})
    except Exception as exc:
        return False, "发码请求失败：" + str(exc)[:120]
    code = data.get("code")
    msg = data.get("msg", "")
    if code == 0:
        return True, "验证码已发送到 " + email
    # 常见业务码
    if code == 6030:
        return False, "验证码发送过于频繁，请稍后再试（后端 6030）"
    if code == 6012:
        return False, "邮箱格式不被后端接受（后端 6012）：" + email
    return False, "发码失败：code=%s msg=%s" % (code, msg)
