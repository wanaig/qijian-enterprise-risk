"""Per-origin pacing, cooldowns and a bounded, short-lived public search cache."""

from collections import OrderedDict, deque
from contextvars import ContextVar
from email.utils import parsedate_to_datetime
from threading import Lock
from time import monotonic, sleep, time
from urllib.parse import urlsplit

import requests

deadline = ContextVar("source_deadline", default=None)


def within_budget(end, fn, *args):
    token = deadline.set(end)
    try:
        if monotonic() >= end:
            raise Pause("本轮时间上限")
        return fn(*args)
    finally:
        deadline.reset(token)


class Pause(ValueError):
    pass


def retry_after(value):
    try:
        return max(60, int(value))
    except (TypeError, ValueError):
        try:
            return max(60, parsedate_to_datetime(value).timestamp() - time())
        except (ValueError, TypeError, OverflowError, AttributeError):
            return 600


class Provider:
    def __init__(self, spacing, budget):
        self.lock = Lock()
        self.spacing = spacing
        self.budget = budget
        self.until = 0
        self.reason = ""
        self.sent = deque()
        self.last_secondary = None
        self.cache = OrderedDict()
        self.size = 0

    def run(self, key, fetch, blocked):
        end = deadline.get()
        timeout = -1 if end is None else min(2, max(0, end - monotonic()))
        if not self.lock.acquire(timeout=timeout):
            raise Pause("来源繁忙，等待超时")
        try:
            now = monotonic()
            if end is not None and now >= end:
                raise Pause("本轮时间上限")
            for k, (expires, data) in list(self.cache.items()):
                if expires <= now:
                    self.size -= len(data)
                    del self.cache[k]
            if key in self.cache:
                return self.cache[key][1]
            if now < self.until:
                raise Pause(self.reason)
            while self.sent and now - self.sent[0] >= 60:
                self.sent.popleft()
            # Keep capacity for subsequent companies even during multi-round discovery.
            secondary = False
            if (
                isinstance(key, tuple)
                and len(key) == 2
                and key[0]
                in ("https://search.yahoo.co.jp/search", "https://www.so.com/s")
            ):
                params = dict(key[1])
                query = (params.get("p") or params.get("q") or "").strip()
                secondary = " " in query or "site:" in query.lower()
            if (
                secondary
                and self.last_secondary is not None
                and now - self.last_secondary < 60
            ):
                raise Pause("保留企业全称检索额度")
            if len(self.sent) >= self.budget:
                raise Pause("达到每分钟请求上限")
            if self.sent:
                delay = self.spacing - (now - self.sent[-1])
                if delay > 2 and (secondary or self.spacing > 5):
                    raise Pause("请求间隔保护")
                if end is not None and now + delay >= end:
                    raise Pause("本轮时间上限")
                if delay > 0:
                    sleep(delay)
            self.sent.append(monotonic())
            if secondary:
                self.last_secondary = self.sent[-1]
            try:
                data = fetch()
            except requests.HTTPError as err:
                if err.response is not None and err.response.status_code in (429, 503):
                    self.until = monotonic() + retry_after(
                        err.response.headers.get("Retry-After")
                    )
                    self.reason = f"HTTP {err.response.status_code} 暂停请求"
                raise
            except blocked:
                self.until = monotonic() + 900
                self.reason = "验证后暂停"
                raise
            if data and len(data) < 3_000_000:
                while self.cache and (
                    len(self.cache) >= 80 or self.size + len(data) > 9_000_000
                ):
                    self.size -= len(self.cache.popitem(last=False)[1][1])
                self.cache[key] = (monotonic() + 480, data)
                self.size += len(data)
            return data
        finally:
            self.lock.release()


providers = {
    "m.baidu.com": Provider(2, 8),
    "m.so.com": Provider(1.85, 18),
    "www.so.com": Provider(5, 4),
    "news.google.com": Provider(8, 4),
    "www.sogou.com": Provider(4, 3),
    "search.yahoo.co.jp": Provider(4, 3),
    "search.naver.com": Provider(1.88, 30),
    "cn.bing.com": Provider(0.55, 44),
    "news.so.com": Provider(1.6, 24),
    "so.toutiao.com": Provider(2.5, 6),
}


def guarded(url, params, fetch, blocked):
    provider = providers.get(urlsplit(url).hostname)
    if not provider:
        return fetch()
    key = (url, tuple(sorted((str(k), str(v)) for k, v in (params or {}).items())))
    return provider.run(key, fetch, blocked)
