# DAS (Online Doctor Appointment System) testcase image.
#
# Source: testcases/das/das.zip (the same tree the Witcher experiments used,
# with assets/conn/dbconnect.php already pointed at 127.0.0.1/das/das/das).
# The install steps follow interpreter-targets/doctorappt/Dockerfile: apache +
# mysql, das.sql, and the lib_mysqludf_sys sys_exec() plugin used by the
# CVE-2020-29283 SQL injection.
#
#   docker build -t sieve/das -f testcases/das/Dockerfile testcases/das
#
# The base image must exist locally: docker/build.sh builds sieve/php7run.

FROM sieve/php7run

ARG DAS_SHA256=5685cd99dbdb92bca25cb6bda0f56e72878ee505ab651543d9ec32f6bf0c8464

ENV DEBIAN_FRONTEND=noninteractive

# --- application source (offline: shipped in the build context) -------------
COPY das.zip /tmp/das.zip
RUN set -eux; \
    echo "${DAS_SHA256}  /tmp/das.zip" | sha256sum -c -; \
    mkdir -p /app; \
    python3 -m zipfile -e /tmp/das.zip /app; \
    rm -f /tmp/das.zip; \
    chown -R www-data:www-data /app/das

# --- apache alias -----------------------------------------------------------
COPY das.conf /etc/apache2/conf-available/das.conf
RUN set -eux; \
    a2enconf das >/dev/null; \
    a2enmod rewrite >/dev/null

# --- lib_mysqludf_sys: sys_exec/sys_eval used by the SQLi CVE --------------
COPY lib_mysqludf_sys/lib_mysqludf_sys.so /usr/lib/mysql/plugin/
COPY lib_mysqludf_sys/lib_mysqludf_sys.sql /tmp/lib_mysqludf_sys.sql

# --- database: das schema + data, root@127.0.0.1 for symex, UDF functions ---
COPY init.sql /tmp/init.sql
RUN set -eux; \
    service mysql start; \
    for i in $(seq 1 30); do \
        mysqladmin ping --silent >/dev/null 2>&1 && break; \
        sleep 1; \
    done; \
    mysql -uroot < /tmp/init.sql; \
    mysql -uroot < /app/das/das.sql; \
    mysql -uroot < /tmp/lib_mysqludf_sys.sql; \
    test "$(mysql -uroot -N -e 'SELECT COUNT(*) FROM das.doctor')" -ge 1; \
    test -n "$(mysql -uroot -N -e 'SELECT sys_eval("id")')"; \
    mysqladmin -uroot shutdown; \
    rm -f /tmp/init.sql /tmp/lib_mysqludf_sys.sql

# --- working directory: two config sets (doctor/patient) + shared AST -------
# SymEx resolves AST/ relative to the directory holding the active config, so
# both endpoint directories link back to the shared /home/sv/das/AST.
COPY configs/doctor /home/sv/das/doctor
COPY configs/patient /home/sv/das/patient
RUN set -eux; \
    mkdir -p /home/sv/das/AST; \
    cd /home/sv/das/AST; \
    /phpjoern/php2ast -n nodes.csv -r rels.csv /app/das; \
    /joern/phpast2cpg nodes.csv rels.csv; \
    ln -sfn ../AST /home/sv/das/doctor/AST; \
    ln -sfn ../AST /home/sv/das/patient/AST; \
    chown -R sv:sv /home/sv/das

# codecov_conversion.py merges coverages into /tmp/coverages.
RUN mkdir -p /tmp/coverages && chown sv:sv /tmp/coverages

# Empty root password field so `su` / `su - root` works without a password.
RUN passwd -d root

COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

WORKDIR /home/sv/das
EXPOSE 80
ENTRYPOINT ["/entrypoint.sh"]
CMD ["sleep", "infinity"]
