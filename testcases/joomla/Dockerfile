# Joomla! 3.7.0 testcase for Sieve.
#
# The container ships an uninstalled Joomla tree at /app/joomla; open the
# browser installer once, then the database is dumped from that installation
# and shipped in the image (same workflow as the other test containers).
# /home/sv/joomla holds the Witcher configs for the front-end (frontend/) and
# the administrator back-end (admin/), both sharing one pre-generated AST.
FROM sieve/php7run

ARG JOOMLA_SHA256=96b709e817be20d9cb23838515d3254c3f33f7cbd4ef0264b4279f75752741aa

# Joomla is installed from the stable full package copied next to this
# Dockerfile, so the build needs no network access.
COPY joomla-3.7.0.zip /tmp/joomla.zip
RUN echo "${JOOMLA_SHA256}  /tmp/joomla.zip" | sha256sum -c - && \
    mkdir -p /app/joomla && \
    python3 -m zipfile -e /tmp/joomla.zip /app/joomla && \
    rm /tmp/joomla.zip && \
    chown -R www-data:www-data /app/joomla

COPY joomla.conf /etc/apache2/conf-available/joomla.conf
RUN a2enconf joomla

# Joomla connects to MySQL over TCP as root with an empty password; the
# installer creates the tables itself, so only the database user is prepared.
COPY init.sql /tmp/init.sql
RUN service mysql start && \
    for i in $(seq 1 60); do \
        mysqladmin ping -uroot >/dev/null 2>&1 && break; \
        sleep 1; \
    done && \
    mysql -uroot < /tmp/init.sql && \
    mysqladmin -uroot shutdown && \
    rm -f /tmp/init.sql

# Witcher configuration (front-end + administrator) and the AST for the
# container layout.  Both config directories point at the shared AST.
COPY configs/ /home/sv/joomla/
RUN mkdir -p /home/sv/joomla/AST && \
    cd /home/sv/joomla/AST && \
    /phpjoern/php2ast -n nodes.csv -r rels.csv /app/joomla && \
    /joern/phpast2cpg nodes.csv rels.csv && \
    ln -s ../AST /home/sv/joomla/frontend/AST && \
    ln -s ../AST /home/sv/joomla/admin/AST && \
    chown -R sv:sv /home/sv/joomla

# Keep the working directories writable by the unprivileged user.
RUN mkdir -p /tmp/coverages && chown sv:sv /tmp/coverages
RUN passwd -d root

COPY entrypoint.sh /sieve-entrypoint.sh
RUN chmod +x /sieve-entrypoint.sh

WORKDIR /home/sv/joomla
EXPOSE 80

# The container is meant to stay up until it is removed.
ENTRYPOINT ["/sieve-entrypoint.sh"]
CMD ["sleep", "infinity"]
