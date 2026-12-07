# DVWA testcase

An OOTB (out-of-the-box) container for the [DVWA](https://github.com/digininja/DVWA)
test case: Sieve's PHP 7.3 runtime with DVWA installed, configured and prepped
for running the project (configs + AST are already in place).

DVWA is pinned to master commit `502ac150ce37c20ca6e04cab7c5ca959f315f2d0`.

## Contents

| Path | Purpose |
| --- | --- |
| `Dockerfile` | Builds `sieve/dvwa` on top of `sieve/php7run`. |
| `config.inc.php` | DVWA config: `security=low`, MySQL `dvwa`/`dvwa`@`127.0.0.1`. |
| `dvwa.conf` | Apache alias `/dvwa` -> `/app/dvwa`. |
| `init.sql` | Creates the `dvwa` database and users at build time. |
| `dvwa.sql` | Dump of a DVWA database installed once (tables, users, low security). |
| `patch_checktoken.py` | Adds `return true;` to `checkToken()`, disabling CSRF tokens. |
| `entrypoint.sh` | Starts MySQL, Apache and Xvfb when the container starts. |
| `configs/` | Project configs; copied to `/home/sv/dvwa/` (witcher, symex, initial_url). |

The image contains:

- `/app/dvwa` — DVWA source
- `/home/sv/dvwa/AST` — pre-generated AST (`nodes.csv`, `rels.csv`, `cpg_edges.csv`)
- `/home/sv/dvwa/*.json` — project configs

DVWA's tables are already installed (`dvwa.sql` is loaded at build time), so the
image is usable on first start — there is no setup step. `setup.php` is still
available if the database ever needs to be reset.

## Build

Build the sieve base images first, if they are not present:

```console
$ docker/build.sh
```

The application source is downloaded during the build, so this step needs
network access. The download `RUN` uses the host network, which requires
`--allow network.host`; when the host can only reach the internet through a
proxy, pass it as a build arg too.

```console
$ export PROXY=http://127.0.0.1:1081
$ docker build --allow network.host \
      --build-arg http_proxy=$PROXY \
      --build-arg https_proxy=$PROXY \
      -t sieve/dvwa -f testcases/dvwa/Dockerfile testcases/dvwa
```

The source is pinned by commit/tag and checked with SHA-256, so every build
unpacks the same tree and runs the same steps.

## Run

```console
$ docker run -d --name dvwa --privileged --shm-size=2g \
      -p 8080:80 sieve/dvwa
```


Open <http://127.0.0.1:8080/dvwa/login.php> with `admin` / `password` — the
database is already installed, so this is enough; security level is `low`.

## Fuzzing

```console
$ docker exec -it dvwa su - sv      # activates the sieve virtualenv
$ cd /home/sv/dvwa
```

## Notes

- `vulnerabilities/api/` uses PHP 8.1 syntax and will fail to parse on this image;
  it is not reachable through the project's web flow. Do not remove it.
- The CSRF patch is in `dvwaPage.inc.php:checkToken()`; the project sends
  requests without `user_token`.
- The database is preloaded from `dvwa.sql`; re-running *Create / Reset Database*
  in `setup.php` resets it to the same clean state.
