from src.services import health_logs


def test_pages_preserve_every_line_during_append(tmp_path, monkeypatch):
    path = tmp_path / "flask.log"
    monkeypatch.setitem(health_logs.FILES, "flask", str(path))
    lines = [f"line {index} café\n" for index in range(2505)]
    path.write_text("".join(lines))
    latest = health_logs.flask_log_page()
    assert len(latest["records"]) == 1000
    with path.open("a") as stream:
        stream.write("new line\nunfinished")
    middle = health_logs.flask_log_page(before=latest["before"])
    first = health_logs.flask_log_page(before=middle["before"])
    assert len(first["records"]) == 505
    assert not first["has_more"]
    assert [
        r["text"] for r in first["records"] + middle["records"] + latest["records"]
    ] == [line.rstrip("\n") for line in lines]
    appended = health_logs.flask_log_page(after=latest["after"])
    assert [r["text"] for r in appended["records"]] == ["new line"]
    assert health_logs.flask_log_page(after=appended["after"])["records"] == []
    with path.open("a") as stream:
        stream.write(" complete\n")
    assert (
        health_logs.flask_log_page(after=appended["after"])["records"][0]["text"]
        == "unfinished complete"
    )


def test_rotation_truncation_and_empty(tmp_path, monkeypatch):
    path = tmp_path / "flask.log"
    monkeypatch.setitem(health_logs.FILES, "flask", str(path))
    path.write_text("")
    assert health_logs.flask_log_page()["records"] == []
    path.write_text("old\n" * 1500)
    page = health_logs.flask_log_page()
    path.write_text("replacement\n" * 1500)
    assert health_logs.flask_log_page(before=page["before"])["reset"]
    page = health_logs.flask_log_page()
    path.rename(tmp_path / "old.log")
    path.write_text("new\n")
    assert health_logs.flask_log_page(after=page["after"])["reset"]


def test_invalid_cursor(tmp_path, monkeypatch):
    import pytest

    path = tmp_path / "flask.log"
    path.write_text("line\n")
    monkeypatch.setitem(health_logs.FILES, "flask", str(path))
    with pytest.raises(ValueError, match="Invalid log cursor"):
        health_logs.flask_log_page(before="../../etc/passwd")
