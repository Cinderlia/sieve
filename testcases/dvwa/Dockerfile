# DVWA testcase image: Sieve runtime (PHP 7.3) + DVWA, pre-configured and
# ready to fuzz. Build from the repository root:
#
#   docker build --network=host \
#       --build-arg https_proxy=http://127.0.0.1:1080 \
#       -t sieve/dvwa -f testcases/dvwa/Dockerfile testcases/dvwa
#
# The base image must exist locally: docker/build.sh builds sieve/php7run.

FROM sieve/php7run

# dvwa master commit 502ac150ce37c20ca6e04cab7c5ca959f315f2d0 and the sha256
# of its GitHub tarball.
ARG DVWA_COMMIT=502ac150ce37c20ca6e04cab7c5ca959f315f2d0
ARG DVWA_SHA256=6fbfa1659796b2ccb659462085f2c32b3fbc2edff384a4a263e6cdcf89419c94

ARG http_proxy=
ARG https_proxy=
ARG no_proxy=

ENV DEBIAN_FRONTEND=noninteractive

# --- DVWA source, pinned to a commit ----------------------------------------
# --network=host so an http(s)_proxy listening on 127.0.0.1 of the host works.
RUN --network=host set -eux; \
    curl -fsSL --retry 3 --retry-delay 2 \
        "https://github.com/digininja/DVWA/archive/${DVWA_COMMIT}.tar.gz" \
        -o /tmp/dvwa.tar.gz; \
    echo "${DVWA_SHA256}  /tmp/dvwa.tar.gz" | sha256sum -c -; \
    mkdir -p /app; \
    tar -xzf /tmp/dvwa.tar.gz -C /app; \
    mv "/app/DVWA-${DVWA_COMMIT}" /app/dvwa; \
    rm -f /tmp/dvwa.tar.gz; \
    chown -R www-data:www-data /app/dvwa

# --- DVWA config, apache alias, php.ini -------------------------------------
COPY config.inc.php /app/dvwa/config/config.inc.php
COPY dvwa.conf /etc/apache2/conf-available/dvwa.conf
RUN set -eux; \
    chown www-data:www-data /app/dvwa/config/config.inc.php; \
    a2enconf dvwa >/dev/null

# allow_url_include is required by the RFI module; raise the upload limits.
RUN set -eux; \
    sed -i 's/^allow_url_include = Off/allow_url_include = On/' /usr/local/lib/php.ini; \
    sed -i 's/^upload_max_filesize = 2M/upload_max_filesize = 32M/' /usr/local/lib/php.ini; \
    sed -i 's/^post_max_size = 30M/post_max_size = 32M/' /usr/local/lib/php.ini; \
    grep -q '^allow_url_include = On' /usr/local/lib/php.ini; \
    grep -q '^upload_max_filesize = 32M' /usr/local/lib/php.ini; \
    grep -q '^post_max_size = 32M' /usr/local/lib/php.ini

# --- skip CSRF token validation (see patch_checktoken.py) -------------------
COPY patch_checktoken.py /tmp/patch_checktoken.py
RUN python3 /tmp/patch_checktoken.py \
    && grep -q 'patched by testcases/dvwa' /app/dvwa/dvwa/includes/dvwaPage.inc.php

# --- database: create the database and users, then load DVWA's tables -------
# init.sql creates the database and users; dvwa.sql is the dump of a database
# DVWA installed once (tables + default admin + low security level).
COPY init.sql /tmp/init.sql
COPY dvwa.sql /tmp/dvwa.sql
RUN set -eux; \
    service mysql start; \
    for i in $(seq 1 30); do \
        mysqladmin ping --silent >/dev/null 2>&1 && break; \
        sleep 1; \
    done; \
    mysql -uroot < /tmp/init.sql; \
    mysql -uroot dvwa < /tmp/dvwa.sql; \
    test "$(mysql -uroot -N -e 'SELECT COUNT(*) FROM dvwa.users')" -ge 5; \
    mysqladmin -uroot shutdown; \
    rm -f /tmp/init.sql /tmp/dvwa.sql

# --- working directory, sample configs and pre-generated AST ----------------
COPY configs/ /home/sv/dvwa/
COPY request_data.json /home/sv/dvwa/request_data.json
RUN set -eux; \
    mkdir -p /home/sv/dvwa/AST; \
    cd /home/sv/dvwa/AST; \
    /phpjoern/php2ast -n nodes.csv -r rels.csv /app/dvwa; \
    /joern/phpast2cpg nodes.csv rels.csv; \
    chown -R sv:sv /home/sv/dvwa

# codecov_conversion.py merges coverages into /tmp/coverages.
RUN mkdir -p /tmp/coverages && chown sv:sv /tmp/coverages

# Empty root password field so `su` / `su - root` works without a password.
RUN passwd -d root

COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

WORKDIR /home/sv/dvwa
EXPOSE 80
ENTRYPOINT ["/entrypoint.sh"]
CMD ["sleep", "infinity"]
