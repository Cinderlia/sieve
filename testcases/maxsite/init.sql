-- Create the MaxSite database and users used by application/config/database.php
-- and symex_config.json. The schema itself is loaded from maxsite.sql.

CREATE DATABASE IF NOT EXISTS maxsite DEFAULT CHARACTER SET latin1 COLLATE latin1_swedish_ci;

CREATE USER IF NOT EXISTS 'maxsite'@'localhost' IDENTIFIED BY 'maxsite';
CREATE USER IF NOT EXISTS 'maxsite'@'127.0.0.1' IDENTIFIED BY 'maxsite';
GRANT ALL PRIVILEGES ON maxsite.* TO 'maxsite'@'localhost';
GRANT ALL PRIVILEGES ON maxsite.* TO 'maxsite'@'127.0.0.1';

-- symex_config.json connects to 127.0.0.1 as root with an empty password.
CREATE USER IF NOT EXISTS 'root'@'127.0.0.1' IDENTIFIED WITH mysql_native_password BY '';
GRANT ALL PRIVILEGES ON *.* TO 'root'@'127.0.0.1' WITH GRANT OPTION;

FLUSH PRIVILEGES;
