import ast
import threading
from pathlib import Path
from types import SimpleNamespace


def archive_manager():
    source = ast.parse(Path('src/services/acp.py').read_text())
    method = next(node for node in ast.walk(source) if isinstance(node, ast.FunctionDef) and node.name == 'archive_session')
    lineage = {
        'fork': {'parent': 'root', 'kind': 'fork'},
        'archived': {'parent': 'fork', 'kind': 'fork'},
        'deep': {'parent': 'archived', 'kind': 'subagent'},
        'helper': {'parent': 'root', 'kind': 'subagent'},
        'other': {'parent': None},
    }
    namespace = {'_lineage_lock': threading.RLock(), '_load_lineage': lambda: lineage}
    exec(compile(ast.Module(body=[method], type_ignores=[]), 'archive_session', 'exec'), namespace)
    finished = []
    manager = SimpleNamespace(
        _lock=threading.RLock(),
        sessions={sid: SimpleNamespace(id=sid) for sid in ['root', 'fork', 'deep', 'helper', 'other']},
        _finish_archiving=lambda sessions, **kwargs: finished.extend(session.id for session in sessions),
    )
    return namespace['archive_session'], manager, finished, lineage


def test_archive_parent_preserves_all_descendants_and_lineage():
    archive, manager, finished, lineage = archive_manager()
    assert archive(manager, 'root')
    assert finished == ['root']
    assert set(manager.sessions) == {'fork', 'deep', 'helper', 'other'}
    assert lineage['fork']['parent'] == 'root'


def test_archive_all_traverses_forks_subagents_and_archived_intermediates():
    archive, manager, finished, lineage = archive_manager()
    assert archive(manager, 'root', archive_all=True)
    assert set(finished) == {'root', 'fork', 'deep', 'helper'}
    assert set(manager.sessions) == {'other'}
    assert lineage['deep']['parent'] == 'archived'
