import base64
from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import uuid


HEADER = "# Fernando Memory v1\n\n"
STATUSES = {"active", "historical", "superseded"}
MAX_TEXT = 16000
PAGE_BYTES = 32000


def digest(value):
    return hashlib.sha256(value).hexdigest()


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def name(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}", value
    ):
        raise ValueError(
            "Project names must be 1-80 ASCII letters, digits, hyphens or underscores, starting with a letter or digit"
        )
    return value


def text(value):
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value.encode("utf-8")) > MAX_TEXT
        or "\x00" in value
        or "\r" in value
    ):
        raise ValueError(
            f"Memory must contain 1-{MAX_TEXT} UTF-8 bytes, use LF newlines, and contain no NUL"
        )
    return value


def record(content, source, status="active", entry_id=None):
    text(content)
    if source is not None and (
        not isinstance(source, str) or len(source.encode()) > 2000
    ):
        raise ValueError("Memory source must be a string under 2000 bytes")
    if status not in STATUSES:
        raise ValueError("Invalid memory status")
    now = timestamp()
    return {
        "id": entry_id or uuid.uuid4().hex,
        "text": content,
        "status": status,
        "created": now,
        "updated": now,
        "source": source,
        "supersedes": None,
    }


def encode(entries):
    parts = [HEADER]
    for entry in entries:
        metadata = {key: value for key, value in entry.items() if key != "text"}
        parts.append(
            f"## {entry['id']}\n\nMetadata: {json.dumps(metadata, ensure_ascii=True, separators=(',', ':'))}\n\n"
        )
        parts.append("- " + entry["text"].replace("\n", "\n  ") + "\n\n")
    raw = "".join(parts).encode("utf-8")
    if len(raw) > 16 * 1024 * 1024:
        raise ValueError("Memory file would exceed 16 MiB")
    return raw


def decode(raw):
    value = raw.decode("utf-8")
    if not value.startswith(HEADER):
        raise ValueError("Memory file is not in Fernando Memory v1 format")
    entries = []
    position = len(HEADER)
    while position < len(value):
        match = re.match(
            r"## ([a-f0-9]{32})\n\nMetadata: ([^\n]+)\n\n- ", value[position:]
        )
        if not match:
            raise ValueError("Malformed memory entry header")
        metadata = json.loads(match[2])
        position += match.end()
        end = value.index("\n\n", position)
        body = value[position:end]
        lines = body.split("\n")
        if any(not line.startswith("  ") for line in lines[1:]):
            raise ValueError("Malformed memory continuation")
        content = "\n".join([lines[0], *(line[2:] for line in lines[1:])])
        if (
            set(metadata)
            != {"id", "status", "created", "updated", "source", "supersedes"}
            or metadata["id"] != match[1]
            or metadata["status"] not in STATUSES
        ):
            raise ValueError("Malformed memory metadata")
        text(content)
        entries.append({**metadata, "text": content})
        position = end + 2
    if len({entry["id"] for entry in entries}) != len(entries):
        raise ValueError("Duplicate memory IDs")
    return entries


def context_text(content):
    if not content.startswith(HEADER):
        return content
    return (
        "# Memories\n\n"
        + "\n".join(
            "- " + entry["text"].replace("\n", "\n  ")
            for entry in decode(content.encode())
            if entry["status"] == "active"
        )
        + "\n"
    )


@contextmanager
def directory(path, create=False):
    path = Path(path)
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError("Memory paths must be absolute without parent traversal")
    with ExitStack() as stack:
        fd = os.open(path.anchor, os.O_RDONLY | os.O_DIRECTORY)
        stack.callback(os.close, fd)
        for part in path.parts[1:]:
            if create:
                try:
                    os.mkdir(part, 0o700, dir_fd=fd)
                except FileExistsError:
                    pass
            fd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            stack.callback(os.close, fd)
        yield fd


def read_bytes(path):
    with directory(path.parent) as fd:
        if path.name not in os.listdir(fd):
            return None
        handle = os.open(
            path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd
        )
        with os.fdopen(handle, "rb") as stream:
            info = os.fstat(stream.fileno())
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_nlink != 1
                or info.st_size > 16 * 1024 * 1024
            ):
                raise ValueError(
                    "Memory must be a regular, single-link file under 16 MiB"
                )
            return stream.read()


def remove_temporary(fd, filename):
    if filename in os.listdir(fd):
        os.unlink(filename, dir_fd=fd)


def atomic_write(path, raw):
    with directory(path.parent, create=True) as fd:
        read_bytes(path)
        temporary = f".memory-{uuid.uuid4().hex}.tmp"
        with ExitStack() as cleanup:
            handle = os.open(
                temporary,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                0o600,
                dir_fd=fd,
            )
            cleanup.callback(remove_temporary, fd, temporary)
            with os.fdopen(handle, "wb") as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path.name, src_dir_fd=fd, dst_dir_fd=fd)
            os.fsync(fd)


class MemoryStore:
    def __init__(self, home=None, state=None, repository=None):
        self.home = Path(home or Path.home())
        self.repository = Path(repository or Path(__file__).resolve().parents[2])
        self.state = Path(state or self.repository / "data/memory")
        self.catalog_path = self.state / "catalog.json"

    @contextmanager
    def locked(self):
        with directory(self.state, create=True) as fd:
            handle = os.open(
                "store.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600, dir_fd=fd
            )
            with os.fdopen(handle, "r+b") as lock:
                if (
                    not stat.S_ISREG(os.fstat(lock.fileno()).st_mode)
                    or os.fstat(lock.fileno()).st_nlink != 1
                ):
                    raise ValueError("Invalid memory lock")
                fcntl.flock(lock, fcntl.LOCK_EX)
                yield

    def _catalog(self):
        raw = read_bytes(self.catalog_path)
        if raw is not None:
            data = json.loads(raw)
            if data.get("version") != 1:
                raise ValueError("Unsupported memory catalog version")
            return data
        data = {"version": 1, "projects": {}}
        projects = self.home / "projects"
        if projects.exists():
            with directory(projects) as fd:
                for project in sorted(os.listdir(fd)):
                    info = os.stat(project, dir_fd=fd, follow_symlinks=False)
                    if not stat.S_ISDIR(info.st_mode):
                        continue
                    path = projects / project / "MEMORY.md"
                    if path.exists() or path.is_symlink():
                        name(project)
                        read_bytes(path)
                        self._add_project(data, project, path.parent, [])
        if self.repository.exists():
            self._add_project(data, "fernando", self.repository, [])
        self._write_catalog(data)
        return data

    def _write_catalog(self, data):
        atomic_write(self.catalog_path, (json.dumps(data, indent=2) + "\n").encode())

    def _add_project(self, catalog, project, path, aliases):
        name(project)
        if project.casefold() == "global":
            raise ValueError("global is reserved")
        if not isinstance(aliases, list):
            raise ValueError("Aliases must be a list")
        labels = [name(value).casefold() for value in [project, *aliases]]
        if len(labels) != len(set(labels)) or "global" in labels:
            raise ValueError("Duplicate or reserved project alias")
        for item in catalog["projects"].values():
            existing = {
                item["name"].casefold(),
                *(alias.casefold() for alias in item["aliases"]),
            }
            if existing.intersection(labels) or item["path"] == str(path / "MEMORY.md"):
                raise ValueError(
                    "Project name, alias or memory path is already registered"
                )
        with directory(path):
            pass
        catalog["projects"][project] = {
            "name": project,
            "aliases": aliases,
            "path": str(path / "MEMORY.md"),
        }

    def _scope(self, catalog, project, create=False):
        if project is None:
            path = self._global_path()
            with directory(path.parent, create=True):
                pass
            return "global", path
        name(project)
        for item in catalog["projects"].values():
            if project.casefold() in {
                item["name"].casefold(),
                *(alias.casefold() for alias in item["aliases"]),
            }:
                return item["name"], Path(item["path"])
        if not create:
            raise ValueError(f"Unknown project: {project}. Use list_memory_projects.")
        path = self.home / "projects" / project
        projects = path.parent
        with directory(projects, create=True) as fd:
            collisions = [
                item for item in os.listdir(fd) if item.casefold() == project.casefold()
            ]
        if len(collisions) > 1:
            raise ValueError("Ambiguous case-colliding project directories")
        if collisions:
            project = collisions[0]
            path = projects / project
        with directory(path, create=True):
            pass
        self._add_project(catalog, project, path, [])
        self._write_catalog(catalog)
        return project, path / "MEMORY.md"

    def _archive(self, path, raw):
        target = (
            self.state / "history" / digest(str(path).encode()) / (digest(raw) + ".md")
        )
        atomic_write(target, raw)

    def _global_path(self):
        from steering_storage import migrate_steering

        path = migrate_steering(self.home) / "memory.md"
        legacy = self.home / ".kiro/steering/memory.md"
        old_history = self.state / "history" / digest(str(legacy).encode())
        new_history = self.state / "history" / digest(str(path).encode())
        if old_history.exists():
            new_history.mkdir(mode=0o700, parents=True, exist_ok=True)
            for previous in old_history.iterdir():
                destination = new_history / previous.name
                if destination.exists() and read_bytes(destination) != read_bytes(
                    previous
                ):
                    raise ValueError("Conflicting global memory recovery revision")
                previous.replace(destination)
            old_history.rmdir()
        return path

    def _load(self, path):
        raw = read_bytes(path)
        if raw is None:
            return [], None
        if raw.startswith(HEADER.encode()):
            return decode(raw), raw
        value = raw.decode("utf-8")
        chunks = re.split(r"(?m)(?=^- )", value)
        entries = []
        for chunk in chunks:
            if not chunk.strip():
                continue
            content = chunk[2:] if chunk.startswith("- ") else chunk
            entries.append(
                record(
                    content,
                    f"Imported verbatim from {path}; original sha256:{digest(raw)}",
                )
            )
        self._archive(path, raw)
        encoded = encode(entries)
        atomic_write(path, encoded)
        return entries, encoded

    def _commit(self, path, entries, previous):
        if previous is not None:
            self._archive(path, previous)
        raw = encode(entries)
        atomic_write(path, raw)
        return digest(raw)

    def register(self, project, path, aliases=None):
        path = Path(path)
        with self.locked():
            catalog = self._catalog()
            existing = catalog["projects"].get(project)
            if existing:
                if existing["path"] != str(path / "MEMORY.md"):
                    raise ValueError("Cannot change a registered memory path")
                del catalog["projects"][project]
            self._add_project(catalog, project, path, aliases or [])
            self._load(path / "MEMORY.md")
            self._write_catalog(catalog)
            return catalog["projects"][project]

    def list_projects(self):
        with self.locked():
            catalog = self._catalog()
            return {
                "global": str(self._global_path()),
                "projects": sorted(
                    catalog["projects"].values(),
                    key=lambda item: item["name"].casefold(),
                ),
            }

    def save(self, memory, project=None, source=None, status="active"):
        entry = record(memory, source, status)
        with self.locked():
            scope, path = self._scope(self._catalog(), project, create=True)
            entries, previous = self._load(path)
            duplicate = next(
                (
                    item
                    for item in entries
                    if item["text"] == memory and item["status"] == status
                ),
                None,
            )
            if duplicate:
                return {
                    "status": "already_saved",
                    "project": scope,
                    "path": str(path),
                    "revision": digest(previous),
                    "entry": duplicate,
                }
            entries.append(entry)
            revision = self._commit(path, entries, previous)
            return {
                "status": "saved",
                "project": scope,
                "path": str(path),
                "revision": revision,
                "entry": entry,
            }

    def change(
        self,
        entry_id,
        expected_revision,
        project=None,
        memory=None,
        status=None,
        source=None,
        delete=False,
        supersedes=None,
    ):
        if memory is not None:
            text(memory)
        if status is not None and status not in STATUSES:
            raise ValueError("Invalid memory status")
        with self.locked():
            scope, path = self._scope(self._catalog(), project)
            entries, previous = self._load(path)
            if previous is None or digest(previous) != expected_revision:
                raise ValueError("Memory revision changed; read again before editing")
            entry = next((item for item in entries if item["id"] == entry_id), None)
            if entry is None:
                raise ValueError("Unknown memory ID")
            if delete:
                entries.remove(entry)
            else:
                if memory is None and status is None and supersedes is None:
                    raise ValueError("No memory changes supplied")
                if supersedes is not None:
                    older = next(
                        (
                            item
                            for item in entries
                            if item["id"] == supersedes and item is not entry
                        ),
                        None,
                    )
                    if older is None:
                        raise ValueError(
                            "Superseded memory must be another entry in this file"
                        )
                    links = {item["id"]: item["supersedes"] for item in entries}
                    current = supersedes
                    visited = {entry_id}
                    while current is not None:
                        if current in visited:
                            raise ValueError("Memory supersession would create a cycle")
                        visited.add(current)
                        current = links.get(current)
                    older.update(status="superseded", updated=timestamp())
                    entry["supersedes"] = supersedes
                if memory is not None:
                    entry["text"] = memory
                if status is not None:
                    entry["status"] = status
                entry.update(updated=timestamp(), source=source)
            revision = self._commit(path, entries, previous)
            return {
                "status": "deleted" if delete else "updated",
                "project": scope,
                "path": str(path),
                "id": entry_id,
                "revision": revision,
            }

    def retrieve(
        self,
        query=None,
        project=None,
        entry_id=None,
        include_history=False,
        limit=10,
        cursor=None,
        search=False,
    ):
        if type(limit) is not int or not 1 <= limit <= 50:
            raise ValueError("limit must be 1-50")
        if search and (not isinstance(query, str) or not query.strip()):
            raise ValueError(
                "Search query must not be empty; use read_memory to browse"
            )
        if query is not None and len(query.encode()) > 2000:
            raise ValueError("Search query must be under 2000 bytes")
        if cursor is not None and (not isinstance(cursor, str) or len(cursor) > 1024):
            raise ValueError("Invalid memory cursor")
        if type(include_history) is not bool:
            raise ValueError("include_history must be boolean")
        with self.locked():
            catalog = self._catalog()
            scopes = [self._scope(catalog, project)]
            if search and project is None:
                scopes += [
                    (item["name"], Path(item["path"]))
                    for item in sorted(
                        catalog["projects"].values(),
                        key=lambda item: item["name"].casefold(),
                    )
                ]
            rows = []
            revisions = {}
            for scope, path in scopes:
                entries, raw = self._load(path)
                revision = digest(raw or b"")
                revisions[scope] = revision
                for entry in entries:
                    if entry_id is not None and entry["id"] != entry_id:
                        continue
                    if not include_history and entry["status"] != "active":
                        continue
                    if (
                        query is not None
                        and query.casefold() not in entry["text"].casefold()
                    ):
                        continue
                    rows.append(
                        {
                            "project": scope,
                            "path": str(path),
                            "revision": revision,
                            **entry,
                        }
                    )
            signature = digest(
                json.dumps(
                    [query, project, entry_id, include_history, search, revisions],
                    sort_keys=True,
                ).encode()
            )
            offset = 0
            if cursor is not None:
                token = json.loads(base64.urlsafe_b64decode(cursor))
                if token.get("signature") != signature:
                    raise ValueError("Memory search changed; restart pagination")
                offset = token["offset"]
                if type(offset) is not int or not 0 <= offset <= len(rows):
                    raise ValueError("Invalid memory cursor")
            selected = []
            size = 0
            for row in rows[offset : offset + limit]:
                length = len(json.dumps(row, indent=2).encode())
                if selected and size + length > PAGE_BYTES:
                    break
                selected.append(row)
                size += length
            next_offset = offset + len(selected)
            next_cursor = (
                base64.urlsafe_b64encode(
                    json.dumps({"signature": signature, "offset": next_offset}).encode()
                ).decode()
                if next_offset < len(rows)
                else None
            )
            return {
                "query": query,
                "entries": selected,
                "total": len(rows),
                "files_searched": len(scopes),
                "revisions": revisions,
                "next_cursor": next_cursor,
            }
