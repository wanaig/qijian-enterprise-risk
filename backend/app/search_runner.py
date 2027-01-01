"""Run the existing public-source adapters behind the modern job boundary."""

import sys
from pathlib import Path

from .config import get_settings

LEGACY = Path(get_settings().legacy_path).resolve()
if str(LEGACY) not in sys.path:
    sys.path.insert(0, str(LEGACY))

import detail_sources  # noqa: E402
import inspection  # noqa: E402
import module_data  # noqa: E402
import public_posts  # noqa: E402
import regional_lists  # noqa: E402
import research  # noqa: E402
import social_search  # noqa: E402
import wide_search  # noqa: E402


def run_full_search(name: str, alias: str = "", fresh: bool = True) -> dict:
    """Execute a fresh report without exposing the old Flask request context."""
    normalized = research.check_name(name)
    names = social_search.user_names(alias)
    resolved = research.discover(normalized)
    if "choices" in resolved:
        raise ValueError("查询名称对应多个企业，请使用完整企业名称。")

    stock = resolved.get("stock", {})
    subject = stock.get("name", resolved.get("name", normalized))
    regional = research.pool.submit(regional_lists.query, subject) if fresh else None
    details = research.pool.submit(detail_sources.gather, subject) if fresh else None
    report = inspection.inspect(subject, stock, names[0] if names else "")
    report["requestedAlias"] = "、".join(names)
    report["freshOnly"] = fresh
    report["priorFormerNames"] = []
    supplemental = (
        research.pool.submit(module_data.supplements, subject) if fresh else None
    )
    report["platformIndex"] = inspection.platform_index(report)
    wide_future = research.pool.submit(wide_search.inspect, dict(report))
    report["publicPosts"] = public_posts.inspect(dict(report))
    report["wideSearch"] = wide_future.result()

    if supplemental:
        extras = supplemental.result()
        notice = regional.result()
        if notice:
            label, matches, status = notice
            report.setdefault("audit", []).append(
                {
                    "label": label,
                    "status": status,
                    "count": len(matches),
                    "ok": status.startswith("已核对"),
                }
            )
            report["officialListings"] = matches
        module_data.build(
            report,
            extras,
            details.result()
            if subject == report["name"]
            else detail_sources.gather(report["name"]),
        )
        module_data.finalize(report)
    return report
