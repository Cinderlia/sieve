# WordPress 4.9.30 test container

An out-of-the-box [WordPress 4.9.30](https://wordpress.org/wordpress-4.9.30.tar.gz)
site on the PHP 7.3 runtime image, driven by the configurations that Witcher's
crawler and SymEx use for this target.

Like the other test images, this one is ready to fuzz: the database is created
during the build, WordPress is installed through its own installer with the
`admin` account, and `/home/sv/wordpress` holds the project with its
configurations and an AST tree.

## Contents

| File | Purpose |
| --- | --- |
| `Dockerfile` | Builds the image: application from the 4.9.30 archive, WordPress install, PHP/Apache setup, project directory, AST |
| `wordpress-4.9.30.tar.gz` | Upstream release archive (8,630,889 bytes, sha256 `dd48276f668583ee339e2340a38e65742a1d6936fb8ad7c229443214d17de209`) |
| `wp-config.php` | Database settings, fixed salts, and the site-URL handling described below |
| `configs/` | Project configurations for Witcher plus the URL list for the crawler |
| `wordpress.conf` | Apache `Alias /wordpress` and PHP handler for the site |
| `init.sql` | Creates the `wordpress` database and the TCP `root@127.0.0.1` account used by SymEx |
| `entrypoint.sh` | Starts MySQL, Apache and Xvfb, then waits |

## Build

Build the sieve base images first, if they are not present:

```console
$ docker/build.sh
```

The build is fully offline: the source archive, the configuration and the
Witcher configurations all ship in this directory.

```console
$ docker build -t sieve/wordpress -f testcases/wordpress/Dockerfile testcases/wordpress
```

The build installs the site through `wp-admin/install.php?step=2` (title
`WordPress`, user `admin`, password `admin`), then checks that the instance is
installed and shuts the services down.

## Run

`8080` is the port used in the examples elsewhere in this repository:

```bash
docker run -d --name wordpress --privileged --shm-size=2g \
    -p 8080:80 sieve/wordpress
```

Nothing needs to be installed: the site, the database and the project are all
created during the build.

| Service | URL |
| --- | --- |
| Site | http://localhost:8080/wordpress/ |
| Login | http://localhost:8080/wordpress/wp-login.php |
| Administration | http://localhost:8080/wordpress/wp-admin/ |
| MySQL (TCP) | `127.0.0.1:3306`, user `root`, empty password, database `wordpress` |

Test account:

| Account | Place |
| --- | --- |
| `admin` / `admin` | WordPress site and administration |

## Project directory

`/home/sv/wordpress` is the working directory for Witcher and the same shape as
the other test containers:

```
/home/sv/wordpress/
├── AST/                       # nodes.csv, rels.csv (cpg_edges.csv best effort)
├── witcher_config.json
├── initial_url_config.json
└── symex_config.json
```

Run a fuzzing job the same way as documented in the repository root `README.md`:

```bash
docker exec -it wordpress su - sv
cd wordpress
ls     # configurations and AST
```

The configurations keep the test name and the reference values from the
reference install (`wordpress_slice_test`, `base_url
http://172.28.8.69:8080/wordpress`); the only values changed are
`ld_library_path` and `afl_preload`, which point at `/wclibs`.

## Notes

- `wp-config.php` derives `WP_HOME` and `WP_SITEURL` from the request host, so
  the container can be browsed on any published port. The instance was
  installed with the reference host (`172.28.8.69:8080`), and the database's
  `siteurl`/`home` options keep that address; a request with that host produces
  exactly the reference behaviour.
- The login cookie name is WordPress's `wordpress_logged_in_<md5(siteurl)>`; for
  the reference host it is `wordpress_logged_in_7723bbe0235aa5cd6ce96b3ca4bf2645`,
  which is the name the `direct` configuration's `positiveHeaders` expects. On
  another host the cookie name follows that host's URL, while the session works
  the same way.
- The `direct` request posts to `wp-login.php` with `testcookie=1`; a client
  must first load `wp-login.php` so the test cookie is set, as the reference
  configuration's `base_url` and crawler form do.
