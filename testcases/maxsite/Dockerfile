# MaxSite CMS v108 testcase: Sieve's PHP 7.3 runtime + Apache + MySQL with
# MaxSite CMS installed under /app/maxsite, database preloaded and the AST
# already generated.
FROM sieve/php7run

# Official cms-108.zip (release 2021-05-07, commit f188e23bc141f7b61954fe1d5e65f22a28ee25ac).
ARG CMS_ZIP_SHA256=0316583241e360d1691fc12249ba1670f13a9e8b746e37730894f5d60fcd0cde

COPY cms-108.zip /tmp/cms-108.zip

RUN echo "${CMS_ZIP_SHA256}  /tmp/cms-108.zip" | sha256sum -c - \
 && cd /app \
 && unzip -q /tmp/cms-108.zip \
 && mv /app/cms-108 /app/maxsite \
 && rm -f /tmp/cms-108.zip \
 && chown -R www-data:www-data /app/maxsite

# Installed-configuration files from the reference instance.
COPY database.php /app/maxsite/application/config/database.php
COPY mso_config.php /app/maxsite/application/maxsite/mso_config.php
COPY htaccess.txt /app/maxsite/.htaccess
RUN chown www-data:www-data /app/maxsite/application/config/database.php \
                        /app/maxsite/application/maxsite/mso_config.php \
                        /app/maxsite/.htaccess

# Apache vhost: serve under /maxsite (Same as the reference environment).
COPY maxsite.conf /etc/apache2/conf-available/maxsite.conf
RUN a2enconf maxsite

# Database: create the DB/user, then import the reference dump.
COPY init.sql /tmp/init.sql
COPY maxsite.sql /tmp/maxsite.sql
RUN service mysql start \
 && for i in $(seq 1 30); do mysqladmin ping --silent >/dev/null 2>&1 && break; sleep 1; done \
 && mysql -uroot < /tmp/init.sql \
 && mysql -uroot maxsite < /tmp/maxsite.sql \
 && test "$(mysql -uroot -N -e 'SELECT COUNT(*) FROM maxsite.mso_users')" -ge 1 \
 && rm -f /tmp/init.sql /tmp/maxsite.sql \
 && mysqladmin -uroot shutdown

# Configs next to the AST; SymEx loads AST/ from the config directory.
COPY configs/ /home/sv/maxsite/
RUN mkdir -p /home/sv/maxsite/AST; \
    cd /home/sv/maxsite/AST; \
    /phpjoern/php2ast -n nodes.csv -r rels.csv /app/maxsite; \
    /joern/phpast2cpg nodes.csv rels.csv; \
    chown -R sv:sv /home/sv/maxsite

# codecov_conversion.py merges coverages into /tmp/coverages.
RUN mkdir -p /tmp/coverages && chown sv:sv /tmp/coverages

# Empty root password field so `su` / `su - root` works without a password.
RUN passwd -d root

COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

WORKDIR /home/sv/maxsite
EXPOSE 80
ENTRYPOINT ["/entrypoint.sh"]
CMD ["sleep", "infinity"]
