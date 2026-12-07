#!/bin/bash
# Verify the OpenEMR testcase container.
#   docker run -d --name openemr --privileged --shm-size=2g -p 8087:80 sieve/openemr
#   PORT=8087 ./verify.sh
set -u
PORT=${PORT:-8087}
BASE="http://127.0.0.1:$PORT"
J=/tmp/oemr_jar.txt
P=/tmp/oemr_pj.txt
C=${1:-openemr}
rm -f "$J" "$P"

echo "== image =="
docker inspect --format '{{.Config.Image}} running={{.State.Running}}' "$C"

echo "== php / ast =="
docker exec "$C" bash -lc 'php -v | head -1
ls -l /home/sv/openemr/AST
ls -l /home/sv/openemr/interface/AST /home/sv/openemr/portal/AST
ls /home/sv/openemr/interface /home/sv/openemr/portal'

echo "== db =="
docker exec "$C" bash -lc 'mysql -N -uroot -e "select count(*) from information_schema.tables where table_schema=\"openemr\""
mysql -N -uroot -e "select username,active from openemr.users"
mysql -N -uroot -e "select gl_value from openemr.globals where gl_name=\"portal_onsite_two_enable\""
mysql -N -uroot -e "select pid,fname,allow_patient_portal from openemr.patient_data limit 3"
mysql -N -uroot -e "select portal_username,pid from openemr.patient_access_onsite limit 3"
mysql -h127.0.0.1 -uroot -N -e "select \"tcp-root-ok\""'

echo "== interface login (as the HTML form posts it) =="
curl -s -c "$J" -o /dev/null -w 'GET login.php           -> %{http_code}\n' \
    "$BASE/openemr/interface/login/login.php?site=default"
curl -s -b "$J" -c "$J" -o /dev/null -w 'POST main_screen        -> %{http_code} %{redirect_url}\n' \
    --data-urlencode 'new_login_session_management=1' \
    --data-urlencode 'authProvider=Default' \
    --data-urlencode 'authUser=admin' \
    --data-urlencode 'clearPass=admin' \
    --data-urlencode 'languageChoice=1' \
    "$BASE/openemr/interface/main/main_screen.php?auth=login&site=default"
curl -s -b "$J" -o /tmp/oemr_tabs.html -w 'GET tabs/main.php       -> %{http_code}\n' \
    "$BASE/openemr/interface/main/tabs/main.php"
grep -o -m1 'Calendar\|Logout\|Patient' /tmp/oemr_tabs.html | sed 's/^/  tabs contains: /'

echo "== plain POST without ?auth=login (same as the reference instance) =="
rm -f /tmp/oemr_plain.txt
curl -s -c /tmp/oemr_plain.txt -o /dev/null "$BASE/openemr/interface/login/login.php?site=default"
curl -s -b /tmp/oemr_plain.txt -o /dev/null -w 'POST main_screen (no auth) -> %{http_code}\n' \
    --data-urlencode 'new_login_session_management=1' \
    --data-urlencode 'authProvider=Default' \
    --data-urlencode 'authUser=admin' \
    --data-urlencode 'clearPass=admin' \
    --data-urlencode 'languageChoice=1' \
    "$BASE/openemr/interface/main/main_screen.php"

echo "== portal login =="
curl -s -c "$P" -o /dev/null -w 'GET portal/index        -> %{http_code} %{redirect_url}\n' \
    "$BASE/openemr/portal/index.php?site=default"
curl -s -b "$P" -c "$P" -o /dev/null -w 'POST get_patient_info   -> %{http_code} %{redirect_url}\n' \
    --data-urlencode 'uname=admin1' \
    --data-urlencode 'pass=admin' \
    --data-urlencode 'passaddon=admin@admin.admin' \
    --data-urlencode 'languageChoice=1' \
    "$BASE/openemr/portal/get_patient_info.php"
curl -s -b "$P" -o /tmp/oemr_home.html -w 'GET portal/home         -> %{http_code}\n' \
    "$BASE/openemr/portal/home.php"
grep -o -m1 'Profile\|Portal\|Logout' /tmp/oemr_home.html | sed 's/^/  home contains: /'
