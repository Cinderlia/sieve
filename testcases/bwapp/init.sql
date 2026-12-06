-- bWAPP connects to MySQL as root over TCP (settings.php uses 127.0.0.1),
-- so this account must exist before install.php runs. The bWAPP database
-- itself is created by bWAPP's own installation page.
CREATE USER IF NOT EXISTS 'root'@'127.0.0.1' IDENTIFIED WITH mysql_native_password BY '';
GRANT ALL PRIVILEGES ON *.* TO 'root'@'127.0.0.1' WITH GRANT OPTION;

FLUSH PRIVILEGES;
