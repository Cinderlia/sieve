# Joomla testcase

An OOTB (out-of-the-box) container for the Joomla test case: Sieve's PHP 7.3
runtime with Joomla 3.7.0 installed and prepped for running the project
(configs + AST are already in place; the database itself is **not** preloaded).

The source is the official `Joomla_3.7.0-Stable-Full_Package.zip`
(12,980,240 bytes, sha256
`96b709e817be20d9cb23838515d3254c3f33f7cbd4ef0264b4279f75752741aa`).
It ships in this directory and is installed offline at build time.

Joomla has **two login endpoints**, so this directory carries two config sets:

| Endpoint | Login page | Account | Config dir |
| --- | --- | --- | --- |
| Frontend | `/joomla/` (user login module) | `admin` / `admin` | `configs/frontend/` |
| Administrator | `/joomla/administrator/` | `admin` / `admin` | `configs/admin/` |

## Contents

| Path | Purpose |
| --- | --- |
| `Dockerfile` | Builds `sieve/joomla` on top of `sieve/php7run`. |
| `joomla-3.7.0.zip` | Joomla 3.7.0 source (installed to `/app/joomla`). |
| `joomla.conf` | Apache alias `/joomla` -> `/app/joomla`. |
| `init.sql` | Creates the empty `joomla` database and `root`@`127.0.0.1` (empty password) for SymEx. |
| `entrypoint.sh` | Starts MySQL, Apache and Xvfb when the container starts. |
| `configs/frontend/` | Frontend end configs (copied to `/home/sv/joomla/frontend/`). |
| `configs/admin/` | Administrator configs (copied to `/home/sv/joomla/admin/`). |

The image contains:

- `/app/joomla` — Joomla 3.7.0 source (not installed yet; run the web installer once)
- `/home/sv/joomla/AST` — pre-generated AST (`nodes.csv`, `rels.csv`, `cpg_edges.csv`)
- `/home/sv/joomla/frontend/`, `/home/sv/joomla/admin/` — config sets, each with
  an `AST` symlink back to `/home/sv/joomla/AST`

## Build

Build the sieve base images first, if they are not present:

```console
$ docker/build.sh
```

The build is fully offline: the source archive, the database dump and the
configurations all ship in this directory.

```console
$ docker build -t sieve/joomla -f testcases/joomla/Dockerfile testcases/joomla
```

## Run and install

```console
$ docker run -d --name joomla --privileged --shm-size=2g \
      -p 8080:80 sieve/joomla
```

Open <http://127.0.0.1:8080/joomla/installation/index.php> and use:

- Database type: MySQLi
- Host: `127.0.0.1`
- User: `root` (empty password)
- Database: `joomla` (already created by `init.sql`)
- Admin account: `admin` / `admin`, and remove the installation directory at
  the end of the wizard.

The frontend and administrator logins work after the wizard has finished.

## Fuzzing

```console
$ docker exec -it joomla su - sv       # activates the sieve virtualenv
$ cd /home/sv/joomla/frontend          # or /home/sv/joomla/admin
```

Each directory holds a self-contained `witcher_config.json`, `symex_config.json`
and `initial_url_config.json`; run `p -c witcher_config.json` from there. The
`testname` is `joomla_slice_test` / `joomla_post_get-re-re`, and the SymEx
engine loads `AST/` from the config directory (hence the symlinks).

## Notes

- The configs were copied from the reference environment and only adjusted for
  the container: `/symlibs` -> `/wclibs`, and the frontend `return` parameter
  was changed from `http://172.28.8.69:8080/joomla/` to
  `http://127.0.0.1/joomla/`.
- `loginSessionCookie` holds a preset session captured from the installed
  instance. With it, Witcher skips the HTTP login entirely (the `direct`
  postData is not used); the CSRF token in `postData` is the matching
  `getFormToken()` value (`md5(Joomla secret + user id + session token)`).
  Sessions are rotated on every fresh login (`$lifetime` = 15 minutes), so if
  the cookie expires a new one has to be captured from a logged-in browser.
