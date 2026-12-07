# OOTB osCommerce 2.4.2 container for Witcher.
#
# The metadata and configuration that the interactive installer would
# normally generate (catalog/includes/OSC/Conf/global.php and the two
# Sites/*/site_conf.php files) are shipped in conf/, and the database is
# restored from oscommerce2.sql, so the image boots straight into a
# working store and admin panel.
FROM sieve/php7run

ARG OSCOMMERCE_ZIP=/tmp/oscommerce-2.4.2beta.zip

COPY oscommerce-2.4.2beta.zip /tmp/oscommerce-2.4.2beta.zip
COPY conf/ /tmp/oscommerce-conf/

# Extract the application, then overwrite the files the interactive installer
# would have generated (global.php and the two site_conf.php files).
RUN cd /app \
    && rm -rf /app/oscommerce2 \
    && unzip -q /tmp/oscommerce-2.4.2beta.zip -d /app \
    && rm -f /tmp/oscommerce-2.4.2beta.zip \
    && ls /app/oscommerce2/catalog/index.php >/dev/null \
    && cp /tmp/oscommerce-conf/global.php /app/oscommerce2/catalog/includes/OSC/Conf/global.php \
    && cp /tmp/oscommerce-conf/shop_site_conf.php /app/oscommerce2/catalog/includes/OSC/Sites/Shop/site_conf.php \
    && cp /tmp/oscommerce-conf/admin_site_conf.php /app/oscommerce2/catalog/includes/OSC/Sites/Admin/site_conf.php \
    && rm -rf /tmp/oscommerce-conf \
    && chown -R www-data:www-data /app/oscommerce2

COPY oscommerce.conf /etc/apache2/conf-available/oscommerce.conf
RUN a2enconf oscommerce >/dev/null && apache2ctl configtest

# Uploads in the store admin can be larger than the PHP defaults allow.
RUN sed -i \
        -e 's|^;*upload_max_filesize =.*|upload_max_filesize = 32M|' \
        -e 's|^;*post_max_size =.*|post_max_size = 32M|' \
        -e 's|^;*memory_limit =.*|memory_limit = 512M|' \
        /usr/local/lib/php.ini \
    && grep -qx 'upload_max_filesize = 32M' /usr/local/lib/php.ini \
    && grep -qx 'post_max_size = 32M' /usr/local/lib/php.ini

COPY init.sql /tmp/init.sql
COPY oscommerce2.sql /tmp/oscommerce2.sql
RUN service mysql start \
    && for i in $(seq 1 60); do mysqladmin -uroot ping >/dev/null 2>&1 && break; sleep 1; done \
    && mysql -uroot < /tmp/init.sql \
    && mysql -uroot oscommerce2 < /tmp/oscommerce2.sql \
    && test "$(mysql -uroot -N -e 'SELECT COUNT(*) FROM oscommerce2.osc_administrators')" -ge 1 \
    && test "$(mysql -uroot -N -e 'SELECT COUNT(*) FROM oscommerce2.osc_configuration')" -ge 300 \
    && mysqladmin -uroot shutdown \
    && rm -f /tmp/init.sql /tmp/oscommerce2.sql

# Pre-generated project directory: configs, plus a shared AST tree.
COPY configs/ /home/sv/oscommerce/
RUN chown -R sv:sv /home/sv/oscommerce \
    && mkdir -p /home/sv/oscommerce/AST \
    && cd /home/sv/oscommerce/AST \
    && /phpjoern/php2ast -n nodes.csv -r rels.csv /app/oscommerce2 >/tmp/ast.log 2>&1 \
    && (/joern/phpast2cpg nodes.csv rels.csv || echo 'WARN: phpast2cpg failed; continuing without cpg_edges.csv') \
    && ln -sfn ../AST /home/sv/oscommerce/oscommerce/AST \
    && ln -sfn ../AST /home/sv/oscommerce/adm/AST \
    && chown -R sv:sv /home/sv/oscommerce

RUN mkdir -p /tmp/coverages && chown sv:sv /tmp/coverages

# The reference setup runs as sv with NOPASSWD sudo; drop the root password
# so `su - root` inside the container works like it does on the desk.
RUN passwd -d root

COPY entrypoint.sh /usr/local/bin/entrypoint-oscommerce.sh
RUN chmod +x /usr/local/bin/entrypoint-oscommerce.sh

WORKDIR /home/sv/oscommerce
EXPOSE 80
ENTRYPOINT ["/usr/local/bin/entrypoint-oscommerce.sh"]
CMD ["sleep", "infinity"]
