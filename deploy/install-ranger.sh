#!/bin/sh
# Install on the independent RK3588 which already has the authenticated PiPER console.
set -eu
src=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
binary=${1:?Usage: install-ranger.sh /path/to/built/ranger-mini-v3 /path/to/ugv_sdk/LICENSE}
license=${2:?Missing ugv_sdk LICENSE}
cfg=/etc/safetyhoop/robots/ranger-mini-v3
base=/opt/safetyhoop-ranger
test -x "$binary"
test -s "$license"
test -s /etc/safetyhoop/robots/piper-lab/dashboard.pem
test -x /opt/safetyhoop/venv/bin/python
install -d -m 755 "$base"
release=$(mktemp -d "$base/release.XXXXXX")
chmod 755 "$release"
cp -R "$src/safetyhoop" "$release/"
install -d "$release/bin"
install -m 755 "$binary" "$release/bin/ranger-mini-v3"
install -m 644 "$license" "$release/bin/ugv_sdk-LICENSE"
install -d -o root -g safetyhoop -m 750 "$cfg"
umask 077
if [ ! -e "$cfg/operator.env" ]; then
    { printf 'SAFETYHOOP_OPERATOR_PASSWORD='; openssl rand -hex 24; } > "$cfg/operator.env.new"
    mv "$cfg/operator.env.new" "$cfg/operator.env"
fi
if [ ! -e "$cfg/peer.pem" ] && [ ! -e "$cfg/gateway.json" ]; then
    openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -days 365 \
        -subj /CN=rk3588-ranger -addext basicConstraints=critical,CA:FALSE \
        -addext keyUsage=critical,digitalSignature -addext extendedKeyUsage=clientAuth \
        -keyout "$cfg/peer.key.new" -out "$cfg/peer.pem.new"
    mv "$cfg/peer.key.new" "$cfg/peer.key"
    mv "$cfg/peer.pem.new" "$cfg/peer.pem"
fi
if [ ! -e "$cfg/gateway.json" ]; then
    fingerprint=$(openssl x509 -in "$cfg/peer.pem" -outform der | sha256sum | cut -d' ' -f1)
    sed "s/REPLACE_WITH_ENROLLED_PEER_SHA256/$fingerprint/" "$src/deploy/profiles/ranger-mini-v3/gateway.json" > "$cfg/gateway.json.new"
    mv "$cfg/gateway.json.new" "$cfg/gateway.json"
fi
chown root:safetyhoop "$cfg/peer.pem" "$cfg/gateway.json"
chmod 640 "$cfg/peer.pem" "$cfg/gateway.json"
ln -s "$release" "$release.link"
mv -Tf "$release.link" "$base/current"
install -m 644 "$src/deploy/safetyhoop-ranger.service" /etc/systemd/system/
systemctl daemon-reload
systemctl enable safetyhoop-ranger.service
systemctl restart safetyhoop-ranger.service
