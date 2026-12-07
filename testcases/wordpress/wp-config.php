<?php
/**
 * WordPress 4.9.30 configuration for the Sieve test container.
 *
 * The database matches the reference environment (database `wordpress`, user
 * `root`, empty password). WP_HOME/WP_SITEURL follow the request host so the
 * image can be browsed on any port, while a request that carries the reference
 * host (172.28.8.69:8080) reproduces the reference install exactly, including
 * the logged-in cookie name expected by the Witcher configuration.
 */

// ** MySQL settings ** //
define( 'DB_NAME', 'wordpress' );
define( 'DB_USER', 'root' );
define( 'DB_PASSWORD', '' );
define( 'DB_HOST', '127.0.0.1' );
define( 'DB_CHARSET', 'utf8' );
define( 'DB_COLLATE', '' );

/**#@+
 * Authentication unique keys and salts (fixed to keep builds reproducible).
 */
define( 'AUTH_KEY',         'XZb1u1l2hDQbBq3nGn7tBxW0rCJbYq6h4oPpFfEwYx0D6v1v1c' );
define( 'SECURE_AUTH_KEY',  'aJ6r2eO4KkQz3m9pV7cV1sXy0T5nD8wW2tL4yB6q8d0f1g3h5j' );
define( 'LOGGED_IN_KEY',    'Qw3eR5t7y9u1i2o4p6a8s0d2f4g6h8j0k2l4z6x8c0v2b4n6m8q' );
define( 'NONCE_KEY',        'Zx9c8v7b6n5m4q3w2e1r0t9y8u7i6o5p4a3s2d1f0g9h8j7k6l5' );
define( 'AUTH_SALT',        'Lk4j3h2g1f0d9s8a7p6o5i4u3y2t1r0e9w8q7z6x5c4v3b2n1m0' );
define( 'SECURE_AUTH_SALT', 'Mn5b4v3c2x1z0q9w8e7r6t5y4u3i2o1p0a9s8d7f6g5h4j3k2l1' );
define( 'LOGGED_IN_SALT',   'Po6i5u4y3t2r1e0w9q8z7x6c5v4b3n2m1l0k9j8h7g6f5d4s3a2' );
define( 'NONCE_SALT',       'Qp7o6i5u4y3t2r1e0w9q8z7x6c5v4b3n2m1l0k9j8h7g6f5d4' );

$table_prefix = 'wp_';

// The reference install has this address as its site URL.
$__wp_host = isset( $_SERVER['HTTP_HOST'] ) ? $_SERVER['HTTP_HOST'] : '172.28.8.69:8080';
define( 'WP_HOME',    'http://' . $__wp_host . '/wordpress' );
define( 'WP_SITEURL', 'http://' . $__wp_host . '/wordpress' );
define( 'FS_METHOD', 'direct' );

define( 'WP_DEBUG', false );

/* That's all, stop editing! Happy blogging. */

/** Absolute path to the WordPress directory. */
if ( ! defined( 'ABSPATH' ) ) {
	define( 'ABSPATH', dirname( __FILE__ ) . '/' );
}

/** Sets up WordPress vars and included files. */
require_once( ABSPATH . 'wp-settings.php' );
