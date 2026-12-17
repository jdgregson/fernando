import fcntl
from pathlib import Path


def steering_directory(home=None):
    return Path(home or Path.home()) / ".config/fernando/steering"


def migrate_steering(home=None):
    home = Path(home or Path.home())
    target = steering_directory(home)
    legacy = home / ".kiro/steering"
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (target.parent / ".steering-migration.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if legacy.is_symlink():
            if legacy.resolve() != target.resolve():
                raise ValueError("Legacy steering points to an unexpected directory")
        elif legacy.exists():
            if target.exists():
                raise ValueError(
                    "Both legacy and Fernando steering directories exist; reconcile them before migrating"
                )
            legacy.rename(target)
            legacy.symlink_to(target, target_is_directory=True)
        target.mkdir(mode=0o700, parents=True, exist_ok=True)
    return target


def migrate_document_paths(config, home=None, root=None):
    home = Path(home or Path.home())
    legacy = home / ".kiro/steering"
    root = Path(root or Path(__file__).resolve().parent)
    locations = (
        (legacy, steering_directory(home)),
        (root / ".kiro/steering", root / "steering"),
    )
    changed = False
    for item in config["documents"].values():
        path = Path(item["path"]).expanduser()
        for source, destination in locations:
            if path.is_relative_to(source):
                item["path"] = str(destination / path.relative_to(source))
                changed = True
    return changed
