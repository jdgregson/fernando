import threading


class ChatStream:
    _streams = {}
    _registry_lock = threading.Lock()

    def __init__(self):
        self.lock = threading.RLock()
        self.sequence = 0

    @classmethod
    def get(cls, session_id):
        with cls._registry_lock:
            if session_id not in cls._streams:
                cls._streams[session_id] = cls()
            return cls._streams[session_id]
