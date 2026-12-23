import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from flask import Flask

from src.routes import web
from src.services import metrics


class MetricsTests(unittest.TestCase):
    def test_quota_records_only_changes_by_account_and_window(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(metrics.quota_history, "DATABASE", Path(folder) / "quota"),
        ):

            def record(profile, ts, values):
                metrics.quota_history.record(
                    profile,
                    {
                        "fetched_at": ts,
                        "email": None,
                        "plan_type": "team",
                        "windows": [
                            {"label": k, "used_percent": v, "reset_at": ts + 100}
                            for k, v in values.items()
                        ],
                    },
                )

            record("a", 1, {"5h": 0, "7d": 10})
            record("a", 2, {"7d": 10, "5h": 0})
            record("b", 3, {"7d": 10})
            record("a", 4, {"7d": 10, "5h": 1})
            record("a", 3, {"7d": 99})
            record("a", 5, {"5h": 0, "7d": 11})
            record("a", 4, {"7d": 10})
            record("a", 6, {"7d": 0})
            with metrics.readonly(metrics.quota_history.DATABASE) as db:
                self.assertEqual(
                    db.execute(
                        "SELECT previous_confirmed_at,last_confirmed_at FROM quota_history WHERE profile_id='a' AND label='7d' ORDER BY fetched_at"
                    ).fetchall(),
                    [(None, 4), (4, 5), (5, 6)],
                )
                self.assertEqual(
                    db.execute(
                        "SELECT profile_id,label,fetched_at,used_percent FROM quota_history ORDER BY profile_id,label,fetched_at"
                    ).fetchall(),
                    [
                        ("a", "5h", 1, 0),
                        ("a", "5h", 4, 1),
                        ("a", "5h", 5, 0),
                        ("a", "7d", 1, 10),
                        ("a", "7d", 5, 11),
                        ("a", "7d", 6, 0),
                        ("b", "7d", 3, 10),
                    ],
                )

    def test_weekly_points_require_complete_intervals_in_the_same_cycle(self):
        readings = [
            ("a", 1, "7d", 20, 30),
            ("a", 2, "7d", 21, 31),
            ("a", 3, "7d", 21, 30),
            ("a", 4, "7d", 24, 30),
            ("a", 5, "7d", 25, 30),
            ("a", 6, "7d", 26, 30),
            ("a", 31, "7d", 27, 100),
            ("a", 32, "7d", 28, 100),
            ("a", 33, "7d", 29, 100),
            ("a", 34, "7d", 1, 100),
            ("a", 35, "7d", 2, 100),
            ("b", 40, "7d", 30, 100),
            ("b", 41, "7d", 31, 100),
        ]
        samples = {
            "a": [
                (1900, {"total": 900}),
                (2200, {"total": 40, "cached": 10}),
                (4000, {"total": 50, "cached": 30}),
                (4500, {"requests": 1}),
                (4600, {"total": 22}),
                (6000, {"total": 7}),
                (30000, {"total": 20}),
                (32500, {"total": 20}),
                (34500, {"total": 100}),
            ]
        }
        rows = list(metrics.weekly_efficiency(readings, samples))
        self.assertEqual(
            [(t, v["totalPerPoint"]) for t, _, v in rows],
            [(4000, [90, 3]), (6000, [7, 1]), (33000, [20, 1])],
        )
        self.assertEqual(rows[0][2]["cachedPerPoint"], [40, 3])
        self.assertNotIn("reasoningPerPoint", rows[0][2])

    def test_history_uses_complete_messages_and_unique_tools(self):
        def update(kind, **kwargs):
            return {"ts": 5, "params": {"update": {"sessionUpdate": kind, **kwargs}}}

        chunk = update("agent_message_chunk", messageId="m", content={"text": "é"})
        call = update("tool_call", toolCallId="a", name="fernando-tools_call_tool")
        events = [
            {"ts": 3, "type": "user_prompt", "text": "private"},
            chunk,
            chunk,
            call,
            call,
            update(
                "tool_call_update",
                toolCallId="a",
                rawInput={"name": "system.run_steps"},
            ),
            update("tool_call_update", toolCallId="a", status="failed"),
        ]
        rows = list(metrics.history_rows(events))
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[1][2], "system.run_steps")
        self.assertEqual(rows[1][3]["failures"], 1)
        self.assertEqual(rows[2][3], {"received": 1, "replyChars": 2, "replyBytes": 4})
        self.assertNotIn("private", str(rows))

    def test_only_first_request_is_matched_to_prediction(self):
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute(
                "CREATE TABLE session_message(session_id, id, time_created, type, data)"
            )
            db.execute("INSERT INTO session_message VALUES ('s',1,1000,'user','{}')")
            for i in (2, 3):
                data = {
                    "time": {"completed": i * 1000 + 1},
                    "tokens": {
                        "input": 30,
                        "output": 5,
                        "reasoning": 2,
                        "cache": {"read": 100, "write": 10},
                    },
                }
                db.execute(
                    "INSERT INTO session_message VALUES ('s',?,?,'assistant',?)",
                    (i, i * 1000, json.dumps(data)),
                )
            rows = list(
                metrics.opencode_rows(
                    db,
                    "s",
                    [
                        {
                            "ts": 1,
                            "type": "user_prompt",
                            "cache_forecast": {"predicted": 0},
                        }
                    ],
                )
            )
        self.assertEqual(rows[0][3]["predicted"], 0)
        self.assertEqual(rows[0][3]["observed"], 100)
        self.assertEqual(rows[0][3]["total"], 147)
        self.assertNotIn("observed", rows[1][3])

    def test_inference_backfill_and_compaction_refresh(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(metrics.quota_history, "DATABASE", Path(folder) / "quota"),
            patch.object(metrics, "DATABASE", Path(folder) / "metrics"),
            patch.object(metrics, "sessions", return_value={}),
            patch.object(
                metrics.provider_profiles,
                "registry",
                return_value={"profiles": [{"id": "p", "backend": "opencode"}]},
            ),
            patch.object(
                metrics.provider_profiles,
                "environment",
                return_value={"OPENCODE_DB": str(Path(folder) / "provider")},
            ),
            closing(sqlite3.connect(Path(folder) / "provider")) as db,
        ):
            db.executescript("""
                CREATE TABLE session_v2(id, fork_session_id, time_created);
                INSERT INTO session_v2 VALUES ('s',NULL,1),('f','s',500);
                CREATE TABLE session_message(session_id,id,time_created,time_updated,type,data);
            """)

            def insert(session, ts, response, fresh, kind="assistant"):
                data = {
                    "model": {"providerID": "openai", "id": "model", "variant": "low"},
                    "native": {"responseId": response, "serviceTier": "default"},
                    "tokens": {
                        "cache": {"read": 10, "write": 0},
                        "input": fresh,
                        "output": 3,
                        "reasoning": 1,
                    },
                    "time": {"completed": ts + 1},
                }
                if kind == "compaction":
                    data.update(status="completed", reason="auto")
                db.execute(
                    "INSERT INTO session_message VALUES (?,?,?,?,?,?)",
                    (session, str(ts), ts, ts + 1, kind, json.dumps(data)),
                )
                db.commit()

            insert("s", 100, "first", 90)
            insert("s", 200, None, 50, "compaction")
            insert("f", 110, None, 90)
            metrics.collect()
            insert("s", 300, "next", 20)
            insert("f", 600, "next", 20)
            metrics.collect()
            metrics.collect()
            with metrics.readonly(metrics.DATABASE) as index:
                self.assertEqual(
                    index.execute("SELECT count(*) FROM inference_requests").fetchone(),
                    (3,),
                )
                self.assertEqual(
                    index.execute("""SELECT effort,service_tier,compaction,usage->>'$.beforeCompaction',
                    usage->>'$.afterCompaction',usage->>'$.compactionTotal' FROM inference_requests WHERE kind='compaction'""").fetchone(),
                    ("low", "default", "auto", 100, 30, 64),
                )
            result = metrics.query(0, 1000)
            self.assertEqual(result["dimensions"][0]["effort"], "low")
            self.assertNotIn("_request", str(result))

    def test_refresh_retains_archived_metrics_without_recounting(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(metrics.chat_history, "ROOT", Path(folder)),
            patch.object(metrics.chat_history, "HISTORY_DIR", Path(folder)),
            patch.object(metrics.quota_history, "DATABASE", Path(folder) / "quota"),
            patch.object(metrics, "DATABASE", Path(folder) / "metrics"),
            patch.object(
                metrics.provider_profiles, "registry", return_value={"profiles": []}
            ),
            patch.object(
                metrics, "sessions", return_value={"12345678": {"archived_at": 10}}
            ) as sessions,
        ):
            path = Path(folder) / "12345678.jsonl"
            path.write_text('{"type":"user_prompt","ts":2,"text":"private"}\n')
            metrics.collect()
            metrics.collect()
            path.unlink()
            sessions.return_value = {}
            metrics.collect()
            result = metrics.query(2000, 10000)
            self.assertEqual(len(result["samples"]), 1)
            self.assertNotIn("private", str(result))

    def test_read_requires_authentication_and_valid_range(self):
        app = Flask(__name__)
        app.register_blueprint(web.bp)
        client = app.test_client()
        with (
            patch.object(web, "_startup_key", return_value="test"),
            patch.object(metrics, "query", return_value={}) as query,
        ):
            headers = {"X-API-Key": "test"}
            self.assertEqual(client.get("/api/metrics?start=1&end=2").status_code, 401)
            self.assertEqual(
                client.get("/api/metrics?start=2&end=1", headers=headers).status_code,
                400,
            )
            query.assert_not_called()
            self.assertEqual(
                client.get("/api/metrics?start=1&end=2", headers=headers).status_code,
                200,
            )
            query.assert_called_once_with(1, 2)
