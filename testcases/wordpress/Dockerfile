# WordPress 4.9.30 testcase image: Sieve runtime (PHP 7.3) + WordPress,
# pre-installed and ready to fuzz. Build from the repository root:
#
#   docker build -t sieve/wordpress -f testcases/wordpress/Dockerfile testcases/wordpress
#
# The base image must exist locally: docker/build.sh builds sieve/php7run.

FROM sieve/php7run

ENV DEBIAN_FRONTEND=noninteractive

COPY wordpress-4.9.30.tar.gz /tmp/
COPY wp-config.php /tmp/wp-config.php
COPY init.sql /tmp/init.sql
COPY wordpress.conf /etc/apache2/conf-available/wordpress.conf

RUN set -eux; \
    rm -rf /app/wordpress; \
    mkdir -p /app; \
    tar -xzf /tmp/wordpress-4.9.30.tar.gz -C /app; \
    cp /tmp/wp-config.php /app/wordpress/wp-config.php; \
    chown -R www-data:www-data /app/wordpress; \
    a2enconf wordpress >/dev/null; \
    apache2ctl configtest; \
    rm -f /tmp/wordpress-4.9.30.tar.gz /tmp/wp-config.php /tmp/init.sql

# --- php.ini -----------------------------------------------------------------
RUN set -eux; \
    sed -i 's/^upload_max_filesize = 2M/upload_max_filesize = 32M/' /usr/local/lib/php.ini; \
    sed -i 's/^post_max_size = 30M/post_max_size = 32M/' /usr/local/lib/php.ini; \
    sed -i 's/^memory_limit = 128M/memory_limit = 512M/' /usr/local/lib/php.ini; \
    grep -q '^upload_max_filesize = 32M' /usr/local/lib/php.ini; \
    grep -q '^post_max_size = 32M' /usr/local/lib/php.ini; \
    grep -q '^memory_limit = 512M' /usr/local/lib/php.ini

# --- database and WordPress install -----------------------------------------
# init.sql creates the database. The site is installed through WordPress's own
# installer; the request carries the reference host so the stored site URL is
# the one the reference environment uses.
COPY init.sql /tmp/init.sql
RUN set -eux; \
    service mysql start; \
    for i in $(seq 1 30); do \
        mysqladmin ping --silent >/dev/null 2>&1 && break; \
        sleep 1; \
    done; \
    mysql -uroot < /tmp/init.sql; \
    apache2ctl start; \
    curl -fsS -o /tmp/install.html -X POST \
        -H 'Host: 172.28.8.69:8080' \
        --data 'weblog_title=WordPress&user_name=admin&admin_password=admin&admin_password2=admin&admin_email=admin%40admin.com&blog_public=0&Submit=Install+WordPress' \
        'http://127.0.0.1/wordpress/wp-admin/install.php?step=2'; \
    grep -q 'Success!' /tmp/install.html; \
    test "$(mysql -uroot -N -e 'SELECT COUNT(*) FROM wordpress.wp_users')" -ge 1; \
    apache2ctl stop; \
    mysqladmin -uroot shutdown; \
    rm -f /tmp/init.sql /tmp/install.html

# --- working directory, sample configs and pre-generated AST ----------------
COPY configs/ /home/sv/wordpress/
RUN set -eux; \
    chmod 644 /home/sv/wordpress/*.json; \
    mkdir -p /home/sv/wordpress/AST; \
    cd /home/sv/wordpress/AST; \
    /phpjoern/php2ast -n nodes.csv -r rels.csv /app/wordpress; \
    /joern/phpast2cpg nodes.csv rels.csv || \
        echo "WARN: phpast2cpg failed; continuing without cpg_edges.csv"; \
    chown -R sv:sv /home/sv/wordpress

# codecov_conversion.py merges coverages into /tmp/coverages.
RUN mkdir -p /tmp/coverages && chown sv:sv /tmp/coverages

# Empty root password field so `su` / `su - root` works without a password.
RUN passwd -d root

COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

WORKDIR /home/sv/wordpress
EXPOSE 80
ENTRYPOINT ["/entrypoint.sh"]
CMD ["sleep", "infinity"]
