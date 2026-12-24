import unittest
from unittest.mock import patch

from mcp_servers import web_mcp


class WebFetchTests(unittest.IsolatedAsyncioTestCase):
    async def test_fetch_mode_selection(self):
        page = "Intro. " * 1500 + "One. Two. Three. Rate card. Four. Five. Six. End."
        response = self.enterContext(patch("urllib.request.urlopen")).return_value
        response.read.return_value = page.encode()
        tag = f"web_content_{web_mcp._FETCH_NONCE}"
        terms = {"search_terms": "absent, RATE CARD"}
        passage = "One. Two. Three. Rate card. Four. Five. Six"
        for arguments, expected in (
            (terms, passage),
            ({**terms, "mode": "selective"}, passage),
            ({**terms, "mode": "truncated"}, page[:8000]),
            ({**terms, "mode": "full"}, page),
            ({}, page[:8000]),
            ({"search_terms": "absent"}, page[:8000]),
        ):
            with self.subTest(arguments=arguments):
                result = await web_mcp.call_tool(
                    "fetch", {"url": "https://example.org/", **arguments}
                )
                self.assertEqual(result[0].text, f"<{tag}>{expected}</{tag}>")
