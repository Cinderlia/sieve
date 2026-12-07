# Build OpenEMR 5.0.1 on top of Sieve's PHP 7.3 runtime.
#
# The source is the GitHub archive of the v5_0_1 tag (the release zip is
# 167MB, so the tarball is fetched at build time instead of being committed;
# the sha256 below pins it).  Build needs network access, e.g.
#
#   docker build --allow network.host \
#       --build-arg http_proxy=http://127.0.0.1:1081 \
#       --build-arg https_proxy=http://127.0.0.1:1081 \
#       -t sieve/openemr -f testcases/openemr/Dockerfile testcases/openemr
FROM sieve/php7run

ARG OPENEMR_URL=https://codeload.github.com/openemr/openemr/tar.gz/refs/tags/v5_0_1
ARG OPENEMR_SHA256=58ac04b72687a5d0b981b3944b4e0efaa8ea8811195308137993d03193a06985

RUN --network=host set -eux; \
    curl -fsSL --retry 3 -o /tmp/openemr.tar.gz "${OPENEMR_URL}"; \
    echo "${OPENEMR_SHA256}  /tmp/openemr.tar.gz" | sha256sum -c -; \
    mkdir -p /app/openemr; \
    tar -xzf /tmp/openemr.tar.gz --strip-components=1 -C /app/openemr; \
    rm -f /tmp/openemr.tar.gz; \
    chown -R www-data:www-data /app/openemr

# Apache vhost: serve under /openemr (same as the reference environment).
COPY openemr.conf /etc/apache2/conf-available/openemr.conf
RUN a2enconf openemr \
 && sed -i -e 's/^upload_max_filesize *=.*/upload_max_filesize = 32M/' \
          -e 's/^post_max_size *=.*/post_max_size = 32M/' \
          -e 's/^memory_limit *=.*/memory_limit = 512M/' \
          /usr/local/lib/php.ini \
 && grep -q '^upload_max_filesize = 32M' /usr/local/lib/php.ini \
 && mkdir -p /tmp/coverages && chown sv:sv /tmp/coverages

# Install OpenEMR with its automated installer, then seed the patient portal
# (one patient + admin1 portal account + portal enabled) used by the portal
# config, and a TCP root account for SymEx's symbolic_db.
COPY init.sql /tmp/init.sql
COPY portal_seed.sql /tmp/portal_seed.sql
RUN set -eux; \
    sed -i 's/^exit;$//' /app/openemr/contrib/util/installScripts/InstallerAuto.php; \
    service mysql start; \
    for i in $(seq 1 60); do mysqladmin -uroot ping --silent >/dev/null 2>&1 && break; sleep 1; done; \
    php /app/openemr/contrib/util/installScripts/InstallerAuto.php \
        server=127.0.0.1 loginhost=127.0.0.1 iuserpass=admin; \
    mysql -uroot < /tmp/init.sql; \
    mysql -uroot openemr < /tmp/portal_seed.sql; \
    test "$(mysql -uroot -N -e 'SELECT COUNT(*) FROM openemr.users WHERE username="admin" AND active=1')" -ge 1; \
    test "$(mysql -uroot -N -e 'SELECT COUNT(*) FROM openemr.patient_access_onsite')" -ge 1; \
    test "$(mysql -uroot -N -e 'SELECT gl_value FROM openemr.globals WHERE gl_name="portal_onsite_two_enable"')" = "1"; \
    rm -f /tmp/init.sql /tmp/portal_seed.sql; \
    mysqladmin -uroot shutdown; \
    chown -R www-data:www-data /app/openemr; \
    chmod -R 777 /app/openemr/sites/default/documents

# Configs next to the AST; each config dir gets an AST/ symlink to the shared
# tree (SymEx loads AST/ from the directory of its config).
COPY configs/ /home/sv/openemr/
RUN set -eux; \
    mkdir -p /home/sv/openemr/AST; \
    cd /home/sv/openemr/AST; \
    /phpjoern/php2ast -n nodes.csv -r rels.csv /app/openemr; \
    /joern/phpast2cpg nodes.csv rels.csv \
        || echo "WARN: phpast2cpg failed; continuing without cpg_edges.csv"; \
    for d in interface portal; do ln -s ../AST "/home/sv/openemr/$d/AST"; done; \
    chown -R sv:sv /home/sv/openemr

# Empty root password field so `su` / `su - root` works without a password.
RUN passwd -d root

COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

WORKDIR /home/sv/openemr
EXPOSE 80
ENTRYPOINT ["/entrypoint.sh"]
CMD ["sleep", "infinity"]
