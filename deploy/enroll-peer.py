"""Pin the explicitly selected client certificate and prepare the systemd peer profile."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import ssl

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("profile", type=Path, help="/etc/safetyhoop/robots/ROBOT")
parser.add_argument("--gateway-host", required=True, help="gateway certificate SAN")
args = parser.parse_args()
p = args.profile.resolve()
cfg = json.loads((p/"gateway.json").read_text())
board = json.loads((p/"board.json").read_text())
if cfg["robot"]["id"] != p.name or cfg["hoop"]["robot_id"] != p.name:
    parser.error("配置目录名、robot.id 和证书绑定目标必须一致")
digest = hashlib.sha256(ssl.PEM_cert_to_DER_cert((p/"peer.pem").read_text())).hexdigest()
if cfg["hoop"]["certificate_sha256"] not in (digest, "REPLACE_WITH_ENROLLED_PEER_SHA256"):
    parser.error("配置中已登记其他证书，需要显式轮换证书")
cfg["hoop"]["certificate_sha256"] = digest
env = dict(GATEWAY=f'wss://{args.gateway_host}:{board["peer_port"]}', PEER_ID=cfg["hoop"]["peer_id"],
           SENSOR_ID=cfg["camera_primary"], CA=p/"gateway-ca.pem", CERT=p/"peer.pem", KEY=p/"peer.key")
for key, value in env.items():
    if any(c.isspace() or c in "'\"\\$" for c in str(value)):
        parser.error(f"{key} 含不支持的字符")
for path, data in ((p/"gateway.json", json.dumps(cfg, indent=2, ensure_ascii=False)+"\n"),
                   (p.parent/(p.name+".env"), "".join(f"{k}={v}\n" for k,v in env.items()))):
    temp = path.with_suffix(path.suffix+".tmp")
    with temp.open("x") as f:
        f.write(data)
    os.replace(temp, path)
