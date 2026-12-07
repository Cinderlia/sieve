-- Allow the symbolic execution engine to reach MySQL over TCP as root with an
-- empty password (same convention as the other test containers).
CREATE USER IF NOT EXISTS 'root'@'127.0.0.1' IDENTIFIED WITH mysql_native_password BY '';
GRANT ALL PRIVILEGES ON *.* TO 'root'@'127.0.0.1' WITH GRANT OPTION;
FLUSH PRIVILEGES;

-- The Joomla installer creates its tables in this database; pre-create it so
-- the database step of the installer needs no extra privileges.
CREATE DATABASE IF NOT EXISTS joomla CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
