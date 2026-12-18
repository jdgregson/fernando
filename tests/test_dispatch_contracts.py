import asyncio
import json
import sys
from pathlib import Path
from unittest.mock import patch

from mcp_servers import microsoft_mcp

with patch.object(
    sys, "path", [str(Path(__file__).resolve().parents[1] / "mcp_servers"), *sys.path]
):
    import desktop_mcp


def test_calendar_profiles_preserve_distinct_fields():
    event = {
        "organizer": {"emailAddress": {"address": "fixture@example.test"}},
        "bodyPreview": "a" * 300,
    }
    with patch.object(
        microsoft_mcp.microsoft365, "graph_request", return_value={"value": [event]}
    ) as graph:
        personal = asyncio.run(microsoft_mcp.call_tool("microsoft_calendar_list", {}))
        assert graph.call_args.args[1].startswith("/me/calendarView?")
        assert "attendees" in graph.call_args.args[1]
        shared = asyncio.run(
            microsoft_mcp.call_tool(
                "microsoft_calendar_shared_events", {"microsoft_calendar_id": "demo"}
            )
        )
        assert graph.call_args.args[1].startswith("/me/calendars/demo/calendarView?")
        assert "attendees" not in graph.call_args.args[1]
        graph.return_value = {"error": "fixture"}
        failure = asyncio.run(microsoft_mcp.call_tool("microsoft_calendar_list", {}))
    assert json.loads(failure[0].text) == {"error": "fixture"}
    primary = json.loads(personal[0].text)
    assert primary["count"] == 1
    assert primary["events"][0]["preview"] == "a" * 200
    assert "organizer" not in primary["events"][0]
    assert json.loads(shared[0].text) == {
        "events": [{**primary["events"][0], "organizer": "fixture@example.test"}]
    }


def test_desktop_click_variants():
    with patch.object(desktop_mcp, "exec_in_kasm", return_value="ok") as execute:
        for name, args, expected in [
            (
                "click_mouse",
                {"x": 0, "y": 2, "button": 2},
                ["mousemove", "0", "2", "click", "2"],
            ),
            ("right_click", {}, ["click", "3"]),
            ("double_click", {}, ["click", "--repeat", "2", "1"]),
        ]:
            response = asyncio.run(desktop_mcp.dispatch_tool(name, args))
            execute.assert_awaited_with(["xdotool", *expected], env={"DISPLAY": ":1"})
            assert response[0].text.endswith("\nok")


def test_unknown_tool_responses():
    assert (
        asyncio.run(desktop_mcp.dispatch_tool("unknown", {}))[0].text
        == "Unknown tool: unknown"
    )
    assert json.loads(asyncio.run(microsoft_mcp.call_tool("unknown", {}))[0].text) == {
        "error": "Unknown tool: unknown"
    }
