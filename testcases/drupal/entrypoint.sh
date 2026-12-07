#!/bin/bash
# Entrypoint for the Drupal 7 testcase image: start mysql/apache/Xvfb, then
# hand over to the command (default: sleep infinity).

set -u

log() { echo "[drupal] $*"; }

# --- kernel knobs from the Sieve README (best effort, need --privileged) ----
if [ -w /proc/sys/kernel/sched_child_runs_first ]; then
    echo 1 > /proc/sys/kernel/sched_child_runs_first 2>/dev/null \
        && log "sched_child_runs_first = 1" \
        || log "WARN: could not set sched_child_runs_first"
else
    log "WARN: /proc/sys is read-only; run with --privileged to set sched_child_runs_first"
fi

if [ -w /proc/sys/kernel/core_pattern ]; then
    echo core > /proc/sys/kernel/core_pattern 2>/dev/null \
        || log "WARN: could not set core_pattern"
fi

for fn in /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor; do
    [ -w "$fn" ] && echo performance > "$fn" 2>/dev/null
done

# --- services ---------------------------------------------------------------
service mysql start >/dev/null 2>&1
for _ in $(seq 1 30); do
    mysqladmin ping --silent >/dev/null 2>&1 && break
    sleep 1
done
if mysqladmin ping --silent >/dev/null 2>&1; then
    log "mysql: up"
else
    log "WARN: mysql did not come up"
fi

apache2ctl start >/dev/null 2>&1 || service apache2 start >/dev/null 2>&1
sleep 1
if curl -fsS -o /dev/null http://127.0.0.1/drupal-7/; then
    log "apache: up  ->  http://127.0.0.1/drupal-7/"
else
    log "WARN: http://127.0.0.1/drupal-7/ is not reachable"
fi

# --- Xvfb for the crawler's --no-headless / --xvfb modes --------------------
if ! pgrep -x Xvfb >/dev/null 2>&1; then
    Xvfb :0 -screen 0 1920x1080x24 >/tmp/xvfb.log 2>&1 &
    sleep 1
fi
export DISPLAY=:0

cat <<'EOF'

  Drupal 7.56 testcase ready
  --------------------------
  Site        : http://127.0.0.1/drupal-7/     (admin / admin)
  Admin       : http://127.0.0.1/drupal-7/user/login
  Working dir : /home/sv/drupal                (configs + AST/)
  Sieve shell : su - sv                        (activates the sieve venv)

EOF

exec "$@"
