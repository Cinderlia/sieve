<?php

# DVWA config for the Sieve testcase image.
# Defaults from DVWA's config.inc.php.dist with a fixed low security level.

$DBMS = 'MySQL';

$_DVWA = array();
$_DVWA[ 'db_server' ]   = '127.0.0.1';
$_DVWA[ 'db_database' ] = 'dvwa';
$_DVWA[ 'db_user' ]     = 'dvwa';
$_DVWA[ 'db_password' ] = 'p@ssw0rd';
$_DVWA[ 'db_port']      = '3306';

# ReCAPTCHA settings
$_DVWA[ 'recaptcha_public_key' ]  = '';
$_DVWA[ 'recaptcha_private_key' ] = '';

# Default security level
$_DVWA[ 'default_security_level' ] = 'low';

# Default locale
$_DVWA[ 'default_locale' ] = 'en';

# Disable authentication
$_DVWA[ 'disable_authentication' ] = false;

define ('MYSQL', 'mysql');
define ('SQLITE', 'sqlite');

# SQLi DB Backend
$_DVWA['SQLI_DB'] = MYSQL;

?>
