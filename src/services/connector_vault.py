import json
import os
import re
import threading
import time

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id


def valid_connector_name(name):
    return (
        isinstance(name, str)
        and name == name.strip()
        and bool(re.fullmatch(r"[\w -]{1,40}", name))
    )


class Vault:
    def __init__(self, path, write, expire):
        self.path = path
        self.write = write
        self.expire = expire
        self.key = None
        self.deadline = 0
        self.timer = None
        self.salt = None
        if path.exists():
            self.salt = json.loads(path.read_text()).get("salt")

    @property
    def locked(self):
        return bool(self.salt and time.monotonic() >= self.deadline)

    def lock(self):
        if self.timer:
            self.timer.cancel()
        self.key = None
        self.deadline = 0

    def unlock(self, password, create=False):
        salt = os.urandom(16).hex() if create else self.salt
        key = Argon2id(
            salt=bytes.fromhex(salt),
            length=32,
            iterations=3,
            lanes=4,
            memory_cost=65536,
        ).derive(password.encode())
        if not create:
            try:
                self.decrypt(key)
            except InvalidTag:
                return False
        self.lock()
        self.salt = salt
        self.key = key
        self.deadline = time.monotonic() + 3600
        self.timer = threading.Timer(3600, self.expire)
        self.timer.daemon = True
        self.timer.start()
        return True

    def decrypt(self, key):
        record = json.loads(self.path.read_text())
        return json.loads(
            AESGCM(key).decrypt(
                bytes.fromhex(record["nonce"]),
                bytes.fromhex(record["ciphertext"]),
                self.path.name.encode(),
            )
        )

    def read(self):
        if self.locked:
            raise PermissionError("Connector locked")
        if self.salt:
            return self.decrypt(self.key)
        return json.loads(self.path.read_text())["data"]

    def save(self, data, *, name=None):
        if self.locked:
            raise PermissionError("Connector locked")
        if self.salt:
            nonce = os.urandom(12)
            ciphertext = AESGCM(self.key).encrypt(
                nonce, json.dumps(data).encode(), self.path.name.encode()
            )
            record = {
                "salt": self.salt,
                "nonce": nonce.hex(),
                "ciphertext": ciphertext.hex(),
            }
        else:
            record = {"data": data}
        if name is not None:
            record["name"] = name
        self.write(self.path, record)
