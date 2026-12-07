# OOTB phpBB 3.3.0 container for Witcher.
#
# The board is installed at build time with phpBB's own CLI installer
# (install/phpbbcli.php) using install.yml, so the image boots into a working
# board with a known administrator account and no web setup step.
FROM sieve/php7run

COPY phpBB-3.3.0.zip /tmp/phpBB-3.3.0.zip
COPY install.yml /tmp/install.yml
COPY phpbb.conf /etc/apache2/conf-available/phpbb.conf

RUN cd /tmp \
    && rm -rf /tmp/phpbb-unzip /app/phpbb \
    && unzip -q /tmp/phpBB-3.3.0.zip -d /tmp/phpbb-unzip \
    && mv /tmp/phpbb-unzip/phpBB3 /app/phpbb \
    && rm -rf /tmp/phpbb-unzip /tmp/phpBB-3.3.0.zip \
    && chown -R www-data:www-data /app/phpbb

COPY init.sql /tmp/init.sql
RUN service mysql start \
    && for i in $(seq 1 60); do mysqladmin -uroot ping >/dev/null 2>&1 && break; sleep 1; done \
    && mysql -uroot < /tmp/init.sql \
    && cd /app/phpbb \
    && php install/phpbbcli.php install /tmp/install.yml > /tmp/install.log 2>&1 \
    && mysql -uroot phpbb -e "UPDATE phpbb_config SET config_value = 'phpbb3_naghg' WHERE config_name = 'cookie_name'" \
    && test "$(mysql -uroot -N -e 'SELECT COUNT(*) FROM phpbb.phpbb_users')" -ge 1 \
    && test "$(mysql -uroot -N -e 'SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = "phpbb"')" -ge 60 \
    && rm -rf /app/phpbb/install \
    && mysqladmin -uroot shutdown \
    && chown -R www-data:www-data /app/phpbb \
    && rm -f /tmp/init.sql /tmp/install.yml /tmp/install.log

RUN a2enconf phpbb >/dev/null && apache2ctl configtest

# Attachments and uploads can be larger than the PHP defaults allow.
RUN sed -i \
        -e 's|^;*upload_max_filesize =.*|upload_max_filesize = 32M|' \
        -e 's|^;*post_max_size =.*|post_max_size = 32M|' \
        -e 's|^;*memory_limit =.*|memory_limit = 512M|' \
        /usr/local/lib/php.ini \
    && grep -qx 'upload_max_filesize = 32M' /usr/local/lib/php.ini \
    && grep -qx 'post_max_size = 32M' /usr/local/lib/php.ini

# Pre-generated project directory: configs, plus a shared AST tree.
COPY configs/ /home/sv/phpbb/
RUN chown -R sv:sv /home/sv/phpbb \
    && mkdir -p /home/sv/phpbb/AST \
    && cd /home/sv/phpbb/AST \
    && /phpjoern/php2ast -n nodes.csv -r rels.csv /app/phpbb >/tmp/ast.log 2>&1 \
    && (/joern/phpast2cpg nodes.csv rels.csv || echo 'WARN: phpast2cpg failed; continuing without cpg_edges.csv') \
    && chown -R sv:sv /home/sv/phpbb

RUN mkdir -p /tmp/coverages && chown sv:sv /tmp/coverages

# The reference setup runs as sv with NOPASSWD sudo; drop the root password
# so `su - root` inside the container works like it does on the desk.
RUN passwd -d root

COPY entrypoint.sh /usr/local/bin/entrypoint-phpbb.sh
RUN chmod +x /usr/local/bin/entrypoint-phpbb.sh

WORKDIR /home/sv/phpbb
EXPOSE 80
ENTRYPOINT ["/usr/local/bin/entrypoint-phpbb.sh"]
CMD ["sleep", "infinity"]
