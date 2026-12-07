#!/bin/bash
# Best effort: these tunables are not writable in every container runtime.
sysctl -w net.core.somaxconn=32768 >/dev/null 2>&1 || true
sysctl -w net.ipv4.ip_local_port_range="500 65535" >/dev/null 2>&1 || true
sysctl -w kernel.core_uses_pid=0 >/dev/null 2>&1 || true
sysctl -w kernel.core_pattern=core >/dev/null 2>&1 || true
echo 0 > /proc/sys/kernel/hung_task_timeout_secs 2>/dev/null || true

service mysql start >/dev/null 2>&1
for _ in $(seq 1 60); do
    mysqladmin -uroot ping >/dev/null 2>&1 && break
    sleep 1
done

/usr/sbin/apache2ctl start >/dev/null 2>&1
for _ in $(seq 1 30); do
    if curl -fsS -o /dev/null http://127.0.0.1/phpbb/; then
        break
    fi
    sleep 1
done

if command -v Xvfb >/dev/null 2>&1; then
    pgrep -f "Xvfb :0" >/dev/null 2>&1 || Xvfb :0 -screen 0 1920x1080x24 >/dev/null 2>&1 &
fi

cat <<'EOF'
+---------------------------------------------------------------+
|  phpBB 3.3.0 test container                                   |
|                                                               |
|  Board       : http://127.0.0.1/phpbb/                        |
|  Login page  : http://127.0.0.1/phpbb/ucp.php?mode=login      |
|  Admin panel : http://127.0.0.1/phpbb/adm/                    |
|  MySQL       : 127.0.0.1 root(no password), database phpbb    |
|  Test user   : admin / admin123                               |
|                                                               |
|  Project dir : /home/sv/phpbb                                 |
+---------------------------------------------------------------+
EOF

exec "$@"
