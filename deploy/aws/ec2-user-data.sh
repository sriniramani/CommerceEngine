#!/bin/bash
# First-boot script for one Amazon Linux 2023 server (t3.small). Fill in the values at the top.
# Demo only: one server, no backups. Production needs what docs/architecture.md describes.
set -euo pipefail
BUNDLE_URL='@BUNDLE_URL@'     # short-lived signed S3 link to the zip from deploy/bundle.py
BUNDLE_SHA256='@BUNDLE_SHA256@'
LOGIN_USER='@LOGIN_USER@'
LOGIN_HASH='@LOGIN_HASH@'     # from: python -m safeotc.login
KMS_KEY='@KMS_KEY@'           # ARN, or empty for a key kept on this server
CADDY=2.11.9
CADDY_SHA512='0e85544340290a16ce4bfb76fe7d65e9de1bf3a6e67f5ccfff30b30d27ea4c73e078077b7bf3e58ae60b6b12e44327705287059c775bca5782e8ee85ea7edd75'

exec > >(tee /var/log/safeotc-setup.log) 2>&1
dnf install -y -q python3.12 unzip
id safeotc 2>/dev/null || useradd --system --home-dir /var/lib/safeotc --create-home safeotc

curl -fsSL "$BUNDLE_URL" -o /tmp/app.zip
echo "$BUNDLE_SHA256  /tmp/app.zip" | sha256sum -c
mkdir -p /opt/safeotc && unzip -qo /tmp/app.zip -d /opt/safeotc && rm /tmp/app.zip
python3.12 -m venv /opt/venv
/opt/venv/bin/pip install -q -r /opt/safeotc/deploy/requirements.txt
[ -z "$KMS_KEY" ] || /opt/venv/bin/pip install -q -r /opt/safeotc/deploy/requirements-aws.txt

curl -fsSL "https://github.com/caddyserver/caddy/releases/download/v$CADDY/caddy_${CADDY}_linux_amd64.tar.gz" -o /tmp/caddy.tgz
echo "$CADDY_SHA512  /tmp/caddy.tgz" | sha512sum -c
tar -xzf /tmp/caddy.tgz -C /usr/local/bin caddy

token=$(curl -fsS -X PUT http://169.254.169.254/latest/api/token -H 'X-aws-ec2-metadata-token-ttl-seconds: 60')
ip=$(curl -fsS -H "X-aws-ec2-metadata-token: $token" http://169.254.169.254/latest/meta-data/public-ipv4)
site="${ip//./-}.sslip.io" # a host name for this address, so it can have a real certificate
secret() { openssl rand -base64 32 | tr '+/' '-_' | tr -d '='; }

umask 077
cat > /etc/safeotc.env <<ENV
SAFEOTC_ENV=$([ -n "$KMS_KEY" ] && echo prod || echo dev)
SAFEOTC_SIMULATE=1
SAFEOTC_KMS=$([ -n "$KMS_KEY" ] && echo aws || echo local)
SAFEOTC_KMS_KEY=$KMS_KEY
SAFEOTC_APP_SECRET=$(secret)
SAFEOTC_REVIEWER_KEY=$(secret)
SAFEOTC_A2A_KEY=$(secret)
SAFEOTC_ADMIN_KEY=@ADMIN_KEY@
SAFEOTC_LOGIN_USER=$LOGIN_USER
SAFEOTC_LOGIN_HASH=$LOGIN_HASH
SAFEOTC_PUBLIC_URL=https://$site
SAFEOTC_DATA_DIR=/var/lib/safeotc/data
AWS_DEFAULT_REGION=us-east-1
ENV
umask 022

cat > /etc/systemd/system/safeotc.service <<'UNIT'
[Unit]
After=network-online.target
[Service]
User=safeotc
WorkingDirectory=/opt/safeotc
EnvironmentFile=/etc/safeotc.env
ExecStart=/opt/venv/bin/python -m safeotc.api
Restart=on-failure
NoNewPrivileges=yes
ProtectSystem=strict
ReadWritePaths=/var/lib/safeotc
PrivateTmp=yes
ProtectHome=yes
[Install]
WantedBy=multi-user.target
UNIT
cat > /etc/systemd/system/caddy.service <<UNIT
[Unit]
After=network-online.target
[Service]
User=safeotc
Environment=SITE=$site XDG_DATA_HOME=/var/lib/safeotc/caddy XDG_CONFIG_HOME=/var/lib/safeotc/caddy
ExecStart=/usr/local/bin/caddy run --config /opt/safeotc/deploy/Caddyfile
AmbientCapabilities=CAP_NET_BIND_SERVICE
Restart=on-failure
NoNewPrivileges=yes
ProtectSystem=strict
ReadWritePaths=/var/lib/safeotc
[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable --now safeotc caddy
echo "READY https://$site"
