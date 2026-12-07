import json
import re
import struct
import time
from dataclasses import dataclass

VERSION = 1
HEARTBEAT_SECONDS = 1
STALE_SECONDS = 4
MAX_JPEG = 1024 * 1024
IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}")


def now_ms():
    return time.time_ns() // 1_000_000


def message(kind, **fields):
    return {"v": VERSION, "type": kind, **fields}


def read_message(raw):
    data = json.loads(raw)
    if not isinstance(data, dict) or type(data.get("v")) is not int or data["v"] != VERSION:
        raise ValueError("需要协议版本 v=1")
    if not isinstance(data.get("type"), str):
        raise ValueError("缺少消息类型")
    return data


def ident(data, key):
    value = data.get(key)
    if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
        raise ValueError(f"无效的 {key}")
    return value


def label(data, key, maximum=180):
    value = data.get(key)
    if not isinstance(value, str) or not 0 < len(value.strip()) <= maximum or len(value) > maximum:
        raise ValueError(f"无效的 {key}")
    return value.strip()


@dataclass(frozen=True)
class Frame:
    metadata: dict
    jpeg: bytes
    received_at: float

    def packet(self):
        encoded = json.dumps(self.metadata, separators=(",", ":")).encode()
        return struct.pack("!I", len(encoded)) + encoded + self.jpeg
