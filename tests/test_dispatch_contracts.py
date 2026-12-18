import asyncio
from unittest.mock import patch

from mcp_servers import desktop_mcp
from src.services import microsoft365


def test_calendar_profiles_preserve_distinct_fields():
    event = {
        "organizer": {"emailAddress": {"address": "fixture@example.test"}},
        "bodyPreview": "a" * 300,
    }
    with patch.object(
        microsoft365, "graph_request", return_value={"value": [event]}
    ) as graph:
        primary = microsoft365._execute("microsoft_calendar_list", {})
        assert graph.call_args.args[1].startswith("/me/calendarView?")
        assert "attendees" in graph.call_args.args[1]
        shared = microsoft365._execute(
            "microsoft_calendar_shared_events", {"microsoft_calendar_id": "demo"}
        )
        assert graph.call_args.args[1].startswith("/me/calendars/demo/calendarView?")
        assert "attendees" not in graph.call_args.args[1]
        graph.return_value = {"error": "fixture"}
        failure = microsoft365._execute("microsoft_calendar_list", {})
    assert failure == {"error": "fixture"}
    assert primary["count"] == 1
    assert primary["events"][0]["preview"] == "a" * 200
    assert "organizer" not in primary["events"][0]
    assert shared == {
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
    assert microsoft365._execute("unknown", {}) == {"error": "Unknown tool: unknown"}
