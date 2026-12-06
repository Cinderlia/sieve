CREATE DATABASE IF NOT EXISTS xvwa;

CREATE USER IF NOT EXISTS 'xvwa'@'localhost' IDENTIFIED BY 'xvwa';
CREATE USER IF NOT EXISTS 'xvwa'@'127.0.0.1' IDENTIFIED BY 'xvwa';
GRANT ALL PRIVILEGES ON xvwa.* TO 'xvwa'@'localhost';
GRANT ALL PRIVILEGES ON xvwa.* TO 'xvwa'@'127.0.0.1';

-- symex_config.json connects as root over TCP, which needs this account.
CREATE USER IF NOT EXISTS 'root'@'127.0.0.1' IDENTIFIED WITH mysql_native_password BY '';
GRANT ALL PRIVILEGES ON *.* TO 'root'@'127.0.0.1' WITH GRANT OPTION;

FLUSH PRIVILEGES;
