# bWAPP (buggy Web Application, v2.2) testcase for Sieve.
#
# bWAPP is extracted to /app/bwapp (the archive root holds a bWAPP/ directory)
# and its database is loaded from bwapp.sql at build time, so the container is
# ready to use as soon as it starts: /home/sv/bwapp holds the configs and AST.
FROM sieve/php7run

ARG BWAPP_URL=https://sourceforge.net/projects/bwapp/files/bWAPP/bWAPPv2.2/bWAPPv2.2.zip/download
ARG BWAPP_SHA256=7302d76b37f70e58894605707160c9d0376ad5ac8c51e893a9abdb85f561f18c

# --network=host keeps the build independent of the docker bridge DNS, which
# is unreliable on some hosts.
RUN --network=host \
    curl -fsSL -o /tmp/bWAPPv2.2.zip "${BWAPP_URL}" && \
    echo "${BWAPP_SHA256}  /tmp/bWAPPv2.2.zip" | sha256sum -c - && \
    mkdir -p /app/bwapp && \
    python3 -m zipfile -e /tmp/bWAPPv2.2.zip /app/bwapp && \
    rm /tmp/bWAPPv2.2.zip && \
    sed -i 's/^\$db_server = "localhost";/$db_server = "127.0.0.1";/' /app/bwapp/bWAPP/admin/settings.php && \
    grep -q '\$db_server = "127.0.0.1";' /app/bwapp/bWAPP/admin/settings.php && \
    chown -R www-data:www-data /app/bwapp

COPY bwapp.conf /etc/apache2/conf-available/bwapp.conf
RUN a2enconf bwapp

# Several bWAPP vulnerabilities need include/upload support.
RUN sed -i \
        -e 's/^allow_url_include = .*/allow_url_include = On/' \
        -e 's/^allow_url_fopen = .*/allow_url_fopen = On/' \
        -e 's/^file_uploads = .*/file_uploads = On/' \
        -e 's/^upload_max_filesize = .*/upload_max_filesize = 32M/' \
        -e 's/^post_max_size = .*/post_max_size = 32M/' \
        /usr/local/lib/php.ini && \
    grep -x 'allow_url_include = On' /usr/local/lib/php.ini && \
    grep -x 'allow_url_fopen = On' /usr/local/lib/php.ini && \
    grep -x 'file_uploads = On' /usr/local/lib/php.ini && \
    grep -x 'upload_max_filesize = 32M' /usr/local/lib/php.ini && \
    grep -x 'post_max_size = 32M' /usr/local/lib/php.ini

# bWAPP connects to MySQL as root over TCP (bWAPP/admin/settings.php); the
# dump below was taken from a real installation made with install.php.
COPY init.sql /tmp/init.sql
COPY bwapp.sql /tmp/bwapp.sql
RUN service mysql start && \
    for i in $(seq 1 60); do \
        mysqladmin ping -uroot >/dev/null 2>&1 && break; \
        sleep 1; \
    done && \
    mysql -uroot < /tmp/init.sql && \
    mysql -uroot < /tmp/bwapp.sql && \
    test "$(mysql -uroot -N -e 'SELECT COUNT(*) FROM bWAPP.users')" -ge 2 && \
    mysqladmin -uroot shutdown && \
    rm -f /tmp/init.sql /tmp/bwapp.sql

# Witcher configuration and the pre-generated AST for the container layout.
COPY configs/ /home/sv/bwapp/
RUN mkdir -p /home/sv/bwapp/AST && \
    cd /home/sv/bwapp && \
    /phpjoern/php2ast -n AST/nodes.csv -r AST/rels.csv /app/bwapp/bWAPP && \
    /joern/phpast2cpg /home/sv/bwapp/AST/nodes.csv /home/sv/bwapp/AST/rels.csv && \
    chown -R sv:sv /home/sv/bwapp

# Keep the working directories writable by the unprivileged user.
RUN mkdir -p /tmp/coverages && chown sv:sv /tmp/coverages
RUN passwd -d root

COPY entrypoint.sh /sieve-entrypoint.sh
RUN chmod +x /sieve-entrypoint.sh

WORKDIR /home/sv/bwapp
EXPOSE 80

# The container is meant to stay up until it is removed.
ENTRYPOINT ["/sieve-entrypoint.sh"]
CMD ["sleep", "infinity"]
