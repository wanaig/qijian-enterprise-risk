"""Optional authenticated, stateless relay for OpenAI-compatible providers."""

import http.client
import ipaddress
import json
import math
import re
import socket
import ssl
from urllib.parse import urlsplit


class ProviderError(Exception):
    pass


def target(base):
    if (
        not isinstance(base, str)
        or not 1 <= len(base) <= 650
        or re.search(r"[\s\\?#@]", base)
    ):
        raise ValueError("请填写不含密钥和参数的 HTTPS 接口地址。")
    u = urlsplit(base)
    host = u.hostname or ""
    if (
        u.scheme != "https"
        or u.port not in (None, 443)
        or not re.fullmatch(r"[a-z0-9.-]+", host)
        or "." not in host
    ):
        raise ValueError(
            "服务器转发只支持公网 HTTPS 标准端口。访问本机模型请选浏览器直连。"
        )
    if not re.fullmatch(r"[/a-zA-Z0-9_.~-]*", u.path) or ".." in u.path.split("/"):
        raise ValueError("请检查接口地址中的路径。")
    addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    if not addresses:
        raise ProviderError("无法解析模型服务地址。")
    for item in addresses:
        ip = ipaddress.ip_address(item[4][0])
        if (
            not ip.is_global
            or ip.is_multicast
            or getattr(ip, "ipv4_mapped", None)
            or getattr(ip, "sixtofour", None)
            or getattr(ip, "teredo", None)
        ):
            raise ValueError("转发不能访问内部网络，请使用公网接口或浏览器直连。")
    return host, u.path.rstrip("/"), addresses[0]


def prepare(payload):
    operation = payload.get("operation")
    if operation not in ("models", "chat"):
        raise ValueError("不支持该请求类型。")
    key = payload.get("key", "")
    if not isinstance(key, str) or not re.fullmatch(r"[!-~]{0,4096}", key):
        raise ValueError("API Key 格式无效。")
    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    if operation == "models":
        return "GET", "/models", None, headers
    data = payload.get("body")
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("model"), str)
        or not 1 <= len(data["model"]) <= 240
    ):
        raise ValueError("请填写模型名称。")
    messages = data.get("messages")
    if (
        not isinstance(messages, list)
        or not 1 <= len(messages) <= 2
        or not all(
            isinstance(m, dict)
            and set(m) == {"role", "content"}
            and m["role"] in ("system", "user")
            and isinstance(m["content"], str)
            and 0 < len(m["content"]) <= 32000
            for m in messages
        )
    ):
        raise ValueError("模型消息无效。")
    clean = dict(model=data["model"], messages=messages, stream=False)
    if data.get("enable_search") is True:
        if not re.fullmatch(
            r"https://(?:dashscope(?:-intl|-us)?\.aliyuncs\.com|[a-z0-9-]+\.[a-z0-9-]+\.maas\.aliyuncs\.com)/compatible-mode/v1",
            str(payload.get("base")),
        ) or not data["model"].lower().startswith("qwen"):
            raise ValueError("原生联网仅支持百炼千问兼容接口。")
        clean.update(enable_search=True, search_options={"forced_search": True})
    if "temperature" in data:
        temp = data["temperature"]
        if (
            type(temp) not in (float, int)
            or not 0 <= temp <= 2
            or not math.isfinite(temp)
        ):
            raise ValueError("温度范围为 0 到 2。")
        clean["temperature"] = temp
    return (
        "POST",
        "/chat/completions",
        json.dumps(clean, ensure_ascii=False).encode(),
        headers,
    )


def relay(payload):
    method, suffix, body, headers = prepare(payload)
    try:
        host, path, addr = target(payload.get("base"))
        # Pin the validated IP. Keep the original hostname for TLS verification and Host.
        context = ssl.create_default_context()
        conn = http.client.HTTPSConnection(host, timeout=60, context=context)
        try:
            with socket.socket(*addr[:3]) as raw:
                raw.settimeout(10)
                raw.connect(addr[4])
                conn.sock = context.wrap_socket(raw, server_hostname=host)
                conn.sock.settimeout(60)
                conn.request(method, path + suffix, body, headers)
                resp = conn.getresponse()
                if resp.status != 200:
                    return {"status": resp.status}
                rawdata = resp.read(2_000_001)
                if len(rawdata) > 2_000_000:
                    raise ProviderError("服务返回的内容过大。")
                parsed = json.loads(rawdata)
                if not isinstance(parsed, dict):
                    raise ProviderError("接口返回格式不兼容。")
                return {
                    "status": 200,
                    "result": {"data": parsed.get("data")}
                    if method == "GET"
                    else {"choices": parsed.get("choices")},
                }
        finally:
            conn.close()
    except (json.JSONDecodeError, UnicodeError) as exc:
        raise ProviderError("服务返回的不是有效 JSON，请检查接口地址。") from exc
    except (OSError, http.client.HTTPException) as exc:
        raise ProviderError("服务器无法连接该接口，请检查地址、证书和网络。") from exc
