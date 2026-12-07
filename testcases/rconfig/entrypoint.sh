#!/bin/bash
# Start rConfig: MySQL, Apache (with Xvfb for the browser driven crawler).

sysctl -w kernel.sched_child_runs_first=1 >/dev/null 2>&1 || \
    echo "[rconfig] WARN: /proc/sys is read-only; run with --privileged for deterministic timing"
sysctl -w kernel.core_pattern=core >/dev/null 2>&1 || true
sysctl -w kernel.randomize_va_space=0 >/dev/null 2>&1 || true

set -e

service mysql start >/dev/null 2>&1
for i in $(seq 1 30); do
    mysqladmin ping --silent >/dev/null 2>&1 && break
    sleep 1
done
mysqladmin ping --silent >/dev/null 2>&1 || { echo "[rconfig] ERROR: MySQL did not start"; exit 1; }

apache2ctl start >/dev/null 2>&1 || apache2ctl restart >/dev/null 2>&1
sleep 1
if ! curl -fsS -o /dev/null http://127.0.0.1/rconfig/www/login.php; then
    echo "[rconfig] WARN: rConfig is not reachable on http://127.0.0.1/rconfig/www/"
fi

if command -v Xvfb >/dev/null 2>&1; then
    if [ -e /tmp/.X0-lock ]; then rm -f /tmp/.X0-lock; fi
    Xvfb :0 -screen 0 1920x1080x24 >/dev/null 2>&1 &
    export DISPLAY=:0
fi

cat <<'BANNER'
+---------------------------------------------------------------+
|  rConfig 3.9.2 test container                                 |
|                                                               |
|  Web UI      : http://127.0.0.1/rconfig/www/                  |
|  Login       : http://127.0.0.1/rconfig/www/login.php         |
|  MySQL       : 127.0.0.1 root(no password), database rconfig38|
|  Test user   : admin / admin                                  |
|                                                               |
|  Project dir : /home/sv/rconfig                               |
+---------------------------------------------------------------+
BANNER

exec "$@"
