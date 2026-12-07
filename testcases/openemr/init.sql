-- OpenEMR runs its own openemr user (created by the installer); this only
-- adds the TCP root account SymEx's symbolic_db uses (see symex_config.json).
CREATE USER IF NOT EXISTS 'root'@'127.0.0.1' IDENTIFIED BY '';
GRANT ALL PRIVILEGES ON *.* TO 'root'@'127.0.0.1' WITH GRANT OPTION;
FLUSH PRIVILEGES;
