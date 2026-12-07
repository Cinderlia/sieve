# XVWA testcase

An OOTB (out-of-the-box) container for the [XVWA](https://github.com/s4n7h0/xvwa)
test case: Sieve's PHP 7.3 runtime with XVWA installed, configured and prepped
for running the project (configs + AST are already in place).

XVWA is pinned to commit `fb30fa517d288e618b521d252f61107ef6a24797`.

## Contents

| Path | Purpose |
| --- | --- |
| `Dockerfile` | Builds `sieve/xvwa` on top of `sieve/php7run`. |
| `config.php` | XVWA config: MySQL `xvwa`/`xvwa`@`127.0.0.1`. |
| `xvwa.conf` | Apache alias `/xvwa` -> `/app/xvwa`. |
| `init.sql` | Creates the `xvwa` database and users at build time. |
| `xvwa.sql` | Dump of an XVWA database installed once (tables + seed data). |
| `entrypoint.sh` | Starts MySQL, Apache and Xvfb when the container starts. |
| `configs/` | Project configs; copied to `/home/sv/xvwa/` (witcher, symex, initial_url). |

The image contains:

- `/app/xvwa` — XVWA source
- `/home/sv/xvwa/AST` — pre-generated AST (`nodes.csv`, `rels.csv`, `cpg_edges.csv`)
- `/home/sv/xvwa/*.json` — project configs

The tables (`comments`, `caffaine`, `users`) are already installed
(`xvwa.sql` is loaded at build time), so the image is usable on first start —
there is no setup step. `/xvwa/setup/` is still available if the database ever
needs to be reset.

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
      -t sieve/xvwa -f testcases/xvwa/Dockerfile testcases/xvwa
```

The source is pinned by commit/tag and checked with SHA-256, so every build
unpacks the same tree and runs the same steps.

## Run

```console
$ docker run -d --name xvwa --privileged --shm-size=2g \
      -p 8080:80 sieve/xvwa
```

Open <http://127.0.0.1:8080/xvwa/> — the database is already installed.

Accounts: `admin`/`admin`, `xvwa`/`xvwa`, `user`/`vulnerable`.

## Fuzzing

```console
$ docker exec -it xvwa su - sv      # activates the sieve virtualenv
$ cd /home/sv/xvwa
```

## Notes

- `allow_url_include`, `allow_url_fopen` and `file_uploads` are enabled in
  `php.ini`; several XVWA vulnerabilities need them.
- The project logs in through `login.php` (`admin`/`admin`); after a successful
  login the page header shows `Logout`, which is what the crawler looks for.
- The database is preloaded from `xvwa.sql`; re-running *Setup / Reset* in
  `/xvwa/setup/` resets it to the same clean state.
