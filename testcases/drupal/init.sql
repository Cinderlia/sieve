-- Create the Drupal database and the root user used by
-- sites/default/settings.php and symex_config.json.

CREATE DATABASE IF NOT EXISTS drupal7 DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;

-- settings.php connects as root over TCP with an empty password.
CREATE USER IF NOT EXISTS 'root'@'127.0.0.1' IDENTIFIED WITH mysql_native_password BY '';
GRANT ALL PRIVILEGES ON *.* TO 'root'@'127.0.0.1' WITH GRANT OPTION;

FLUSH PRIVILEGES;
