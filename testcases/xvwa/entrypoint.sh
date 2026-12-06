#!/bin/bash
# Container entrypoint for the XVWA testcase.
set -u

echo "[xvwa] starting services"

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

URL="http://127.0.0.1/xvwa/login.php"
for i in $(seq 1 30); do
    if curl -fsS -o /dev/null "$URL" 2>/dev/null; then break; fi
    sleep 1
done

Xvfb :0 -screen 0 1920x1080x24 >/dev/null 2>&1 &
export DISPLAY=:0

cat <<'EOF'
[xvwa] Xtreme Vulnerable Web Application is up at http://127.0.0.1/xvwa/
[xvwa] Accounts: admin/admin, xvwa/xvwa, user/vulnerable
[xvwa] The database is preloaded; /xvwa/setup/ only resets it.
[xvwa] Run `docker exec -it <container> su - sv` to get the Witcher shell.
EOF

exec "$@"
