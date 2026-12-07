# rConfig 3.9.2 test container

An out-of-the-box [rConfig 3.9.2](https://github.com/rconfig/rconfig) installation on
the PHP 7.3 runtime image, driven by the configurations that Witcher's crawler and
SymEx use for this target.

Like the other test images, this one is ready to fuzz: the database is created
during the build from rConfig's own installer SQL (`www/install/rconfig.sql`),
the installer is removed afterwards, and `/home/sv/rconfig` holds the project
with its configurations and an AST tree.

## Contents

| File | Purpose |
| --- | --- |
| `Dockerfile` | Builds the image: application from the 3.9.2 archive, database install, PHP/Apache setup, project directory, AST |
| `rconfig-3.9.2.zip` | Source archive used by the reference environment (1,732,926 bytes, sha256 `55d104b1f7084948284d828f0113947dd102beec959d334139da111667c0299f`) |
| `configs/` | Project configurations for Witcher plus the URL list for the crawler |
| `rconfig.conf` | Apache `Alias /rconfig` and PHP handler for the application |
| `init.sql` | Creates the `rconfig38` database and the TCP `root@127.0.0.1` account used by SymEx |
| `entrypoint.sh` | Starts MySQL, Apache and Xvfb, then waits |

## Build

Build the sieve base images first, if they are not present:

```console
$ docker/build.sh
```

The build is fully offline: the source archive, the installer SQL and the
Witcher configurations all ship in this directory.

```console
$ docker build -t sieve/rconfig -f testcases/rconfig/Dockerfile testcases/rconfig
```

The bundled installer SQL targets a database named `DATABASE_NAME`; the build
rewrites it to `rconfig38` and imports it. It creates 23 tables and the `admin`
user, and the `www/install/` directory is deleted afterwards.

## Run

`8080` is the port used in the examples elsewhere in this repository:

```bash
docker run -d --name rconfig --privileged --shm-size=2g \
    -p 8080:80 sieve/rconfig
```

Nothing needs to be installed: the application, the database and the project are
all created during the build.

| Service | URL |
| --- | --- |
| Web UI | http://localhost:8080/rconfig/www/ |
| Login | http://localhost:8080/rconfig/www/login.php |
| Dashboard | http://localhost:8080/rconfig/www/dashboard.php |
| MySQL (TCP) | `127.0.0.1:3306`, user `root`, empty password, database `rconfig38` |

Test account:

| Account | Place |
| --- | --- |
| `admin` / `admin` | rConfig web UI |

## Project directory

`/home/sv/rconfig` is the working directory for Witcher and the same shape as the
other test containers:

```
/home/sv/rconfig/
├── AST/                       # nodes.csv, rels.csv, cpg_edges.csv
├── witcher_config.json
├── initial_url_config.json
└── symex_config.json
```

Run a fuzzing job the same way as documented in the repository root `README.md`:

```bash
docker exec -it rconfig su - sv
cd rconfig
ls     # configurations and AST
```

The configurations keep the test name from the reference install
(`rconfig_slice-test`); the only values changed are `ld_library_path` and
`afl_preload`, which point at `/wclibs`.

## Notes

- The application is served from `/app/rconfig` under the `/rconfig` prefix
  (`http://127.0.0.1/rconfig/www/...`), which is the address used by the
  configurations and by the fuzzer running inside the container. When browsing
  from another machine use the published port from the table above.
- `config/config.inc.php` keeps the database settings of the reference
  environment: database `rconfig38`, user `root`, empty password, application
  paths under `/app/rconfig`.
- The login form posts to `www/lib/crud/userprocess.php`; the redirect target is
  the referrer stored in the session, so a client that first requests
  `dashboard.php` gets `Location: /rconfig/www/dashboard.php`, which is what the
  `direct` configuration expects. Login sets the `cookname` and `cookid`
  cookies.
