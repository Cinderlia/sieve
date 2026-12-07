# rConfig 3.9.2 testcase image: Sieve runtime (PHP 7.3) + rConfig, pre-installed
# and ready to fuzz. Build from the repository root:
#
#   docker build -t sieve/rconfig -f testcases/rconfig/Dockerfile testcases/rconfig
#
# The base image must exist locally: docker/build.sh builds sieve/php7run.

FROM sieve/php7run

# rConfig 3.9.2 ships its own installer SQL; the database is created below.
ENV DEBIAN_FRONTEND=noninteractive

COPY rconfig-3.9.2.zip /tmp/
COPY init.sql /tmp/init.sql

RUN set -eux; \
    rm -rf /app/rconfig; \
    unzip -q /tmp/rconfig-3.9.2.zip -d /app; \
    mkdir -p /app/rconfig/logs/wwwlogs /app/rconfig/logs/phpLog \
        /app/rconfig/data /app/rconfig/backups/syslogs \
        /app/rconfig/reports /app/rconfig/tmp; \
    rm -f /app/rconfig/db_dump.sql /app/rconfig/dump.sql; \
    service mysql start; \
    for i in $(seq 1 30); do \
        mysqladmin ping --silent >/dev/null 2>&1 && break; \
        sleep 1; \
    done; \
    mysql -uroot < /tmp/init.sql; \
    sed -e 's/DATABASE_NAME/rconfig38/g' \
        -e 's/SET FOREIGN_KEY_CHECKS=IF(@OLD_FOREIGN_KEY_CHECKS IS NULL, 1, @OLD_FOREIGN_KEY_CHECKS)/SET FOREIGN_KEY_CHECKS=1/' \
        /app/rconfig/www/install/rconfig.sql | mysql -uroot rconfig38; \
    test "$(mysql -uroot -N -e 'SELECT COUNT(*) FROM rconfig38.users')" -ge 1; \
    rm -rf /app/rconfig/www/install; \
    chown -R www-data:www-data /app/rconfig; \
    mysqladmin -uroot shutdown; \
    rm -f /tmp/rconfig-3.9.2.zip /tmp/init.sql

# --- apache alias and php.ini -----------------------------------------------
COPY rconfig.conf /etc/apache2/conf-available/rconfig.conf
RUN set -eux; \
    a2enconf rconfig >/dev/null; \
    apache2ctl configtest

RUN set -eux; \
    sed -i 's/^upload_max_filesize = 2M/upload_max_filesize = 32M/' /usr/local/lib/php.ini; \
    sed -i 's/^post_max_size = 30M/post_max_size = 32M/' /usr/local/lib/php.ini; \
    sed -i 's/^memory_limit = 128M/memory_limit = 512M/' /usr/local/lib/php.ini; \
    grep -q '^upload_max_filesize = 32M' /usr/local/lib/php.ini; \
    grep -q '^post_max_size = 32M' /usr/local/lib/php.ini; \
    grep -q '^memory_limit = 512M' /usr/local/lib/php.ini

# --- working directory, sample configs and pre-generated AST ----------------
COPY configs/ /home/sv/rconfig/
RUN set -eux; \
    chmod 644 /home/sv/rconfig/*.json; \
    mkdir -p /home/sv/rconfig/AST; \
    cd /home/sv/rconfig/AST; \
    /phpjoern/php2ast -n nodes.csv -r rels.csv /app/rconfig; \
    /joern/phpast2cpg nodes.csv rels.csv || \
        echo "WARN: phpast2cpg failed; continuing without cpg_edges.csv"; \
    chown -R sv:sv /home/sv/rconfig

# codecov_conversion.py merges coverages into /tmp/coverages.
RUN mkdir -p /tmp/coverages && chown sv:sv /tmp/coverages

# Empty root password field so `su` / `su - root` works without a password.
RUN passwd -d root

COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

WORKDIR /home/sv/rconfig
EXPOSE 80
ENTRYPOINT ["/entrypoint.sh"]
CMD ["sleep", "infinity"]
