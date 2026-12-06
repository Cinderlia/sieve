# XVWA (Xtreme Vulnerable Web Application) testcase for Sieve.
#
# Pinned to one upstream commit for reproducibility. Tables and seed data are
# loaded from xvwa.sql at build time, so the container is ready to use as soon
# as it starts: /home/sv/xvwa already holds the Witcher configs and AST.
FROM sieve/php7run

ARG XVWA_COMMIT=fb30fa517d288e618b521d252f61107ef6a24797
ARG XVWA_SHA256=c6af1d2f90e9764268d1bb5a77b48bbf653e783dac77937591bba16036c3cfb5

# --network=host keeps the build independent of the docker bridge DNS, which
# is unreliable on some hosts.
RUN --network=host \
    curl -fsSL -o /tmp/xvwa.tgz "https://github.com/s4n7h0/xvwa/archive/${XVWA_COMMIT}.tar.gz" && \
    echo "${XVWA_SHA256}  /tmp/xvwa.tgz" | sha256sum -c - && \
    mkdir -p /app && tar -xzf /tmp/xvwa.tgz -C /app && \
    mv "/app/xvwa-${XVWA_COMMIT}" /app/xvwa && \
    rm /tmp/xvwa.tgz && \
    mkdir -p /app/xvwa/img/uploads && \
    chown -R www-data:www-data /app/xvwa

COPY config.php /app/xvwa/config.php
COPY xvwa.conf /etc/apache2/conf-available/xvwa.conf
RUN a2enconf xvwa && chown www-data:www-data /app/xvwa/config.php

# XVWA needs include/upload support for several of its vulnerabilities.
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

# Create the database and load the tables/seed data that XVWA's own
# /xvwa/setup/ page would create, then stop MySQL before the image exits.
COPY init.sql /tmp/init.sql
COPY xvwa.sql /tmp/xvwa.sql
RUN service mysql start && \
    for i in $(seq 1 60); do \
        mysqladmin ping -uroot >/dev/null 2>&1 && break; \
        sleep 1; \
    done && \
    mysql -uroot < /tmp/init.sql && \
    mysql -uroot xvwa < /tmp/xvwa.sql && \
    test "$(mysql -uroot -N -e 'SELECT COUNT(*) FROM xvwa.users')" -ge 3 && \
    mysqladmin -uroot shutdown && \
    rm -f /tmp/init.sql /tmp/xvwa.sql

# Witcher configuration and the pre-generated AST for the container layout.
COPY configs/ /home/sv/xvwa/
RUN mkdir -p /home/sv/xvwa/AST && \
    cd /home/sv/xvwa && \
    /phpjoern/php2ast -n AST/nodes.csv -r AST/rels.csv /app/xvwa && \
    /joern/phpast2cpg /home/sv/xvwa/AST/nodes.csv /home/sv/xvwa/AST/rels.csv && \
    chown -R sv:sv /home/sv/xvwa

# Keep the working directories writable by the unprivileged user.
RUN mkdir -p /tmp/coverages && chown sv:sv /tmp/coverages
RUN passwd -d root

COPY entrypoint.sh /sieve-entrypoint.sh
RUN chmod +x /sieve-entrypoint.sh

WORKDIR /home/sv/xvwa
EXPOSE 80

# The container is meant to stay up until it is removed.
ENTRYPOINT ["/sieve-entrypoint.sh"]
CMD ["sleep", "infinity"]
