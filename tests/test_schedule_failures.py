import subprocess
from unittest.mock import patch

import pytest

from src.services import automation, subagent_core as core


def test_failed_schedule_is_not_saved_and_retry_succeeds(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "SUBAGENT_DIR", str(tmp_path))
    monkeypatch.setattr(automation, "RULES_FILE", str(tmp_path / "rules.json"))
    rule = {
        "name": "fixture",
        "trigger": {"type": "schedule", "at": "now + 1 hour"},
        "task": "fixture",
    }

    def script_for(workspace, *args, **kwargs):
        return str(tmp_path / workspace / "spawn.sh")

    rule["name"] = "space here"
    with (
        patch.object(automation, "write_spawn_script", side_effect=script_for),
        patch.object(core.subprocess, "run") as run,
    ):
        run.side_effect = subprocess.CalledProcessError(
            1, ["at"], stderr="private input"
        )
        result, error = automation.create_rule(rule)
        assert result is None and "schedule" in error and "private input" not in error
        assert not automation._load_rules()
        assert core.list_subagents()[0]["status"]["status"] == "failed"
        run.side_effect = None
        result, error = automation.create_rule(rule)
        assert error is None and result["execution"]["scheduled_at"] == "now + 1 hour"
        assert len(automation._load_rules()) == 1
        script = tmp_path / result["execution"]["task_id"] / "spawn.sh"
        assert run.call_args.kwargs["input"] == f"'{script}'\n"


def test_at_job_removal_follows_process_status():
    with patch.object(core.subprocess, "run") as run:
        run.return_value.returncode = 1
        assert core.remove_at_job("44") == {"job_id": "44", "removed": False}
        run.return_value.returncode = 0
        assert core.remove_at_job("44") == {"job_id": "44", "removed": True}


def test_subagent_delete_does_not_report_failed_removal(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "SUBAGENT_DIR", str(tmp_path))
    (tmp_path / "demo").mkdir()
    with (
        patch.object(core, "remove_cron_job"),
        patch.object(
            core.subprocess, "run", side_effect=subprocess.CalledProcessError(1, ["rm"])
        ),
    ):
        with pytest.raises(subprocess.CalledProcessError):
            core.delete_subagent("demo")
