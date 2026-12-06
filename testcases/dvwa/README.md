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

Build the base images first, if they are not present:

```console
$ docker/build.sh          # or: script/build.sh, see repository README
```

Then build the testcase image. If the machine needs a proxy to reach GitHub,
pass it as a build arg; the DVWA download step uses host networking so a proxy
listening on `127.0.0.1` works:

```console
$ docker build --network=host -t sieve/dvwa -f testcases/dvwa/Dockerfile testcases/dvwa
# with a proxy:
$ docker build --allow network.host \
      --build-arg http_proxy=http://127.0.0.1:1080 \
      --build-arg https_proxy=http://127.0.0.1:1080 \
      -t sieve/dvwa -f testcases/dvwa/Dockerfile testcases/dvwa
```

## Run

```console
$ docker run -d --name dvwa --privileged --shm-size=2g \
      -p 8088:80 sieve/dvwa
```

Port `8088` on the host: it is used here because `8080` is taken on the build
machine; change `8088` freely. The container publishes on all interfaces — use
`-p 127.0.0.1:8088:80` if the service should stay private to the host.
`--privileged` lets the entrypoint apply the kernel settings Sieve benefits
from (it only prints a warning if it cannot).

Open <http://127.0.0.1:8088/dvwa/login.php> with `admin` / `password` — the
database is already installed, so this is enough; security level is `low`.

## Fuzzing

```console
$ docker exec -it dvwa su - sv      # activates the sieve virtualenv
$ cd /home/sv/dvwa
$ python -m witcher --help          # see repository README for the full flow
```

## Notes

- `vulnerabilities/api/` uses PHP 8.1 syntax and will fail to parse on this image;
  it is not reachable through the project's web flow. Do not remove it.
- The CSRF patch is in `dvwaPage.inc.php:checkToken()`; the project sends
  requests without `user_token`.
- The database is preloaded from `dvwa.sql`; re-running *Create / Reset Database*
  in `setup.php` resets it to the same clean state.
