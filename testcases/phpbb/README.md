# phpBB 3.3.0 test container

An out-of-the-box [phpBB 3.3.0](https://github.com/phpbb/phpbb) board on the PHP 7.3
runtime image, driven by the configurations that Witcher's crawler and SymEx use
for this target.

Like the other test images, this one is ready to fuzz: the forum database is
created during the build by phpBB's own CLI installer, the board is configured
the same way as the reference environment, and `/home/sv/phpbb` holds the project
with its configurations and an AST tree.

## Contents

| File | Purpose |
| --- | --- |
| `Dockerfile` | Builds the image: application from the 3.3.0 zip, CLI install, PHP/Apache setup, project directory, AST |
| `phpBB-3.3.0.zip` | Upstream release archive (8,240,400 bytes, sha256 `5d01d12961ed9b67d87ce2408cdefbbe8e6f00f24cbc75ce10d410f473179b86`) |
| `install.yml` | Board configuration for the CLI installer (`install/phpbbcli.php`) |
| `configs/` | Project configurations for Witcher plus the URL list for the crawler |
| `phpbb.conf` | Apache `Alias /phpbb` and PHP handler for the board |
| `init.sql` | Creates the `phpbb` database and the TCP `root@127.0.0.1` account used by SymEx |
| `entrypoint.sh` | Starts MySQL, Apache and Xvfb, then waits |

## Build

Build the sieve base images first, if they are not present:

```console
$ docker/build.sh
```

The build is fully offline: the source archive, the installer configuration and
the Witcher configurations all ship in this directory.

```console
$ docker build -t sieve/phpbb -f testcases/phpbb/Dockerfile testcases/phpbb
```

The build runs phpBB's CLI installer (`install/phpbbcli.php install
/tmp/install.yml`), sets the board cookie name to `phpbb3_naghg` (the name the
reference board uses), removes the `install/` directory and finishes by writing
the AST.

## Run

`8080` is the port used in the examples elsewhere in this repository:

```bash
docker run -d --name phpbb --privileged --shm-size=2g \
    -p 8080:80 sieve/phpbb
```

Nothing needs to be installed: the board, the database and the project are all
created during the build.

| Service | URL |
| --- | --- |
| Board index | http://localhost:8080/phpbb/ |
| Login | http://localhost:8080/phpbb/ucp.php?mode=login |
| Administration control panel | http://localhost:8080/phpbb/adm/ |
| MySQL (TCP) | `127.0.0.1:3306`, user `root`, empty password, database `phpbb` |

Test account:

| Account | Place |
| --- | --- |
| `admin` / `admin123` | board and administration control panel |

## Project directory

`/home/sv/phpbb` is the working directory for Witcher and the same shape as the
other test containers:

```
/home/sv/phpbb/
├── AST/                       # nodes.csv, rels.csv (cpg_edges.csv best effort)
├── witcher_config.json
├── initial_url_config.json
└── symex_config.json
```

Run a fuzzing job the same way as documented in the repository root `README.md`:

```bash
docker exec -it phpbb su - sv
cd phpbb
ls     # configurations and AST
```

The configurations keep the test name from the reference install
(`phpbb_slice_test`); the only values changed are `ld_library_path` and
`afl_preload`, which point at `/wclibs`.

## Notes

- The installer configures the board as if it were served from
  `http://127.0.0.1:80/phpbb`, which is the address the fuzzer running inside
  the container uses. When browsing from another machine use the published port
  from the table above.
- The login form is protected by a form token tied to the session and to the
  page's rendering time; submitting the form in the same second the page was
  rendered is rejected as "The submitted form was invalid". Browsers are well
  above that, so the form works normally; a scripted client should wait a
  moment between loading the page and submitting it.
- The reference `witcher_config.json` names the login cookie only
  (`phpbb3_naghg_sid`, no value); the crawler has to log in to obtain a real
  session, exactly as it does in the reference environment.
- `table_prefix` is `phpbb_` (the reference board uses `phpbb_123_`); the cookie
  name and account were aligned with the reference so that the crawler's login
  sequence and the configurations' login cookie match it.
