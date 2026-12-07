#!/bin/bash
# Container entrypoint for the Joomla! 3.7.0 testcase.
set -u

echo "[joomla] starting services"

# Best-effort kernel tuning for reliable coverage feedback inside the
# container; silently ignored when the sysctls are read-only.
for kv in sched_child_runs_first=1 kernel.core_pattern=core; do
    sysctl -w "$kv" 2>/dev/null || true
done

service mysql start >/dev/null 2>&1 || true
for i in $(seq 1 60); do
    if mysqladmin ping -uroot >/dev/null 2>&1; then break; fi
    sleep 1
done
service apache2 start >/dev/null 2>&1 || true

URL="http://127.0.0.1/joomla/installation/index.php"
for i in $(seq 1 30); do
    if curl -fsS -o /dev/null "$URL" 2>/dev/null; then break; fi
    sleep 1
done

Xvfb :0 -screen 0 1920x1080x24 >/dev/null 2>&1 &
export DISPLAY=:0

cat <<'EOF'
[joomla] Joomla! 3.7.0 is served at http://127.0.0.1/joomla/
[joomla] Run the browser installer at http://127.0.0.1/joomla/installation/index.php
[joomla] Database settings for the installer:
[joomla]   host 127.0.0.1, user root, empty password, database joomla
[joomla] Run `docker exec -it <container> su - sv` to get the Witcher shell.
EOF

exec "$@"
