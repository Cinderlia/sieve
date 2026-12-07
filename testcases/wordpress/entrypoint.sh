#!/bin/bash
# Start WordPress: MySQL, Apache (with Xvfb for the browser driven crawler).

sysctl -w kernel.sched_child_runs_first=1 >/dev/null 2>&1 || \
    echo "[wordpress] WARN: /proc/sys is read-only; run with --privileged for deterministic timing"
sysctl -w kernel.core_pattern=core >/dev/null 2>&1 || true
sysctl -w kernel.randomize_va_space=0 >/dev/null 2>&1 || true

set -e

service mysql start >/dev/null 2>&1
for i in $(seq 1 30); do
    mysqladmin ping --silent >/dev/null 2>&1 && break
    sleep 1
done
mysqladmin ping --silent >/dev/null 2>&1 || { echo "[wordpress] ERROR: MySQL did not start"; exit 1; }

apache2ctl start >/dev/null 2>&1 || apache2ctl restart >/dev/null 2>&1
sleep 1
if ! curl -fsS -o /dev/null http://127.0.0.1/wordpress/; then
    echo "[wordpress] WARN: WordPress is not reachable on http://127.0.0.1/wordpress/"
fi

if command -v Xvfb >/dev/null 2>&1; then
    if [ -e /tmp/.X0-lock ]; then rm -f /tmp/.X0-lock; fi
    Xvfb :0 -screen 0 1920x1080x24 >/dev/null 2>&1 &
    export DISPLAY=:0
fi

cat <<'BANNER'
+---------------------------------------------------------------+
|  WordPress 4.9.30 test container                              |
|                                                               |
|  Web UI      : http://<host>/wordpress/                       |
|  Login       : http://<host>/wordpress/wp-login.php           |
|  Admin       : http://<host>/wordpress/wp-admin/              |
|  MySQL       : 127.0.0.1 root(no password), database wordpress|
|  Test user   : admin / admin                                  |
|                                                               |
|  Project dir : /home/sv/wordpress                             |
+---------------------------------------------------------------+
BANNER

exec "$@"
