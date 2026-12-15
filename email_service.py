# -*- coding: utf-8 -*-
"""GuerrillaMail 临时邮箱：自动创建邮箱、拉取收件箱、提取验证码。

用公开 AJAX API，必须带浏览器 User-Agent，否则 403。
每次 get_email_address 不带 sid_token 调用都会生成一个全新的临时邮箱。
"""

import json
import re
import time
import urllib.parse
import urllib.request

API = "https://api.guerrillamail.com/ajax.php"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")


def _request(params, timeout=20):
    url = API + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "application/json, text/plain, */*",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


# GuerrillaMail 网页下拉里可选的后缀；这些域名共享同一个别名收件箱，
# 所以发到任意后缀的邮件都能用同一个 sid_token 收到。
DOMAINS = [
    "guerrillamail.com",
    "guerrillamail.net",
    "guerrillamail.org",
    "guerrillamail.biz",
    "guerrillamail.de",
    "guerrillamail.info",
    "guerrillamailblock.com",
    "pokemail.net",
    "spam4.me",
]


def random_prefix(length=9):
    """生成随机邮箱前缀（小写字母+数字）。"""
    import random
    import string
    chars = string.ascii_lowercase + string.digits
    return "qa" + "".join(random.choice(chars) for _ in range(max(3, length - 2)))


def create_mailbox(prefix=None, domain=None):
    """创建临时邮箱，可指定前缀和后缀。

    prefix: 自定义别名（会自动清理非法字符）；为空则用随机别名。
    domain: 可选后缀，必须是 DOMAINS 之一；默认 guerrillamailblock.com。
    返回 {email, sid_token, alias, prefix, domain}。
    """
    data = _request({"f": "get_email_address", "lang": "en"})
    sid_token = data.get("sid_token", "")
    alias = data.get("alias", "")
    prefix = (prefix or "").strip()
    if prefix:
        # 与网页一致：只保留字母数字 - _ . +
        import re as _re
        prefix = _re.sub(r"[^A-Za-z0-9\-_.+]+", "", prefix)[:30]
    if not prefix:
        prefix = random_prefix()
    try:
        result = _request({"f": "set_email_user", "email_user": prefix,
                           "sid_token": sid_token})
        alias = result.get("alias", alias) or alias
    except Exception:
        pass
    domain = (domain or "").strip()
    if domain not in DOMAINS:
        domain = "guerrillamailblock.com"
    # 自定义域名仅影响展示与发码地址；收件仍走同一 sid_token。
    email = prefix + "@" + domain
    return {
        "email": email, "sid_token": sid_token, "alias": alias,
        "prefix": prefix, "domain": domain,
    }


def get_messages(sid_token, offset=0):
    """获取收件箱邮件列表。注意：列表接口不带正文，正文要用 fetch_body()。"""
    data = _request({
        "f": "get_email_list", "offset": offset,
        "sid_token": sid_token,
    })
    return data.get("list", [])


def fetch_body(sid_token, mail_id):
    """用 fetch_email 取邮件完整正文（列表接口的 excerpt 是空的）。"""
    data = _request({
        "f": "fetch_email", "email_id": mail_id,
        "sid_token": sid_token,
    })
    return data.get("mail_body") or data.get("mail_excerpt") or ""


def mailbox_for_session(sid_token):
    """用已有会话 sid_token 反查邮箱地址（如 mail_id=324757855）。"""
    data = _request({"f": "get_email_address", "sid_token": sid_token})
    return data.get("email_addr", "")


def extract_code_from_html(body):
    """从验证邮件正文提取验证码。

    TENNIX 的验证码把 6 位数字分散在多个 <div> 里，例如：
    <div>9</div><div>8</div><div>0</div>...  -> 980079
    兼容普通连续 4-8 位数字。
    """
    if not body:
        return ""
    # 优先：连续的 4-8 位数字（普通格式）
    m = re.search(r"\b(\d{4,8})\b", re.sub(r"<[^>]+>", " ", body))
    if m:
        return m.group(1)
    # 其次：逐位分散在标签里的数字，只取"verification code is"之后的那组
    tail = body
    marker = re.search(r"verification code is", body, re.I)
    if marker:
        tail = body[marker.end():]
    digits = re.findall(r"<div>\s*(\d)\s*</div>", tail)
    if len(digits) >= 4:
        return "".join(digits[:8])
    # 兜底：所有单个数字标签
    all_digits = re.findall(r"<div>\s*(\d)\s*</div>", body)
    if len(all_digits) >= 4:
        return "".join(all_digits[:8])
    return ""


def find_verification_code(sid_token, exclude_ids=None, pattern=None):
    """从收件箱里找验证码，返回第一条匹配邮件的信息；没有则返回 None。"""
    exclude = {str(x) for x in (exclude_ids or [])}
    for mail in get_messages(sid_token):
        mail_id = str(mail.get("mail_id", ""))
        if mail_id in exclude:
            continue
        subject = mail.get("mail_subject") or ""
        sender = mail.get("mail_from") or ""
        # 只认验证/注册确认类邮件，跳过欢迎邮件等
        # test 版注册发码的主题是「您的注册确认码」，需单独识别
        if not re.search(r"verif|code|验证码|登录|login|注册确认|确认码",
                         subject + " " + sender, re.I):
            continue
        # 列表接口正文为空，必须 fetch_email 取全文
        body = fetch_body(sid_token, mail_id)
        code = extract_code_from_html(body)
        if pattern:
            custom = re.findall(pattern, body)
            code = custom[-1] if custom else code
        if code:
            return {
                "code": code,
                "mail_id": mail_id,
                "subject": subject,
                "body": body[:2000],
                "from": sender,
            }
    return None


def wait_for_code(sid_token, timeout=90, exclude_ids=None, pattern=None,
                  progress=None, control=None):
    """轮询等待验证码邮件，超时返回 None。"""
    deadline = time.monotonic() + timeout
    tried = set()
    while time.monotonic() < deadline:
        if control:
            control.checkpoint()
        try:
            found = find_verification_code(sid_token, exclude_ids, pattern)
        except Exception as exc:
            found = None
            if progress:
                progress("读取邮箱失败，重试中：" + str(exc)[:80])
        if found and found["mail_id"] not in tried:
            return found
        tried.add(found["mail_id"] if found else "")
        if progress:
            progress("等待验证码邮件…（已等待 %d 秒）" % int(timeout - (deadline - time.monotonic())))
        time.sleep(2)
    return None
