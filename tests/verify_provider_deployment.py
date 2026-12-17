import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from steering_storage import steering_directory


def contents(directory):
    return {
        str(path.relative_to(directory)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in directory.rglob("*")
        if path.is_file()
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("before", "after"))
    args = parser.parse_args()
    record = ROOT / "data/provider-deployment-0b186ed7.json"
    if args.action == "before":
        legacy = Path.home() / ".kiro/steering"
        record.write_text(json.dumps({"steering": contents(legacy)}, indent=2))
        print("Recorded steering hashes before deployment")
        return
    expected = json.loads(record.read_text())
    assert (
        contents(steering_directory()) == expected["steering"]
    ), "Steering contents changed during migration"
    context = json.loads((ROOT / "data/context_templates.json").read_text())
    for item in context["documents"].values():
        assert ".kiro/steering" not in item["path"], item["path"]
        assert Path(item["path"]).exists(), item["path"]
    headers = {"X-API-Key": Path("/tmp/fernando-api-key").read_text().strip()}
    with urllib.request.urlopen(
        urllib.request.Request("http://127.0.0.1:5000/api/providers", headers=headers),
        timeout=20,
    ) as response:
        providers = json.load(response)
    (kiro,) = [item for item in providers["providers"] if item["id"] == "kiro"]
    assert kiro["enabled_setting"] == "providers_kiro"
    with urllib.request.urlopen(
        urllib.request.Request("http://127.0.0.1:5000/", headers=headers), timeout=20
    ) as response:
        html = response.read().decode()
    checkbox = re.search(r'<input[^>]+id="provider-kiro"[^>]*>', html).group()
    assert "disabled" not in checkbox
    assert 'data-setting="providers_kiro"' in checkbox
    result = {
        "steering_hashes_preserved": True,
        "context_paths_migrated": True,
        "kiro_checkbox_editable": True,
        "default_backend": providers["default_backend"],
    }
    (ROOT / "data/provider-deployment-result-0b186ed7.json").write_text(
        json.dumps(result, indent=2)
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
