import os
import subprocess
import time
from pathlib import Path

import pytest
from src.services import ssh_keys


@pytest.mark.parametrize(
    "encrypted,op", [(True, "lock"), (False, "disconnect"), (True, "expire")]
)
def test_native_agent(tmp_path, monkeypatch, encrypted, op):
    monkeypatch.setattr(ssh_keys, "DIRECTORY", tmp_path)
    if op == "expire":
        monkeypatch.setattr(ssh_keys, "LIFETIME", 2)
    password = "test passphrase" if encrypted else ""
    row = ssh_keys.action(
        dict(
            action="create",
            connector="test",
            account="test@example.org",
            encrypted=encrypted,
            password=password,
            confirmation=password,
            skip_host_check=not encrypted,
        )
    )["rows"][0]
    assert row["locked"]
    target = dict(connector=row["id"])
    if encrypted:
        assert "error" in ssh_keys.action(
            dict(target, action="unlock", password="wrong")
        )
    access = ssh_keys.action(dict(target, action="unlock", password=password))["rows"][
        0
    ]["openssh"]
    try:
        env = dict(os.environ, SSH_AUTH_SOCK=access["SSH_AUTH_SOCK"])
        config = subprocess.check_output(
            ["ssh", "-G", "-F", access["ssh_config"], row["account"]], text=True
        )
        assert "identityagent " + access["SSH_AUTH_SOCK"] in config
        assert ("userknownhostsfile /dev/null" in config) == (not encrypted)
        pub = tmp_path / "key.pub"
        pub.write_text(row["public_key"] + "\n")
        subprocess.run(["ssh-add", "-T", str(pub)], env=env, check=True)
        if op == "expire":
            time.sleep(2.3)
        else:
            ssh_keys.action(dict(target, action=op))
        assert not Path(access["SSH_AUTH_SOCK"]).exists()
        assert subprocess.run(["ssh-add", "-T", str(pub)], env=env).returncode != 0
    finally:
        ssh_keys.action(dict(target, action="lock"))
