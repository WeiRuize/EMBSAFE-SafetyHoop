#!/bin/bash
# Run on the installed board after provisioning a known robot's identity and hardware profile.
set -eu
robot=${1:?robot ID}
[[ $robot =~ ^[A-Za-z0-9][A-Za-z0-9_-]*$ ]]
cd /opt/safetyhoop
root=/etc/safetyhoop/robots
model=$(/opt/safetyhoop/venv/bin/python - "$robot" <<'PY'
import sys
from pathlib import Path
from deploy.board_service import command
from deploy.hardware import enrollment
from safetyhoop.__main__ import load_config
name=sys.argv[1]
root=Path('/etc/safetyhoop/robots')
config=load_config(root/name/'gateway.json')
if not enrollment(root/name, config):
    sys.exit("请先用 python -m deploy.hardware 登记硬件绑定")
model=config['robot']['model']
for role in ['gate','gateway','advertise']+(['camera'] if model=='piper' else []):
    command(role,root,name,Path('/var/lib/safetyhoop'))
print(model)
PY
)
for unit in gate gateway advertise peer; do
    install -m644 "deploy/safetyhoop-$unit@.service" /etc/systemd/system/
done
units=("safetyhoop-gateway@$robot" "safetyhoop-gate@$robot" "safetyhoop-advertise@$robot")
if [[ $model == piper ]]; then
    install -m644 deploy/safetyhoop-camera@.service /etc/systemd/system/
    units+=("safetyhoop-camera@$robot")
fi
if [[ -f $root/$robot.env ]]; then units+=("safetyhoop-peer@$robot"); fi
if [[ $model == go2 ]]; then
    command -v arping >/dev/null || { echo "需要安装 iputils-arping"; exit 1; }
    dir="/etc/systemd/system/safetyhoop-gate@$robot.service.d"
    install -d "$dir"
    printf '[Service]\nAmbientCapabilities=CAP_NET_RAW\n' > "$dir/arp-probe.conf"
fi
systemctl daemon-reload
systemctl enable --now "${units[@]}"
