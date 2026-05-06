#!/usr/bin/env python3
"""从小米运动 (Mi Fitness) API 拉取健康数据（步数、睡眠、心率）。

凭据从环境变量读取（推荐通过 .env 文件管理）：
  MI_USERNAME    小米账号（手机号或邮箱）
  MI_PASSWORD    小米密码
  MI_TOKEN_PATH  Token 缓存路径，默认 ~/.mi_fitness_token.json

当登录被验证码拦截时（API code 87001），可手动获取 token：
  1. 浏览器登录 https://account.xiaomi.com（选择 miothealth 服务）
  2. 打开开发者工具 -> Network，找到 hlth.io.mi.com 的请求，复制 Cookie 与 ssecurity
  3. 手动写入 token 文件（默认 ~/.mi_fitness_token.json）：
     {
       "ssecurity": "<base64 编码的 ssecurity>",
       "cookies": "serviceToken=xxx; userId=xxx; ...",
       "saved_at": "2026-03-26T13:00:00"
     }
     cookies 也可写为 {"key": "value"} 字典形式
"""

import argparse
import base64
import hashlib
import http.cookiejar
import json
import os
import random
import string
import struct
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime


class AuthError(Exception):
    pass


class FetchError(Exception):
    pass


LOGIN_PREFIX = "&&&START&&&"
BASE_URL = "https://hlth.io.mi.com"
API_PATH = "/app/v1/data/get_fitness_data_by_time"

DEFAULT_TOKEN_FILE = os.path.expanduser(
    os.environ.get("MI_TOKEN_PATH", "~/.mi_fitness_token.json")
)
TOKEN_MAX_AGE_DAYS = 30


def rand_string(n):
    chars = string.ascii_letters + string.digits
    return "".join(random.choice(chars) for _ in range(n))


def read_login_response(resp):
    body = resp.read()
    text = body.decode("utf-8")
    if not text.startswith(LOGIN_PREFIX):
        raise Exception(f"unexpected login response: {text[:200]}")
    return json.loads(text[len(LOGIN_PREFIX):])


def service_login(opener):
    url = "https://account.xiaomi.com/pass/serviceLogin?_json=true&sid=miothealth"
    req = urllib.request.Request(url)
    resp = opener.open(req)
    return read_login_response(resp)


def service_login2(opener, res1, username, password):
    hash_pw = hashlib.md5(password.encode()).hexdigest().upper()
    form = urllib.parse.urlencode({
        "_json": "true",
        "hash": hash_pw,
        "sid": res1["sid"],
        "callback": res1["callback"],
        "_sign": res1["_sign"],
        "qs": res1["qs"],
        "user": username,
    }).encode()

    req = urllib.request.Request(
        "https://account.xiaomi.com/pass/serviceLoginAuth2",
        data=form,
        headers={
            "Cookie": f"deviceId={rand_string(16)}",
            "Content-Type": "application/x-www-form-urlencoded",
        },
    )
    resp = opener.open(req)
    return read_login_response(resp)


def service_login3(location):
    """跟随重定向链，从 Set-Cookie 头里收集 cookie。"""
    import http.client
    from urllib.parse import urlparse

    cookies_parts = []
    url = location

    while url:
        parsed = urlparse(url)
        if parsed.scheme == "https":
            conn = http.client.HTTPSConnection(parsed.hostname, parsed.port or 443)
        else:
            conn = http.client.HTTPConnection(parsed.hostname, parsed.port or 80)

        path = parsed.path
        if parsed.query:
            path += "?" + parsed.query

        conn.request("GET", path)
        resp = conn.getresponse()
        resp.read()

        for header, value in resp.getheaders():
            if header.lower() == "set-cookie":
                cookies_parts.append(value.split(";")[0])

        if resp.status in (301, 302, 303, 307, 308):
            url = resp.getheader("Location")
        else:
            url = None

        conn.close()

    return "; ".join(cookies_parts)


def gen_nonce():
    rand_bytes = os.urandom(8)
    ts = int(time.time()) // 60
    return rand_bytes + struct.pack(">I", ts)


def gen_signed_nonce(ssecurity, nonce):
    h = hashlib.sha256()
    h.update(ssecurity)
    h.update(nonce)
    return h.digest()


def rc4_crypt(key, plaintext):
    """RC4 加密，跳过前 1024 字节（与小米服务端实现对齐）。"""
    S = list(range(256))
    j = 0
    for i in range(256):
        j = (j + S[i] + key[i % len(key)]) % 256
        S[i], S[j] = S[j], S[i]

    i = j = 0
    for _ in range(1024):
        i = (i + 1) % 256
        j = (j + S[i]) % 256
        S[i], S[j] = S[j], S[i]

    out = bytearray(len(plaintext))
    for k in range(len(plaintext)):
        i = (i + 1) % 256
        j = (j + S[i]) % 256
        S[i], S[j] = S[j], S[i]
        out[k] = plaintext[k] ^ S[(S[i] + S[j]) % 256]

    return bytes(out)


def gen_signature64(method, path, form_data, rc4_hash, signed_nonce):
    s = f"{method}&{path}&data={form_data}"
    if rc4_hash is not None:
        s += f"&rc4_hash__={rc4_hash}"
    s += "&" + base64.b64encode(signed_nonce).decode()
    h = hashlib.sha1(s.encode()).digest()
    return base64.b64encode(h).decode()


def api_request(cookies, ssecurity, params):
    nonce = gen_nonce()
    signed_nonce = gen_signed_nonce(ssecurity, nonce)

    data_str = params

    rc4_hash = gen_signature64("POST", API_PATH, data_str, None, signed_nonce)

    enc_data = base64.b64encode(rc4_crypt(signed_nonce, data_str.encode())).decode()
    enc_hash = base64.b64encode(rc4_crypt(signed_nonce, rc4_hash.encode())).decode()

    signature = gen_signature64("POST", API_PATH, enc_data, enc_hash, signed_nonce)

    form = urllib.parse.urlencode({
        "data": enc_data,
        "rc4_hash__": enc_hash,
        "signature": signature,
        "_nonce": base64.b64encode(nonce).decode(),
    }).encode()

    req = urllib.request.Request(
        BASE_URL + API_PATH,
        data=form,
        headers={
            "Cookie": cookies,
            "Content-Type": "application/x-www-form-urlencoded",
        },
    )

    try:
        resp = urllib.request.urlopen(req)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise AuthError(f"HTTP {e.code}")
        raise FetchError(f"HTTP {e.code}: {e.reason}")

    body = resp.read().decode()
    ciphertext = base64.b64decode(body)
    plaintext = rc4_crypt(signed_nonce, ciphertext)
    result = json.loads(plaintext)

    code = result.get("code")
    if code in (401, 403, 87001):
        raise AuthError(f"API code {code}: {result.get('message', '')}")
    if code != 0:
        raise FetchError(f"API error code {code}: {result.get('message', 'unknown')}")

    return result["result"]


def fetch_data(auth_state, relogin_fn, key, start_ts=1):
    MAX_AUTH_RETRIES = 4
    MAX_TOTAL_AUTH_FAILS = 5

    ts = int(time.time()) + 86400
    all_data = []
    next_key = None
    page = 0
    total_auth_fails = 0

    while True:
        params = {"start_time": start_ts, "end_time": ts, "key": key}
        if next_key:
            params["next_key"] = next_key

        for attempt in range(MAX_AUTH_RETRIES + 1):
            try:
                result = api_request(
                    auth_state["cookies"],
                    auth_state["ssecurity"],
                    json.dumps(params, separators=(",", ":")),
                )
                break
            except AuthError as e:
                total_auth_fails += 1
                if total_auth_fails >= MAX_TOTAL_AUTH_FAILS:
                    raise FetchError(
                        f"累计 {MAX_TOTAL_AUTH_FAILS} 次认证失败，放弃 {key}"
                    ) from e
                if attempt >= MAX_AUTH_RETRIES:
                    raise FetchError(
                        f"单页连续 {MAX_AUTH_RETRIES} 次认证失败"
                    ) from e
                wait = 2 ** (attempt + 1)
                print(
                    f"    401/认证失败（{e}），{wait}s 后重试"
                    f"（第 {attempt + 1}/{MAX_AUTH_RETRIES} 次，累计失败 {total_auth_fails}）"
                )
                time.sleep(wait)
                relogin_fn()

        data_list = result.get("data_list", [])
        all_data.extend(data_list)
        page += 1
        print(f"    第 {page} 页, 本页 {len(data_list)} 条, 累计 {len(all_data)} 条")

        if not result.get("has_more"):
            break
        next_key = result.get("next_key", "")
        if not next_key:
            break

        sleep_ms = random.uniform(0.1, 0.2)
        if page % 50 == 0:
            sleep_ms += 1.0
            print("    （每 50 页停顿 1s）")
        time.sleep(sleep_ms)

    return all_data


def login(username, password):
    """完整登录流程，返回 (cookies, ssecurity)。"""
    opener = urllib.request.build_opener()

    print("Step 1: serviceLogin...")
    res1 = service_login(opener)

    print("Step 2: serviceLoginAuth2...")
    res2 = service_login2(opener, res1, username, password)

    ssecurity = base64.b64decode(res2["ssecurity"])
    location = res2["location"]

    print("Step 3: serviceLogin3...")
    cookies = service_login3(location)

    print("登录成功")
    return cookies, ssecurity


def save_token(cookies, ssecurity, token_file):
    data = {
        "ssecurity": base64.b64encode(ssecurity).decode(),
        "cookies": cookies,
        "saved_at": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
    }
    with open(token_file, "w") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.chmod(token_file, 0o600)
    print(f"Token 已保存到 {token_file}")


def load_token(token_file):
    if not os.path.exists(token_file):
        return None
    with open(token_file) as f:
        data = json.load(f)
    saved_at_str = data.get("saved_at", "")
    try:
        saved_at = datetime.strptime(saved_at_str, "%Y-%m-%dT%H:%M:%S")
        age_days = (datetime.now() - saved_at).days
        if age_days >= TOKEN_MAX_AGE_DAYS:
            print(f"Token 已过期（{age_days} 天），将重新登录")
            return None
    except ValueError:
        print("Token 时间格式无效，将重新登录")
        return None

    ssecurity = base64.b64decode(data["ssecurity"])
    cookies_raw = data["cookies"]
    if isinstance(cookies_raw, dict):
        cookies = "; ".join(f"{k}={v}" for k, v in cookies_raw.items())
    else:
        cookies = cookies_raw
    print(f"从 {token_file} 加载 Token（保存于 {saved_at_str}）")
    return cookies, ssecurity


def do_login(username, password, token_file):
    if not username or not password:
        raise Exception("需要提供 MI_USERNAME / MI_PASSWORD 才能登录")
    cookies, ssecurity = login(username, password)
    save_token(cookies, ssecurity, token_file)
    return cookies, ssecurity


def load_dotenv(path=".env"):
    """轻量级 .env 加载器，仅支持 KEY=VALUE 行。"""
    if not os.path.exists(path):
        return
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            os.environ.setdefault(k, v)


def main():
    load_dotenv()

    parser = argparse.ArgumentParser(
        description="从小米运动拉取健康数据",
        epilog="登录被验证码拦截时，可手动创建 token 文件跳过登录。详见脚本顶部注释。",
    )
    parser.add_argument("--keys", default="steps,sleep,heart_rate",
                        help="数据类型，逗号分隔（steps/sleep/heart_rate）")
    parser.add_argument("--output-dir", default=os.environ.get("DATA_DIR", "./data"),
                        help="输出目录")
    parser.add_argument("--username", default=os.environ.get("MI_USERNAME"),
                        help="小米账号（默认读 MI_USERNAME）")
    parser.add_argument("--password", default=os.environ.get("MI_PASSWORD"),
                        help="小米密码（默认读 MI_PASSWORD）")
    parser.add_argument("--auth-token-file", default=DEFAULT_TOKEN_FILE,
                        help=f"Token 文件路径（默认 {DEFAULT_TOKEN_FILE}）")
    parser.add_argument("--days", type=int, default=0,
                        help="只拉取最近 N 天的数据（0=全量）")
    parser.add_argument("--force-login", action="store_true",
                        help="强制走登录流程，忽略已有 token")
    args = parser.parse_args()

    os.makedirs(args.output_dir, exist_ok=True)
    token_file = os.path.expanduser(args.auth_token_file)

    auth = None
    if not args.force_login:
        auth = load_token(token_file)

    if auth is None:
        if not args.username or not args.password:
            print("错误：需要 MI_USERNAME / MI_PASSWORD（环境变量或 .env）", file=sys.stderr)
            sys.exit(2)
        auth = do_login(args.username, args.password, token_file)

    cookies, ssecurity = auth
    keys = [k.strip() for k in args.keys.split(",")]

    start_ts = int(time.time()) - args.days * 86400 if args.days > 0 else 1
    if args.days > 0:
        print(f"只拉取最近 {args.days} 天的数据")

    auth_state = {"cookies": cookies, "ssecurity": ssecurity}

    def relogin_fn():
        print("  重新登录...")
        c, s = do_login(args.username, args.password, token_file)
        auth_state["cookies"] = c
        auth_state["ssecurity"] = s

    failed_keys = []
    for key in keys:
        print(f"\n拉取 {key} 数据...")
        try:
            data_list = fetch_data(auth_state, relogin_fn, key, start_ts=start_ts)
        except FetchError as e:
            print(f"  ❌ {key} 拉取失败（{e}），继续下一个数据类型")
            failed_keys.append(key)
            continue
        except Exception as e:
            print(f"  ❌ {key} 意外异常（{e}），继续下一个数据类型")
            failed_keys.append(key)
            continue

        print(f"  获取 {len(data_list)} 条记录")
        output_path = os.path.join(args.output_dir, f"mi_{key}.json")
        with open(output_path, "w") as f:
            json.dump(data_list, f, ensure_ascii=False)
        print(f"  保存到 {output_path}")

    if failed_keys:
        print(f"\n⚠️  以下数据类型拉取失败：{', '.join(failed_keys)}")
    print("\n完成！")


if __name__ == "__main__":
    main()
