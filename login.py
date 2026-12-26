import base64
import json
import os
import platform
import re
import sys
import time
from typing import Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urljoin, urlparse
import requests

from args import parse_args
from encode import encodeUserInfo, sha1_hash
from jQuery import get_current_timestamp, jquery_mock_callback
from md5 import md5

DEFAULT_PORTAL_URL = "https://newauth.wzu.edu.cn"
DEFAULT_AC_ID = "11"
DEFAULT_TIMEOUT = 10
HIDDEN_PRODUCT_IDS = {"14", "21"}
PROBE_204_URLS = (
    "http://connect.rom.miui.com/generate_204",
    "http://connectivitycheck.platform.hicloud.com/generate_204",
    "http://edge-http.microsoft.com/captiveportal/generate_204",
)


def log_msg(message: str) -> None:
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{ts}] {message}", flush=True)


def check_internet_204(
    timeout: float = 3.0, use_proxy: bool = False
) -> Tuple[bool, str, Optional[str]]:
    """
    通过多个 HTTP 204 探测点检测外网连通性：
    - 任意探测点返回 HTTP 204 -> (True, 详情, None)
    - 收到 302/200（BRAS 认证劫持）-> (False, 详情, 提取到的跳转 URL 或 None)
    - 全部超时/连接异常 -> (False, 错误详情, None)
    """
    probe_session = requests.Session()
    probe_session.trust_env = use_proxy
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        )
    }

    last_err = ""
    for url in PROBE_204_URLS:
        try:
            resp = probe_session.get(
                url, headers=headers, timeout=timeout, allow_redirects=False
            )
            if resp.status_code == 204:
                return True, f"204 OK ({url})", None
            if resp.status_code in (200, 301, 302, 303, 307, 308):
                redirect_url = resp.headers.get("Location") or _extract_next_redirect(
                    resp.text, url
                )
                return (
                    False,
                    f"检测到网关劫持 (HTTP {resp.status_code}, {url})",
                    redirect_url,
                )
            last_err = f"HTTP {resp.status_code} ({url})"
        except requests.RequestException as exc:
            last_err = f"{type(exc).__name__}: {exc}"

    return False, f"所有 204 探测点均失败: {last_err}", None


def normalize_portal_url(raw_host: str) -> Tuple[str, str, str]:
    """从用户输入的主机名或完整 URL 中解析出 (base_url, ac_id, user_ip)。"""
    text = (raw_host or "").strip()
    if not text:
        return "", "", ""
    if "://" not in text:
        scheme = "https" if text.lower().startswith("newauth.") else "http"
        text = f"{scheme}://{text}"
    parsed = urlparse(text)
    netloc = parsed.netloc or parsed.path.split("/", 1)[0]
    if not netloc:
        return "", "", ""
    scheme = parsed.scheme or "https"
    base_url = f"{scheme}://{netloc}".rstrip("/")
    query = parse_qs(parsed.query)
    url_ac_id = query.get("ac_id", [""])[0].strip()
    url_ip = query.get("userip", [""])[0].strip()
    return base_url, url_ac_id, url_ip


def build_headers(base_url: str) -> dict:
    return {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        ),
        "Accept": "application/json, text/javascript, application/javascript, */*; q=0.01",
        "X-Requested-With": "XMLHttpRequest",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Referer": f"{base_url}/srun_portal_pc",
        "Cookie": "lang=zh-CN",
    }


def detect_device_info() -> Tuple[str, str]:
    sys_name = platform.system().lower()
    if "windows" in sys_name:
        return "Windows 10", "Windows"
    if "darwin" in sys_name:
        return "Mac OS", "Macintosh"
    return "Linux", "Linux"


def parse_jsonp(text: str) -> dict:
    cleaned = text.strip()
    match = re.match(r"^[\w.$]+\(([\s\S]*)\);?$", cleaned)
    if match:
        cleaned = match.group(1)
    return json.loads(cleaned)


def parse_response_data(resp: requests.Response, step: str, jsonp: bool = True) -> dict:
    """解析 JSON/JSONP 响应；若返回非 JSON 内容，输出状态码、URL 与响应片段便于排查。"""
    try:
        return parse_jsonp(resp.text) if jsonp else resp.json()
    except json.JSONDecodeError as exc:
        preview = resp.text.strip()[:300] if resp.text and resp.text.strip() else "(空响应)"
        content_type = resp.headers.get("Content-Type", "")
        raise RuntimeError(
            f"[{step}] 接口未返回有效 JSON（HTTP {resp.status_code}, "
            f"Content-Type={content_type!r}, URL={resp.url}）\n"
            f"响应前300字符: {preview}"
        ) from exc


def is_portal_success(res: dict) -> bool:
    """与新版 Portal.js 一致的响应成功判断逻辑。"""
    if not isinstance(res, dict):
        return False
    if "code" in res and res["code"] is not None:
        try:
            return int(res["code"]) == 0
        except (TypeError, ValueError):
            return False
    if "error" in res and res["error"] is not None:
        return res["error"] == "ok"
    return res.get("success") is True or res.get("message") == "E0000"


def _extract_next_redirect(html: str, current_url: str) -> Optional[str]:
    """提取 BRAS JS 跳转（location.href）或 HTML meta refresh 目标 URL。"""
    js_redirect = re.search(
        r"""location\.href\s*=\s*["']([^"']+)["']""",
        html,
        re.IGNORECASE,
    )
    if js_redirect:
        return urljoin(current_url, js_redirect.group(1).replace("&amp;", "&"))

    meta_refresh = re.search(
        r"""http-equiv=["']refresh["'][^>]*content=["'][^"']*url=([^"']+)["']""",
        html,
        re.IGNORECASE,
    )
    if meta_refresh:
        return urljoin(current_url, meta_refresh.group(1).replace("&amp;", "&"))
    return None


def fetch_portal_config(session: requests.Session, base_url: str, headers: dict) -> dict:
    """访问认证入口，自动跟随 HTTP/JS/meta 跳转并解析最终 base_url、acid 和 ip。"""
    result = {"base_url": base_url}
    current_url = f"{base_url}/"
    try:
        resp = None
        for _ in range(5):
            resp = session.get(current_url, headers=headers, timeout=DEFAULT_TIMEOUT)
            resp.raise_for_status()

            parsed = urlparse(resp.url)
            if parsed.scheme and parsed.netloc:
                result["base_url"] = f"{parsed.scheme}://{parsed.netloc}".rstrip("/")
            query = parse_qs(parsed.query)
            if query.get("ac_id"):
                result["acid"] = query["ac_id"][0].strip()
            if query.get("userip"):
                result["ip"] = query["userip"][0].strip()

            if "var CONFIG" in resp.text:
                break

            next_url = _extract_next_redirect(resp.text, resp.url)
            if not next_url or next_url == resp.url:
                fallback = f"{result['base_url']}/srun_portal_pc"
                if resp.url != fallback:
                    resp = session.get(fallback, headers=headers, timeout=DEFAULT_TIMEOUT)
                    resp.raise_for_status()
                break
            current_url = next_url

        if resp is not None:
            acid_match = re.search(r"""acid\s*:\s*["']([^"']+)["']""", resp.text)
            ip_match = re.search(r"""\bip\s*:\s*["']([^"']+)["']""", resp.text)
            if acid_match:
                result["acid"] = acid_match.group(1).strip()
            if ip_match and ip_match.group(1).strip():
                result["ip"] = ip_match.group(1).strip()
    except requests.RequestException:
        pass
    return result


def check_online(
    session: requests.Session, base_url: str, headers: dict, ip: str = ""
) -> Optional[dict]:
    """查询当前 IP 是否已在线。"""
    params = {
        "callback": jquery_mock_callback(),
        "_": str(get_current_timestamp()),
    }
    if ip:
        params["ip"] = ip
    try:
        resp = session.get(
            f"{base_url}/cgi-bin/rad_user_info",
            params=params,
            headers=headers,
            timeout=DEFAULT_TIMEOUT,
        )
        resp.raise_for_status()
        data = parse_jsonp(resp.text)
        if data.get("error") == "ok":
            return data
    except (requests.RequestException, json.JSONDecodeError):
        pass
    return None


def _extract_products(raw_list: list) -> List[Dict[str, str]]:
    products = []
    for item in raw_list:
        if not isinstance(item, dict):
            continue
        pid = ""
        for key in ("products_id", "product_id", "id"):
            val = item.get(key)
            if val is not None and str(val) != "":
                pid = str(val)
                break
        if not pid:
            continue
        pname = pid
        for key in ("products_name", "product_name", "name"):
            val = item.get(key)
            if val is not None and str(val) != "":
                pname = str(val)
                break
        products.append({"id": pid, "name": pname})
    return products


def precheck_and_select_product(
    session: requests.Session,
    base_url: str,
    headers: dict,
    username: str,
    passwd: str,
    preferred_product_id: str = "",
) -> Optional[str]:
    """对应新版 Portal.js 的 precheckAccountProduct：获取产品列表并提交产品排序。"""
    resp = session.post(
        f"{base_url}/v1/precheck_account",
        data={"user_name": username, "password": passwd},
        headers=headers,
        timeout=DEFAULT_TIMEOUT,
    )
    if resp.status_code == 404:
        return None
    resp.raise_for_status()
    payload = parse_response_data(resp, "precheck_account", jsonp=False)
    if not is_portal_success(payload):
        msg = payload.get("message") or payload.get("error_msg") or payload.get("error") or payload
        raise RuntimeError(f"账号预检/获取产品列表失败: {msg}")

    raw_data = payload.get("data")
    if not isinstance(raw_data, list):
        raise RuntimeError(f"预检未返回产品列表: {payload}")

    valid_products = _extract_products(raw_data)
    if not valid_products:
        raise RuntimeError(f"账号下未找到可用产品: {payload}")

    visible_products = [p for p in valid_products if p["id"] not in HIDDEN_PRODUCT_IDS]
    if not visible_products:
        hidden_products = [p for p in valid_products if p["id"] in HIDDEN_PRODUCT_IDS]
        selected = hidden_products[0]
    elif preferred_product_id:
        matched = [p for p in valid_products if p["id"] == preferred_product_id]
        if matched:
            selected = matched[0]
        else:
            available = ", ".join(f"{p['name']}(id={p['id']})" for p in valid_products)
            raise RuntimeError(
                f"指定的产品 ID {preferred_product_id!r} 不在账号可用列表中，可选产品: {available}"
            )
    elif len(visible_products) == 1:
        selected = visible_products[0]
    elif sys.stdin.isatty():
        print("检测到多个可用网络产品：")
        for idx, prod in enumerate(visible_products, 1):
            print(f"  [{idx}] {prod['name']} (id={prod['id']})")
        choice = input(f"请选择产品编号 [1-{len(visible_products)}]（直接回车默认选 1）: ").strip()
        if not choice:
            selected = visible_products[0]
        elif choice.isdigit() and 1 <= int(choice) <= len(visible_products):
            selected = visible_products[int(choice) - 1]
        else:
            matched = [p for p in visible_products if p["id"] == choice]
            if not matched:
                raise RuntimeError(f"无效的产品选择: {choice!r}")
            selected = matched[0]
    else:
        selected = visible_products[0]
        print(
            f"非交互模式自动选择首个产品: {selected['name']} (id={selected['id']})，"
            "如需固定产品可通过 --product_id 指定。"
        )

    sort_resp = session.get(
        f"{base_url}/v1/srun_portal_proxy",
        params={
            "uri": "/api/v1/product/sort",
            "user_name": username,
            "products_id": selected["id"],
        },
        headers=headers,
        timeout=DEFAULT_TIMEOUT,
    )
    sort_resp.raise_for_status()
    sort_payload = parse_response_data(sort_resp, "product_sort", jsonp=False)
    if not is_portal_success(sort_payload):
        msg = (
            sort_payload.get("message")
            or sort_payload.get("error_msg")
            or sort_payload.get("error")
            or sort_payload
        )
        raise RuntimeError(f"提交产品选择失败 (id={selected['id']}): {msg}")

    print(f"已选定产品: {selected['name']} (id={selected['id']})")
    return selected["id"]


def check_captcha_required(
    session: requests.Session, base_url: str, headers: dict, username: str, ip: str
) -> bool:
    """调用 /v2/srun_portal_captcha_image_info 检查当前登录是否需要图形验证码。"""
    try:
        resp = session.get(
            f"{base_url}/v2/srun_portal_captcha_image_info",
            params={"user_name": username, "ip": ip},
            headers=headers,
            timeout=DEFAULT_TIMEOUT,
        )
        if resp.status_code == 404:
            return False
        resp.raise_for_status()
        data = resp.json()
        return data.get("code") == 0 and str(data.get("data")) == "1"
    except (requests.RequestException, json.JSONDecodeError):
        return False


def fetch_and_prompt_captcha(
    session: requests.Session, base_url: str, headers: dict, captcha_file: str
) -> Tuple[str, str]:
    """获取图形验证码图片并保存到本地，提示用户手动查看并输入。"""
    resp = session.get(
        f"{base_url}/v2/srun_portal_captcha_image",
        params={"t": int(time.time())},
        headers=headers,
        timeout=DEFAULT_TIMEOUT,
    )
    resp.raise_for_status()
    payload = parse_response_data(resp, "get_captcha", jsonp=False)
    if payload.get("code") != 0 or not isinstance(payload.get("data"), dict):
        raise RuntimeError(f"获取验证码失败: {payload}")

    captcha_id = payload["data"].get("captcha_id", "")
    captcha_img = payload["data"].get("captcha_img", "")
    if not captcha_id or not captcha_img:
        raise RuntimeError(f"验证码响应缺少必要字段: {payload}")

    b64_data = captcha_img.split(",", 1)[-1]
    img_path = os.path.abspath(captcha_file)
    with open(img_path, "wb") as f:
        f.write(base64.b64decode(b64_data))

    print(f"网关要求输入图形验证码，已保存至: {img_path}")
    if not sys.stdin.isatty():
        raise RuntimeError("当前为非交互终端，无法手动输入验证码，请打开浏览器或交互运行脚本。")

    captcha_val = input("请查看验证码图片并输入验证码（直接回车取消）: ").strip()
    if not captcha_val:
        raise RuntimeError("已取消登录：未输入验证码。")
    return captcha_id, captcha_val


def get_challenge(
    session: requests.Session, base_url: str, headers: dict, username: str, ip: str
) -> Tuple[str, str]:
    """请求 /cgi-bin/get_challenge 获取 token，并在未指定 IP 时自动回填 client_ip。"""
    params = {
        "callback": jquery_mock_callback(),
        "username": username,
        "ip": ip,
        "_": str(get_current_timestamp()),
    }
    resp = session.get(
        f"{base_url}/cgi-bin/get_challenge",
        params=params,
        headers=headers,
        timeout=DEFAULT_TIMEOUT,
    )
    resp.raise_for_status()
    data = parse_response_data(resp, "get_challenge", jsonp=True)
    if data.get("error") != "ok" or not data.get("challenge"):
        raise RuntimeError(f"获取 challenge 失败: {data}")

    resolved_ip = ip or data.get("client_ip") or data.get("online_ip") or ""
    return data["challenge"], resolved_ip


def submit_login(
    session: requests.Session,
    base_url: str,
    headers: dict,
    username: str,
    passwd: str,
    ip: str,
    ac_id: str,
    token: str,
    captcha_id: str = "",
    captcha_val: str = "",
) -> dict:
    """按 srun_bx1 协议加密参数并提交至 /cgi-bin/srun_portal。"""
    n = "200"
    auth_type = "1"
    enc_ver = "srun_bx1"

    hmd5 = md5(passwd, token)
    info_dict = {
        "username": username,
        "password": passwd,
        "ip": ip,
        "acid": ac_id,
        "enc_ver": enc_ver,
    }
    info_json = json.dumps(info_dict, separators=(",", ":"), ensure_ascii=False)
    encoded_info = encodeUserInfo(info_json, token)

    chk_str = (
        token + username
        + token + hmd5
        + token + ac_id
        + token + ip
        + token + n
        + token + auth_type
        + token + encoded_info
    )
    checksum = sha1_hash(chk_str)
    device, platform_name = detect_device_info()

    params = {
        "callback": jquery_mock_callback(),
        "action": "login",
        "username": username,
        "password": f"{{MD5}}{hmd5}",
        "os": device,
        "name": platform_name,
        "nas_ip": "",
        "double_stack": "0",
        "chksum": checksum,
        "info": encoded_info,
        "ac_id": ac_id,
        "ip": ip,
        "n": n,
        "type": auth_type,
        "captchaVal": captcha_val,
        "_": str(get_current_timestamp()),
    }
    if captcha_id:
        params["captchaId"] = captcha_id
    resp = session.get(
        f"{base_url}/cgi-bin/srun_portal",
        params=params,
        headers=headers,
        timeout=DEFAULT_TIMEOUT,
    )
    resp.raise_for_status()
    return parse_response_data(resp, "srun_portal", jsonp=True)


def run_once(
    args,
    base_url: str,
    url_ac_id: str,
    url_ip: str,
    username: str = "",
    passwd: str = "",
) -> int:
    use_proxy = bool(getattr(args, "use_proxy", False))
    probe_timeout = float(getattr(args, "probe_timeout", 3.0))
    skip_204 = bool(getattr(args, "skip_204", False))

    probe_redirect_url = None
    if not args.force and not skip_204:
        is_online, detail, probe_redirect_url = check_internet_204(
            timeout=probe_timeout, use_proxy=use_proxy
        )
        if is_online:
            log_msg(f"当前网络连通正常 ({detail})，无需重新登录。如需强制重登请加 --force。")
            return 0
        log_msg(f"外网连通性检测未通过 ({detail})，开始尝试认证登录...")

    if probe_redirect_url:
        redir_base, redir_ac_id, redir_ip = normalize_portal_url(probe_redirect_url)
        if redir_base:
            base_url = redir_base
        if redir_ac_id and not url_ac_id:
            url_ac_id = redir_ac_id
        if redir_ip and not url_ip:
            url_ip = redir_ip

    session = requests.Session()
    session.trust_env = use_proxy
    session.verify = not bool(getattr(args, "insecure", False))

    headers = build_headers(base_url)
    portal_cfg = fetch_portal_config(session, base_url, headers)
    if portal_cfg.get("base_url") and portal_cfg["base_url"] != base_url:
        log_msg(f"检测到网关跳转，自动切换认证地址: {base_url} -> {portal_cfg['base_url']}")
        base_url = portal_cfg["base_url"]
        headers = build_headers(base_url)

    ac_id = (args.ac_id or portal_cfg.get("acid") or url_ac_id or DEFAULT_AC_ID).strip()
    ip = (args.ip or portal_cfg.get("ip") or url_ip or "").strip()

    if not args.force and skip_204:
        online_info = check_online(session, base_url, headers, ip)
        if online_info:
            log_msg(
                f"当前已在线，无需重复登录 (账号: {online_info.get('user_name', '-')}, "
                f"IP: {online_info.get('online_ip', ip or '-')}, "
                f"产品: {online_info.get('products_name', '-')})。"
                "如需强制重新登录请添加 --force 参数。"
            )
            return 0

    username = (username or args.username or "").strip()
    passwd = passwd or args.passwd or ""
    if not username:
        username = input("Please enter your username: ").strip()
    if not passwd:
        passwd = input("Please input your password: ")

    if not args.skip_product_precheck:
        precheck_and_select_product(
            session=session,
            base_url=base_url,
            headers=headers,
            username=username,
            passwd=passwd,
            preferred_product_id=(args.product_id or "").strip(),
        )

    token, ip = get_challenge(session, base_url, headers, username, ip)
    if not ip:
        ip = input("Unable to detect IP automatically, please enter your IP: ").strip()
        token, ip = get_challenge(session, base_url, headers, username, ip)

    captcha_id = ""
    captcha_val = ""
    if check_captcha_required(session, base_url, headers, username, ip):
        captcha_id, captcha_val = fetch_and_prompt_captcha(
            session, base_url, headers, args.captcha_file
        )

    result = submit_login(
        session=session,
        base_url=base_url,
        headers=headers,
        username=username,
        passwd=passwd,
        ip=ip,
        ac_id=ac_id,
        token=token,
        captcha_id=captcha_id,
        captcha_val=captcha_val,
    )

    if result.get("error") == "vcode_error":
        log_msg("服务端提示验证码错误或需要验证码，正在刷新验证码重试...")
        captcha_id, captcha_val = fetch_and_prompt_captcha(
            session, base_url, headers, args.captcha_file
        )
        token, ip = get_challenge(session, base_url, headers, username, ip)
        result = submit_login(
            session=session,
            base_url=base_url,
            headers=headers,
            username=username,
            passwd=passwd,
            ip=ip,
            ac_id=ac_id,
            token=token,
            captcha_id=captcha_id,
            captcha_val=captcha_val,
        )

    if result.get("error") == "ok" or result.get("res") == "ok":
        log_msg(
            f"登录成功: {result.get('suc_msg') or result.get('error_msg') or 'ok'} "
            f"(账号: {username}, IP: {result.get('online_ip') or ip}, ac_id: {ac_id})"
        )
        return 0

    log_msg(
        f"登录失败: error={result.get('error')}, ecode={result.get('ecode')}, "
        f"error_msg={result.get('error_msg')}, ploy_msg={result.get('ploy_msg')}"
    )
    print(json.dumps(result, ensure_ascii=False))
    return 1


def watch_loop(args, base_url: str, url_ac_id: str, url_ip: str) -> int:
    username = (args.username or "").strip()
    passwd = args.passwd or ""
    if not username:
        username = input("Please enter your username: ").strip()
    if not passwd:
        passwd = input("Please input your password: ")

    interval = max(5, int(getattr(args, "interval", 30)))
    use_proxy = bool(getattr(args, "use_proxy", False))
    probe_timeout = float(getattr(args, "probe_timeout", 3.0))

    log_msg(f"已启动 204 断网监测守护模式（检测间隔: {interval}s，按 Ctrl+C 退出）")
    consecutive_failures = 0
    was_online: Optional[bool] = None

    while True:
        try:
            is_online, detail, _ = check_internet_204(
                timeout=probe_timeout, use_proxy=use_proxy
            )
            if is_online:
                if was_online is not True:
                    log_msg(f"网络在线 ({detail})")
                was_online = True
                consecutive_failures = 0
                time.sleep(interval)
                continue

            was_online = False
            log_msg(f"检测到断网 ({detail})，尝试自动重连...")
            try:
                code = run_once(
                    args,
                    base_url=base_url,
                    url_ac_id=url_ac_id,
                    url_ip=url_ip,
                    username=username,
                    passwd=passwd,
                )
            except Exception as exc:
                log_msg(f"重连过程出错: {exc}")
                code = 1

            if code == 0:
                consecutive_failures = 0
                time.sleep(interval)
            else:
                consecutive_failures += 1
                backoff = min(max(interval, 30) * (2 ** (consecutive_failures - 1)), 300)
                log_msg(f"重连失败（连续第 {consecutive_failures} 次），{backoff}s 后重试...")
                time.sleep(backoff)
        except KeyboardInterrupt:
            log_msg("收到退出信号，守护模式已停止。")
            return 0


def main(args) -> int:
    raw_host = (args.login_host or "").strip()
    if not raw_host:
        raw_host = (
            input(f"Please enter login host (default {DEFAULT_PORTAL_URL}): ").strip()
            or DEFAULT_PORTAL_URL
        )
    base_url, url_ac_id, url_ip = normalize_portal_url(raw_host)
    if not base_url:
        raise RuntimeError(f"无法解析登录网关地址: {raw_host!r}")

    if getattr(args, "watch", False):
        return watch_loop(args, base_url, url_ac_id, url_ip)
    return run_once(args, base_url, url_ac_id, url_ip)


if __name__ == "__main__":
    cli_args = parse_args()
    try:
        sys.exit(main(cli_args))
    except Exception as exc:
        print(f"运行出错: {exc}", file=sys.stderr)
        sys.exit(1)

