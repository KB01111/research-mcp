"""Offline coverage for optional X search and fan-out limits."""
import os
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

import httpx

from mcp_server.adapters.x_twitter import XTwitterAdapter
from mcp_server.tools import search


class XSearchTests(IsolatedAsyncioTestCase):
    def setUp(self):
        with patch.dict(os.environ, {"SORSA_API_KEY": "test-key"}):
            self.adapter = XTwitterAdapter()
        self.adapter.key = "legacy-key"
        self.client = AsyncMock()
        self.response = Mock()
        self.client.post.return_value = self.response
        factory = self.enterContext(patch.object(httpx, "AsyncClient"))
        factory.return_value.__aenter__ = AsyncMock(return_value=self.client)
        factory.return_value.__aexit__ = AsyncMock(return_value=False)

    async def test_one_page_and_local_limit(self):
        post = {"id": "123", "full_text": "Launch", "user": {"username": "space"}}
        self.response.json.return_value = {"tweets": [post, post], "next_cursor": "more"}
        item, = await self.adapter.search("moon", 1)
        self.assertEqual(item.url, "https://x.com/i/status/123")
        self.assertEqual(item.metadata["author"], "space")
        self.assertEqual(item.content, "Launch")
        self.client.post.assert_awaited_once_with(
            "https://api.sorsa.io/v3/search-tweets",
            headers={"ApiKey": "test-key"},
            json={"query": "moon", "order": "popular"},
            follow_redirects=False,
        )
        self.client.get.assert_not_called()

    async def test_malformed_page_and_author(self):
        for payload in (None, {"tweets": 5}, {"data": {"tweets": "oops"}}):
            self.response.json.return_value = payload
            self.assertEqual(await self.adapter.search("moon"), [])
        self.response.json.return_value = {
            "tweets": [None, {"id": "9", "text": []}, {"id": "17", "user": "bad", "full_text": "OK"}]
        }
        results = await self.adapter.search("moon")
        self.assertEqual(results[-1].content, "OK")
        self.assertIsNone(results[-1].metadata["author"])

    async def test_timeout_warns_without_retry(self):
        self.client.post.side_effect = httpx.ReadTimeout("timeout")
        with self.assertLogs("mcp_server.adapters.x_twitter", level="WARNING") as logs:
            self.assertEqual(await self.adapter.search("moon"), [])
        self.assertIn("may have been billed", logs.output[0])
        self.client.post.assert_awaited_once()
        self.client.get.assert_not_called()

    async def test_legacy_credentials(self):
        self.adapter.sorsa_key = ""
        self.client.get.return_value = self.response
        self.response.json.return_value = {"tweets": [{"url": "https://example.org", "text": "old"}]}
        item, = await self.adapter.search("moon")
        self.assertEqual(item.content, "old")
        self.assertEqual(self.client.get.call_args.kwargs["headers"], {"x-api-key": "legacy-key"})
        self.client.post.assert_not_called()

    async def test_zero_and_default_limits(self):
        adapter = AsyncMock()
        adapter.search.return_value = []
        factory = Mock(return_value=adapter)
        with patch.dict(search.ADAPTERS, {"x": factory}):
            for limit in (0, -1):
                self.assertEqual(await search.fan_out("moon", ["x"], limit), [])
            factory.assert_not_called()
            await search.fan_out("moon", ["x"])
            adapter.search.assert_awaited_once_with("moon", search.settings.max_results_per_source)
