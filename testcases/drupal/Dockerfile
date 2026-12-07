# Build Drupal 7.56 on top of Sieve's PHP 7.3 runtime.
FROM sieve/php7run

# Official Drupal 7.56 archive (2017-06-21).
ARG DRUPAL_ZIP_SHA256=f25f238666e2130d3a7f8e6aa0c299f5e71c29e3b3fb0348a542186adf071988

COPY drupal-7.56.zip /tmp/drupal-7.56.zip

RUN echo "${DRUPAL_ZIP_SHA256}  /tmp/drupal-7.56.zip" | sha256sum -c - \
 && cd /app \
 && unzip -q /tmp/drupal-7.56.zip \
 && mv /app/drupal-7.56 /app/drupal-7 \
 && rm -f /tmp/drupal-7.56.zip \
 && chown -R www-data:www-data /app/drupal-7

# Installed settings.php from the reference instance (db drupal7 as root,
# hash salt, no base_url override so URLs follow the request).
COPY settings.php /app/drupal-7/sites/default/settings.php
RUN mkdir -p /app/drupal-7/sites/default/files \
 && chown -R www-data:www-data /app/drupal-7/sites/default \
 && chmod 644 /app/drupal-7/sites/default/settings.php \
 && chmod 777 /app/drupal-7/sites/default/files

# Apache vhost: serve under /drupal-7 (same as the reference environment).
COPY drupal.conf /etc/apache2/conf-available/drupal-7.conf
RUN a2enconf drupal-7

# Database: create it, then import the reference dump (74 tables, admin/admin).
COPY init.sql /tmp/init.sql
COPY drupal.sql /tmp/drupal.sql
RUN service mysql start \
 && for i in $(seq 1 30); do mysqladmin ping --silent >/dev/null 2>&1 && break; sleep 1; done \
 && mysql -uroot < /tmp/init.sql \
 && mysql -uroot drupal7 < /tmp/drupal.sql \
 && test "$(mysql -uroot -N -e 'SELECT COUNT(*) FROM drupal7.users WHERE uid=1')" -ge 1 \
 && rm -f /tmp/init.sql /tmp/drupal.sql \
 && mysqladmin -uroot shutdown

# Configs next to the AST; SymEx loads AST/ from the config directory.
COPY configs/ /home/sv/drupal/
RUN mkdir -p /home/sv/drupal/AST; \
    cd /home/sv/drupal/AST; \
    /phpjoern/php2ast -n nodes.csv -r rels.csv /app/drupal-7; \
    /joern/phpast2cpg nodes.csv rels.csv; \
    chown -R sv:sv /home/sv/drupal

# codecov_conversion.py merges coverages into /tmp/coverages.
RUN mkdir -p /tmp/coverages && chown sv:sv /tmp/coverages

# Empty root password field so `su` / `su - root` works without a password.
RUN passwd -d root

COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

WORKDIR /home/sv/drupal
EXPOSE 80
ENTRYPOINT ["/entrypoint.sh"]
CMD ["sleep", "infinity"]
