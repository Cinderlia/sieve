# Drupal 7 testcase (v7.56)

An OOTB (out-of-the-box) container for the Drupal 7 test case: Sieve's PHP 7.3
runtime with Drupal 7.56 installed, configured and prepped for running the
project (configs + AST are already in place, database preloaded).

The source is the official `drupal-7.56.zip` (3,794,615 bytes, sha256
`f25f238666e2130d3a7f8e6aa0c299f5e71c29e3b3fb0348a542186adf071988`, release
2017-06-21).  It ships in this directory and is installed offline at build
time.

## Contents

| Path | Purpose |
| --- | --- |
| `Dockerfile` | Builds `sieve/drupal` on top of `sieve/php7run`. |
| `drupal-7.56.zip` | Drupal 7.56 source (installed to `/app/drupal-7`). |
| `drupal.conf` | Apache alias `/drupal-7` -> `/app/drupal-7`. |
| `settings.php` | Installed `sites/default/settings.php` (db `drupal7` as root, hash salt). |
| `init.sql` | Creates the database and `root`@`127.0.0.1` (empty password) for the settings and SymEx. |
| `drupal.sql` | Database dump from the installed reference instance (74 tables). |
| `entrypoint.sh` | Starts MySQL, Apache and Xvfb when the container starts. |
| `configs/` | Witcher/SymEx/initial-url configs (copied to `/home/sv/drupal/`). |

The image contains:

- `/app/drupal-7` — Drupal 7.56, database `drupal7` already imported
- `/home/sv/drupal/AST` — pre-generated AST (`nodes.csv`, `rels.csv`, `cpg_edges.csv`)
- `/home/sv/drupal/` — the three configs next to `AST/`

## Build

Build the sieve base images first, if they are not present:

```console
$ docker/build.sh
```

The build is fully offline: the source archive, the database dump and the
configurations all ship in this directory.

```console
$ docker build -t sieve/drupal -f testcases/drupal/Dockerfile testcases/drupal
```

## Run

```console
$ docker run -d --name drupal --privileged --shm-size=2g \
      -p 8080:80 sieve/drupal
```

Open <http://127.0.0.1:8080/drupal-7/> — log in at `/drupal-7/user` with
`admin` / `admin`.

## Fuzzing

```console
$ docker exec -it drupal su - sv     # activates the sieve virtualenv
$ cd /home/sv/drupal
```

The directory holds a self-contained `witcher_config.json`,
`symex_config.json` and `initial_url_config.json`; run
`p -c witcher_config.json` from there.  The `testname` is `drupal_slice_tesg`
(spelled like that in the reference config), the app dir is `/app/drupal-7`
and the SymEx engine loads `AST/` from the config directory.

## Notes

- The configs were copied from the reference environment and only adjusted for
  the container: `/symlibs` -> `/wclibs` (ld_library_path and afl_preload).
- Drupal's session cookie is `SESS` + sha256(`127.0.0.1/drupal-7`)[:32], so the
  `positiveHeaders` cookie in `witcher_config.json`
  (`SESSf7258cd080458443a86d6ced81342935`) only matches when the site is
  reached as `http://127.0.0.1/drupal-7/` (port 80 inside the container).
- `loginSessionCookie` carries just the cookie name (no `=` value), so Witcher
  logs in through the form with `form_build_id` taken from the login block.
- The database credentials in `settings.php` are `root` / empty password over
  TCP (`127.0.0.1`); the same account is used by `symex_config.json`.
