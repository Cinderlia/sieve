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
| `request_data.json` | Pre-generated request data for the SQLi page (no session cookie, `security=low`); copied to `/home/sv/dvwa/`. |

The image contains:

- `/app/dvwa` — DVWA source
- `/home/sv/dvwa/AST` — pre-generated AST (`nodes.csv`, `rels.csv`, `cpg_edges.csv`)
- `/home/sv/dvwa/*.json` — project configs
- `/home/sv/dvwa/request_data.json` — ready-to-fuzz request data (SQLi page)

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
$ export PROXY=<your-proxy-url>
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

`request_data.json` is already in place (SQLi page, `security=low`, no session
cookie), so the project logs in by itself and starts fuzzing without a crawl.

1. Configure the LLM in `/home/sv/dvwa/.env` (or through the same variables in
   the environment), then enter the container:

   ```console
   $ docker exec -it dvwa su - sv      # activates the sieve virtualenv
   $ cd /home/sv/dvwa
   $ cat > .env <<'EOF'
   API_KEY=...
   BASE_URL=...
   MODEL=...
   EOF
   ```

2. Start the campaign. The `p` alias is `python -m witcher` with an affinity
   computed from the container IP:

   ```console
   $ p --testver SIEVE
   ```

   Without the alias this is `python -m witcher --testver SIEVE`.

To crawl a fresh `request_data.json` instead of using the shipped one:

```console
$ python3 /helpers/initial_url/main.py http://127.0.0.1/dvwa/ ./ /app/dvwa/ \
    --start-crawler --no-headless --timeout 4h --xvfb
```

## Notes

- `vulnerabilities/api/` uses PHP 8.1 syntax and will fail to parse on this image;
  it is not reachable through the project's web flow. Do not remove it.
- The CSRF patch is in `dvwaPage.inc.php:checkToken()`; the project sends
  requests without `user_token`.
- The database is preloaded from `dvwa.sql`; re-running *Create / Reset Database*
  in `setup.php` resets it to the same clean state.
