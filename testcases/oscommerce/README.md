# osCommerce 2.4.2 test container

An out-of-the-box [osCommerce 2.4.2](https://github.com/osCommerce/oscommerce2) store
(v2.4.2beta) on the PHP 7.3 runtime image, driven by the configurations that
Witcher's crawler and SymEx use for this target.

Like the other test images, this one is ready to fuzz: the store database is
already restored, the installer metadata (`global.php`, `Sites/*/site_conf.php`)
is baked in, and `/home/sv/oscommerce` holds the project with its configurations
and an AST tree.

## Contents

| File | Purpose |
| --- | --- |
| `Dockerfile` | Builds the image: application from the 2.4.2beta zip, database restore, PHP/Apache setup, project directory, AST |
| `oscommerce-2.4.2beta.zip` | Upstream release archive (6,134,412 bytes, sha256 `43a0466acdd5b0f440a0377ef3cc7a97b8bfbfe330e749db960dffaa83375a46`) |
| `oscommerce2.sql` | Store database dump taken from a working install (49 tables, `osc_` prefix, users, products, configuration) |
| `conf/` | Installer metadata copied from a working install: `global.php`, `Sites/Shop/site_conf.php`, `Sites/Admin/site_conf.php` (`http_server` set to `http://127.0.0.1`) |
| `configs/` | Project configurations for Witcher (`oscommerce` = store front, `adm` = admin panel), plus the URL lists for the crawler |
| `oscommerce.conf` | Apache `Alias /oscommerce2` and PHP handler for the store |
| `init.sql` | Creates the `oscommerce2` database and the TCP `root@127.0.0.1` account used by SymEx |
| `entrypoint.sh` | Starts MySQL, Apache and Xvfb, then waits |

## Build

Build the sieve base images first, if they are not present:

```console
$ docker/build.sh
```

The build is fully offline: the source archive, the database dump and the
configurations all ship in this directory.

```console
$ docker build -t sieve/oscommerce -f testcases/oscommerce/Dockerfile testcases/oscommerce
```

## Run

`8080` is the port used in the examples elsewhere in this repository:

```bash
docker run -d --name oscommerce --privileged --shm-size=2g \
    -e OSC_HTTP_SERVER=http://localhost:8080 \
    -p 8080:80 sieve/oscommerce
```

`OSC_HTTP_SERVER` is the address the store shows in the links it generates;
set it to the URL you use in the browser. When it is unset the image keeps
`http://127.0.0.1`, which is what the fuzzer running inside the container
needs. Publishing on port 80 of the host makes the two the same:

```bash
docker run -d --name oscommerce --privileged --shm-size=2g -p 80:80 sieve/oscommerce
```

To keep the port private to the host, publish it on the loopback interface
instead:

```bash
docker run -d --name oscommerce --privileged --shm-size=2g \
    -e OSC_HTTP_SERVER=http://127.0.0.1:8090 \
    -p 127.0.0.1:8090:80 sieve/oscommerce
```

Nothing needs to be installed: the store, the database and the project are all
created during the build.

| Service | URL |
| --- | --- |
| Store front | http://localhost:8080/oscommerce2/catalog/ |
| Store admin | http://localhost:8080/oscommerce2/catalog/admin/ |
| MySQL (TCP) | `127.0.0.1:3306`, user `root`, empty password, database `oscommerce2` |

Test accounts (from the restored database):

| Account | Place |
| --- | --- |
| `admin@admin.com` / `admin` | store front |
| `admin` / `admin` | store admin |

## Project directory

`/home/sv/oscommerce` is the working directory for Witcher and the same shape
as the other test containers:

```
/home/sv/oscommerce/
├── AST/                       # nodes.csv, rels.csv (cpg_edges.csv best effort)
├── oscommerce/                # store-front project (witcher/initial_url/symex configs, AST -> ../AST)
└── adm/                       # admin project (witcher/initial_url/symex configs, AST -> ../AST)
```

Run a fuzzing job the same way as documented in the repository root `README.md`:

```bash
docker exec -it oscommerce su - sv
cd oscommerce
ls oscommerce     # configurations
```

The configurations keep the test names from the reference install
(`oscommerce_slice-test` for the store front and `oscommerce_no_sym` for the
admin panel); the only values changed are `ld_library_path` and `afl_preload`,
which point at `/wclibs`.

## Notes

- `oscommerce2.sql` was exported with `--single-transaction --skip-lock-tables
  --no-tablespaces` from the reference install and then loaded without the
  `CREATE DATABASE` statements; `init.sql` creates the database first.
- The two `site_conf.php` files carry `http_server = "http://127.0.0.1"` so
  that links the application generates also resolve inside the container while
  fuzzing; when browsing from another machine use the published port from the
  table above.
