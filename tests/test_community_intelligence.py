from __future__ import annotations

import threading
import time
from datetime import date
from unittest.mock import patch

from peakzig.core.search_service import SearchResponse, SearchResult, SearchService


class _CommunitySearchProvider:
    name = "fixture-search"
    is_available = True

    def __init__(self) -> None:
        self.queries: list[str] = []

    def search(self, query: str, max_results: int = 5, days: int = 7, **_kwargs) -> SearchResponse:
        self.queries.append(query)
        return SearchResponse(
            query=query,
            provider=self.name,
            results=[SearchResult(
                title="贵州茅台 600519 多空观点讨论",
                snippet="社区观点出现分歧，需结合价格与资金验证。",
                url="https://www.tgb.cn/a/123",
                source="tgb.cn",
                published_date=date.today().isoformat(),
            )],
        )


def test_a_share_comprehensive_search_adds_community_dimension_last() -> None:
    service = SearchService(
        searxng_public_instances_enabled=False,
        community_intelligence_enabled=True,
    )
    provider = _CommunitySearchProvider()
    service._providers = [provider]

    with patch("peakzig.core.search_service.time.sleep"):
        result = service.search_comprehensive_intel("600519", "贵州茅台", max_searches=7)

    assert "community_sentiment" in result
    assert "site:tgb.cn" in result["community_sentiment"].query
    assert "site:xueqiu.com" in result["community_sentiment"].query
    assert "财经社区观点" in service.format_intel_report(result, "贵州茅台")


def test_community_credentials_are_only_sent_to_matching_domain() -> None:
    service = SearchService(
        searxng_public_instances_enabled=False,
        xueqiu_token="secret-token",
        taoguba_cookie="sid=taoguba",
    )

    assert service._community_request_headers("https://xueqiu.com/123")["Cookie"] == "xq_a_token=secret-token"
    assert service._community_request_headers("https://www.tgb.cn/a/123")["Cookie"] == "sid=taoguba"
    assert service._community_request_headers("https://example.com/redirect") is None


def test_comprehensive_search_runs_dimensions_with_bounded_concurrency() -> None:
    class ConcurrentProvider(_CommunitySearchProvider):
        def __init__(self) -> None:
            super().__init__()
            self.active = 0
            self.max_active = 0
            self.lock = threading.Lock()

        def search(self, query: str, max_results: int = 5, days: int = 7, **kwargs) -> SearchResponse:
            with self.lock:
                self.active += 1
                self.max_active = max(self.max_active, self.active)
            try:
                time.sleep(0.03)
                return super().search(query, max_results=max_results, days=days, **kwargs)
            finally:
                with self.lock:
                    self.active -= 1

    service = SearchService(searxng_public_instances_enabled=False)
    provider = ConcurrentProvider()
    service._providers = [provider]

    result = service.search_comprehensive_intel("600519", "贵州茅台", max_searches=3)

    assert list(result) == ["latest_news", "market_analysis", "risk_check"]
    assert provider.max_active == 3
