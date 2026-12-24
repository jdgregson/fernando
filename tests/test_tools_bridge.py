import unittest
from unittest.mock import patch

from mcp_servers import tools_bridge


class BridgeOutput(unittest.IsolatedAsyncioTestCase):
    def test_json_tokens(self):
        tokens = r'{"x":1.230000000000000000001,"x":-0,"y":1e+501,"z":" a  \" b\n\\ "}'
        self.assertEqual(
            tools_bridge._compact_text(f" \n[ {tokens} , true ]"), f"[{tokens},true]"
        )
        self.assertEqual(
            tools_bridge._compact_text(r'[ "\u00e9", "\ud800" ]'), '["é","\\ud800"]'
        )

    def test_other_text(self):
        for text in [
            "",
            "[ OK ]",
            " { invalid",
            "[ 1 ] trailing",
            "[ NaN ]",
            ' "  text " ',
            "[ 1 ]\n[ 2 ]",
        ]:
            self.assertEqual(tools_bridge._compact_text(text), text)

    @patch.object(tools_bridge, "request_service")
    async def test_backend_content(self, request):
        request.return_value = {
            "isError": True,
            "structuredContent": {"detail": "  value "},
            "content": [
                {"type": "text", "text": '{ "message": "a  b" }'},
                {"type": "text", "text": "  raw\n"},
                {"type": "image", "mimeType": "image/png", "data": "AQ=="},
            ],
        }
        result = await tools_bridge.call_tool(
            "call_tool", {"name": "external.probe", "arguments": {}}
        )
        self.assertTrue(result.isError)
        self.assertEqual(
            result.structuredContent, request.return_value["structuredContent"]
        )
        self.assertEqual(result.content[0].text, '{"message":"a  b"}')
        self.assertEqual(result.content[1].text, "  raw\n")
        self.assertEqual(result.content[2].data, "AQ==")
