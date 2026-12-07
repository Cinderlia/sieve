# MaxSite CMS testcase (v108)

An OOTB (out-of-the-box) container for the MaxSite CMS test case: Sieve's
PHP 7.3 runtime with MaxSite CMS v108 installed, configured and prepped for
running the project (configs + AST are already in place, database preloaded).

The source is the official `cms-108.zip` (6,172,099 bytes, sha256
`0316583241e360d1691fc12249ba1670f13a9e8b746e37730894f5d60fcd0cde`,
upstream commit `f188e23bc141f7b61954fe1d5e65f22a28ee25ac`, release
2021-05-07).  It ships in this directory and is installed offline at build
time.

## Contents

| Path | Purpose |
| --- | --- |
| `Dockerfile` | Builds `sieve/maxsite` on top of `sieve/php7run`. |
| `cms-108.zip` | MaxSite CMS v108 source (installed to `/app/maxsite`). |
| `maxsite.conf` | Apache alias `/maxsite` -> `/app/maxsite`. |
| `database.php` | `application/config/database.php` (db `maxsite`, user `maxsite`). |
| `mso_config.php` | `application/maxsite/mso_config.php` (secret key filled in). |
| `htaccess.txt` | Installed `.htaccess` (rewrites installed under `/maxsite/`). |
| `init.sql` | Creates the database, the `maxsite` user and `root`@`127.0.0.1` (empty password) for SymEx. |
| `maxsite.sql` | Database dump from the installed reference instance (10 tables). |
| `entrypoint.sh` | Starts MySQL, Apache and Xvfb when the container starts. |
| `configs/` | Witcher/SymEx/initial-url configs (copied to `/home/sv/maxsite/`). |

The image contains:

- `/app/maxsite` — MaxSite CMS v108, database `maxsite` already imported
- `/home/sv/maxsite/AST` — pre-generated AST (`nodes.csv`, `rels.csv`, `cpg_edges.csv`)
- `/home/sv/maxsite/` — the three configs next to `AST/`

## Build

Build the sieve base images first, if they are not present:

```console
$ docker/build.sh
```

The build is fully offline: the source archive, the database dump and the
configurations all ship in this directory.

```console
$ docker build -t sieve/maxsite -f testcases/maxsite/Dockerfile testcases/maxsite
```

## Run

```console
$ docker run -d --name maxsite --privileged --shm-size=2g \
      -p 8080:80 sieve/maxsite
```

Open <http://127.0.0.1:8080/maxsite/> — log in with `admin` / `admin123`
(the login form posts to `/maxsite/login`).

## Fuzzing

```console
$ docker exec -it maxsite su - sv    # activates the sieve virtualenv
$ cd /home/sv/maxsite
```

The directory holds a self-contained `witcher_config.json`,
`symex_config.json` and `initial_url_config.json`; run
`p -c witcher_config.json` from there.  The `testname` is
`maxsite_slice_test`, the app dir is `/app/maxsite` and the SymEx engine loads
`AST/` from the config directory.

## Notes

- The configs were copied from the reference environment and only adjusted for
  the container: `/symlibs` -> `/wclibs` (ld_library_path and afl_preload).
- `loginSessionCookie` is just `ci_session` (no preset value), so Witcher logs
  in through the form in `request_crawler`/`direct`; the CSRF field
  `flogin_session_id` and the redirect target are carried in `postData`.
- MaxSite CMS is CodeIgniter-based: it serves from `index.php` through the
  `.htaccess` rewrite rules, and its `base_url` is derived from the request, so
  the same image works on any host/port.
