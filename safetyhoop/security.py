import secrets
import ssl
from dataclasses import dataclass
from time import monotonic

from .protocol import ident

STOP_NONCE_SECONDS = 5
MAX_STOP_CHALLENGES = 32


class StopDenied(ValueError):
    pass


@dataclass(frozen=True)
class HoopIdentity:
    peer_id: str
    robot_id: str
    certificate_sha256: bytes
    allow_stop: bool

    @classmethod
    def from_config(cls, config):
        hoop = config.get("hoop")
        if not isinstance(hoop, dict):
            raise ValueError("真机配置需要 hoop 设备身份与停机授权")
        peer_id = ident(hoop, "peer_id")
        robot_id = ident(hoop, "robot_id")
        if robot_id != config["robot"]["id"]:
            raise ValueError("hoop.robot_id 必须匹配 robot.id")
        fingerprint = hoop.get("certificate_sha256")
        if not isinstance(fingerprint, str):
            raise ValueError("需要 hoop.certificate_sha256")
        fingerprint = fingerprint.replace(":", "")
        if len(fingerprint) != 64:
            raise ValueError("hoop.certificate_sha256 需要 64 个十六进制字符")
        try:
            digest = bytes.fromhex(fingerprint)
        except ValueError as exc:
            raise ValueError("无效的 hoop.certificate_sha256") from exc
        if len(digest) != 32:
            raise ValueError("无效的 hoop.certificate_sha256")
        allow_stop = hoop.get("allow_stop", False)
        if type(allow_stop) is not bool:
            raise ValueError("hoop.allow_stop 必须为布尔值")
        return cls(peer_id, robot_id, digest, allow_stop)


def server_tls(cert, key, client_ca=None):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    context.load_cert_chain(cert, key)
    if client_ca is not None:
        context.load_verify_locations(cafile=client_ca)
        context.verify_flags |= ssl.VERIFY_X509_STRICT
        context.verify_mode = ssl.CERT_REQUIRED
        context.num_tickets = 0
    return context


def client_tls(ca, cert, key):
    context = ssl.create_default_context(cafile=ca)
    context.minimum_version = ssl.TLSVersion.TLSv1_3
    context.hostname_checks_common_name = False
    context.load_cert_chain(cert, key)
    return context


class StopChallenges:
    """One per authenticated WS connection, or one for the single web operator."""

    def __init__(self):
        self.pending = {}

    def issue(self, robot_id, request_id):
        now = monotonic()
        self.pending = {nonce: entry for nonce, entry in self.pending.items() if entry[0] > now}
        if len(self.pending) >= MAX_STOP_CHALLENGES:
            raise StopDenied("待提交的停机挑战已达上限")
        nonce = secrets.token_hex(24)
        self.pending[nonce] = (now + STOP_NONCE_SECONDS, robot_id, request_id)
        return nonce

    def consume(self, nonce, robot_id, request_id):
        entry = self.pending.get(nonce)
        if entry is None or entry[1:] != (robot_id, request_id):
            raise StopDenied("停机挑战无效、已使用或与请求不匹配")
        del self.pending[nonce]
        if entry[0] <= monotonic():
            raise StopDenied("停机挑战已过期")
