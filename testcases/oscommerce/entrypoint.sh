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
    if curl -fsS -o /dev/null http://127.0.0.1/oscommerce2/catalog/login.php; then
        break
    fi
    sleep 1
done

if command -v Xvfb >/dev/null 2>&1; then
    pgrep -f "Xvfb :0" >/dev/null 2>&1 || Xvfb :0 -screen 0 1920x1080x24 >/dev/null 2>&1 &
fi

# The application builds absolute URLs from http_server, which the installer
# would have baked in. Rewrite it when the container is published on another
# address or port so links keep working while browsing.
if [ -n "$OSC_HTTP_SERVER" ]; then
    for conf in /app/oscommerce2/catalog/includes/OSC/Sites/Shop/site_conf.php \
                /app/oscommerce2/catalog/includes/OSC/Sites/Admin/site_conf.php; do
        sed -i "s|^http_server = \"[^\"]*\"|http_server = \"$OSC_HTTP_SERVER\"|" "$conf"
    done
fi

cat <<'EOF'
+---------------------------------------------------------------+
|  osCommerce 2.4.2 (v2.4.2beta) test container                  |
|                                                               |
|  Store front : http://127.0.0.1/oscommerce2/catalog/          |
|  Store admin : http://127.0.0.1/oscommerce2/catalog/admin/    |
|  MySQL       : 127.0.0.1 root(no password), database oscommerce2
|  Test users  : admin@admin.com / admin (front)
|                admin / admin          (admin panel)
|                                                               |
|  Project dir : /home/sv/oscommerce                            |
+---------------------------------------------------------------+
EOF

exec "$@"
