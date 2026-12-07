# OpenEMR testcase (v5.0.1)

An OOTB (out-of-the-box) container for the OpenEMR 5.0.1 test case: Sieve's
PHP 7.3 runtime with OpenEMR 5.0.1 installed, configured and prepped for
running the project (configs + AST are already in place, database installed).

OpenEMR is installed at build time with its own automated installer
(`contrib/util/installScripts/InstallerAuto.php`), so the database is a clean
5.0.1 install (234 tables, admin user, default lists) rather than a dump of a
fuzzed instance.  A single patient with an enabled patient-portal account is
seeded afterwards, because the reference environment has two config sets: the
staff interface and the patient portal.

The source is the GitHub archive of the `v5_0_1` tag
(155,109,154 bytes, sha256
`58ac04b72687a5d0b981b3944b4e0efaa8ea8811195308137993d03193a06985`).

## Contents

| Path | Purpose |
| --- | --- |
| `Dockerfile` | Builds `sieve/openemr` on top of `sieve/php7run` (fetches the 5.0.1 tarball, installs OpenEMR, seeds the portal, generates AST). |
| `openemr.conf` | Apache alias `/openemr` -> `/app/openemr`. |
| `init.sql` | Adds `root`@`127.0.0.1` (empty password) for `symex_config.json`'s symbolic_db. |
| `portal_seed.sql` | One patient (pid 1), the `admin1` portal account and `portal_onsite_two_enable=1`. |
| `entrypoint.sh` | Starts MySQL, Apache and Xvfb when the container starts. |
| `verify.sh` | Smoke test: AST, DB, staff login (`?auth=login`), bare direct POST, portal login. |
| `configs/interface/` | Staff-interface configs (testname `openemr_test`, SymEx **disabled**). |
| `configs/portal/` | Patient-portal configs (testname `openemr_slice_test`, SymEx enabled, LLM slice enabled). |

The image contains:

- `/app/openemr` — OpenEMR 5.0.1, database `openemr` already installed
- `/home/sv/openemr/AST` — pre-generated AST (`nodes.csv`, `rels.csv` are the
  two files the tooling needs; `cpg_edges.csv` is generated on a best-effort
  basis and is not required)
- `/home/sv/openemr/interface/` and `/home/sv/openemr/portal/` — the two
  config sets, each with `AST -> ../AST`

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
      -t sieve/openemr -f testcases/openemr/Dockerfile testcases/openemr
```

The source is pinned by commit/tag and checked with SHA-256, so every build
unpacks the same tree and runs the same steps.

## Run

```console
$ docker run -d --name openemr --privileged --shm-size=2g \
      -p 8080:80 sieve/openemr
```

- Staff interface: <http://127.0.0.1:8080/openemr/> — `admin` / `admin`
- Patient portal: <http://127.0.0.1:8080/openemr/portal/index.php?site=default>
  — `admin1` / `admin`

## Fuzzing

```console
$ docker exec -it openemr su - sv     # activates the sieve virtualenv
$ cd /home/sv/openemr
```

`interface/` holds the staff-interface configs (SymEx disabled, so no AST is
needed there but it is present anyway); `portal/` holds the patient-portal
configs with SymEx enabled.  Each directory has its own `witcher_config.json`,
`symex_config.json` and `initial_url_config.json`; run
`p -c <dir>/witcher_config.json` from `/home/sv/openemr`.

## Notes

- The configs were copied from the reference environment and only adjusted for
  the container: `/symlibs` -> `/wclibs` (ld_library_path and afl_preload).
  Test names are the reference ones (`openemr_test`, `openemr_slice_test`).
- The interface config's `base_url` is `http://127.0.0.1/` with
  `base_url_path` `/openemr`, the portal config's is
  `http://127.0.0.1/openemr` — both match the container layout.
- Login semantics match the reference instance: the staff login form posts to
  `.../main_screen.php?auth=login&site=default` (302 to `tabs/main.php`), while
  a bare POST to `main_screen.php` without `?auth=login&site=default` returns
  200 there too — that is exactly the `direct` entry in
  `configs/interface/witcher_config.json`.  `verify.sh` (in this directory)
  exercises both paths plus the portal login.
- The patient portal is disabled in a stock OpenEMR install;
  `portal_seed.sql` turns it on (`portal_onsite_two_enable = 1`) and gives the
  seeded patient portal access, like the reference instance.
- Database credentials in `sites/default/sqlconf.php` are `openemr` /
  `openemr` (written by the installer); `symex_config.json` uses
  `root`@`127.0.0.1` with an empty password.
