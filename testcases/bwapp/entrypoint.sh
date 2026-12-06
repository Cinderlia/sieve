#!/bin/bash
# Container entrypoint for the bWAPP testcase.
set -u

echo "[bwapp] starting services"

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

URL="http://127.0.0.1/bwapp/bWAPP/login.php"
for i in $(seq 1 30); do
    if curl -fsS -o /dev/null "$URL" 2>/dev/null; then break; fi
    sleep 1
done

Xvfb :0 -screen 0 1920x1080x24 >/dev/null 2>&1 &
export DISPLAY=:0

cat <<'EOF'
[bwapp] bWAPP is served at http://127.0.0.1/bwapp/bWAPP/
[bwapp] If the database is not installed yet, open install.php and use
[bwapp]   http://127.0.0.1/bwapp/bWAPP/install.php?install=yes
[bwapp] Run `docker exec -it <container> su - sv` to get the Witcher shell.
EOF

exec "$@"
