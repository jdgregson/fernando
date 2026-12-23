import json
import unittest
from unittest.mock import patch

from mcp_servers import desktop_mcp as desktop


class BrowserOpenTests(unittest.IsolatedAsyncioTestCase):
    async def test_cold_start_waits_for_cdp_and_tracks_redirected_target(self):
        page = {"type": "page", "id": "new", "webSocketDebuggerUrl": "ws://test"}
        document = {
            "url": "https://example.org/final",
            "state": "complete",
            "title": "Test",
        }
        with (
            patch.object(desktop, "launch_application") as launch,
            patch.object(
                desktop,
                "chrome_json",
                side_effect=[
                    None,
                    None,
                    {"Browser": "Chrome"},
                    page,
                    [{"type": "page", "id": "other"}, page],
                ],
            ),
            patch.object(
                desktop,
                "cdp_send",
                side_effect=[
                    {"result": {"frameId": "new"}},
                    {"result": {"result": {"value": document}}},
                ],
            ) as cdp,
        ):
            output = await desktop.dispatch_tool(
                "browser_open", {"url": "https://example.org/"}
            )
        launch.assert_awaited_once_with("/usr/bin/google-chrome")
        self.assertEqual(
            cdp.await_args_list[0].args,
            ("ws://test", "Page.navigate", {"url": "https://example.org/"}),
        )
        self.assertEqual(
            json.loads(output[0].text), {**document, "target_id": "new", "tab_index": 1}
        )

    async def test_warm_navigation_error_is_not_success(self):
        with (
            patch.object(desktop, "launch_application") as launch,
            patch.object(
                desktop,
                "chrome_json",
                side_effect=[{}, {"webSocketDebuggerUrl": "ws://test"}],
            ),
            patch.object(
                desktop,
                "cdp_send",
                return_value={"result": {"errorText": "net::ERR_FAILED"}},
            ),
            self.assertRaisesRegex(RuntimeError, "net::ERR_FAILED"),
        ):
            await desktop.open_chrome("https://example.org/")
        launch.assert_not_awaited()

    async def test_reject_non_web_url_before_launch(self):
        with (
            patch.object(desktop, "chrome_json") as chrome,
            self.assertRaises(ValueError),
        ):
            await desktop.open_chrome("javascript:alert(1)")
        chrome.assert_not_awaited()

    async def test_open_application_only_launches_the_wrapper(self):
        with (
            patch.object(
                desktop, "launch_application", return_value="Launcher exited 0"
            ) as launch,
            patch.object(desktop, "chrome_json") as chrome,
            patch.object(desktop, "cdp_send") as cdp,
        ):
            for name in desktop.CHROME_NAMES:
                output = await desktop.dispatch_tool("open_application", {"app": name})
                launch.assert_awaited_once_with("/usr/bin/google-chrome")
                self.assertIn("Launcher exited 0", output[0].text)
                launch.reset_mock()
            chrome.assert_not_awaited()
            cdp.assert_not_awaited()
