"""Run the existing public-source adapters behind the modern job boundary."""

import sys
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from time import monotonic
from pathlib import Path

from .config import get_settings

LEGACY = Path(get_settings().legacy_path).resolve()
if str(LEGACY) not in sys.path:
    sys.path.insert(0, str(LEGACY))

import detail_sources  # noqa: E402
import inspection  # noqa: E402
import module_data  # noqa: E402
import open_records  # noqa: E402
import public_posts  # noqa: E402
import regional_lists  # noqa: E402
import research  # noqa: E402
import search_limits  # noqa: E402
import social_search  # noqa: E402
import wide_search  # noqa: E402


def reset_sources():
    for provider in [*search_limits.providers.values(), *public_posts.LIMITS.values(),
                     *wide_search.GATES.values()]:
        with provider.lock:
            provider.cache.clear()
            provider.size = 0
    open_records._recent.clear()
    with research._lock:
        research._catalog = (0, [])


def run_full_search(name, alias="", fresh=True, literal=False, publish=None):
    normalized = research.check_name(name)
    names = social_search.user_names(alias)
    if fresh:
        reset_sources()
    resolved = research.discover(normalized) if not literal else {"name": normalized}
    if "choices" in resolved:
        return resolved
    stock = resolved.get("stock", {})
    subject = stock.get("name", resolved.get("name", normalized))
    meta = dict(requestedAlias="、".join(names), freshOnly=fresh, priorFormerNames=[])
    last = 0.0

    def preview(done, total, profile, hits):
        nonlocal last
        if not publish or monotonic() - last < 0.45:
            return
        items = research.classify(hits, subject, names[0] if names else "")
        if not items and not profile.get("fields") and done < total / 2:
            return
        last = monotonic()
        publish(10 + int(done / total * 30), dict(
            name=subject, profile=profile, items=items, checked=done, total=total,
        ))

    # Keep orchestration separate from the shared pool used by individual sources.
    with ThreadPoolExecutor(max_workers=5) as pool:
        regional = pool.submit(regional_lists.query, subject)
        details = pool.submit(detail_sources.gather, subject)
        extra = pool.submit(module_data.supplements, subject)
        parallel = {}

        def collected(core):
            core.update(meta)
            if publish:
                publish(42, core)
            snapshot = deepcopy(core)
            parallel["wide"] = pool.submit(wide_search.inspect, snapshot)
            parallel["index"] = pool.submit(inspection.platform_index, snapshot)

            def read_posts():
                return public_posts.inspect(dict(snapshot, platformIndex=parallel["index"].result()))

            parallel["posts"] = pool.submit(read_posts)

        report = inspection.inspect(subject, stock, names[0] if names else "",
                                    preview=preview, collected=collected)
        if publish:
            publish(65, report)

        def result(future, label, default):
            try:
                return future.result()
            except inspection.ERRORS:
                report["audit"].append(dict(label=label, status="读取失败", count=0, ok=False))
                return default

        report["platformIndex"] = result(parallel["index"], "平台索引", {})
        idx = report["platformIndex"]
        if idx:
            idx["feedback"], idx["extra"] = inspection.feedback_summary(
                report, idx["items"], idx["extra"])
        report["wideSearch"] = result(parallel["wide"], "全网检索", {"items": []})
        if publish:
            publish(85, report)
        report["publicPosts"] = result(parallel["posts"], "公开正文", {})
        notice = result(regional, "地方公示", None)
        if notice:
            label, matches, status = notice
            report["audit"].append(dict(label=label, status=status, count=len(matches),
                                        ok=status.startswith("已核对")))
            report["officialListings"] = matches
        module_data.build(report, result(extra, "公开资料", []),
                          result(details, "公开明细", []) if subject == report["name"]
                          else detail_sources.gather(report["name"]))
    module_data.finalize(report)
    report["searchAliases"] = social_search.candidates(report)
    return report
