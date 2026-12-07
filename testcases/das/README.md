# DAS testcase

An OOTB (out-of-the-box) container for the DAS (Online Doctor Appointment
System) test case: Sieve's PHP 7.3 runtime with DAS installed, configured and
prepped for running the project (configs + AST are already in place).

The source is the copy used by the Witcher experiments (`das.zip`, 5,007,005
bytes, sha256 `5685cd99dbdb92bca25cb6bda0f56e72878ee505ab651543d9ec32f6bf0c8464`).
It ships in this directory and is installed offline at build time.

DAS has **two login endpoints**, so this directory carries two config sets:

| Endpoint | Login page | Account | Config dir |
| --- | --- | --- | --- |
| Doctor | `/das/adminlogin.php` | `123` / `123` | `configs/doctor/` |
| Patient | `/das/index.php` | `920517105553` / `123` | `configs/patient/` |

## Contents

| Path | Purpose |
| --- | --- |
| `Dockerfile` | Builds `sieve/das` on top of `sieve/php7run`. |
| `das.zip` | DAS source (installed to `/app/das`). |
| `das.conf` | Apache alias `/das` -> `/app/das`. |
| `init.sql` | Adds `root`@`127.0.0.1` (empty password) for SymEx. |
| `lib_mysqludf_sys/` | The `sys_exec()` / `sys_eval()` UDF used by the SQLi CVE. |
| `entrypoint.sh` | Starts MySQL, Apache and Xvfb when the container starts. |
| `configs/doctor/` | Doctor endpoint configs (copied to `/home/sv/das/doctor/`). |
| `configs/patient/` | Patient endpoint configs (copied to `/home/sv/das/patient/`). |

The image contains:

- `/app/das` — DAS source, database `das` already imported (`das.sql`)
- `/home/sv/das/AST` — pre-generated AST (`nodes.csv`, `rels.csv`, `cpg_edges.csv`)
- `/home/sv/das/doctor/`, `/home/sv/das/patient/` — config sets, each with an
  `AST` symlink back to `/home/sv/das/AST`

## Build

Build the sieve base images first, if they are not present:

```console
$ docker/build.sh
```

The build is fully offline: the source archive, the database dump and the
configurations all ship in this directory.

```console
$ docker build -t sieve/das -f testcases/das/Dockerfile testcases/das
```

## Run

```console
$ docker run -d --name das --privileged --shm-size=2g \
      -p 8080:80 sieve/das
```

Open <http://127.0.0.1:8080/das/> — doctor and patient logins work out of the box.

## Fuzzing

```console
$ docker exec -it das su - sv       # activates the sieve virtualenv
$ cd /home/sv/das/doctor            # or /home/sv/das/patient
```

Each directory holds a self-contained `witcher_config.json`, `symex_config.json`
and `initial_url_config.json`; run `p -c witcher_config.json` from there. The
`testname` is `das_slice_test` / `das_no_sym`, and the SymEx engine loads
`AST/` from the config directory (hence the symlinks).

## Notes

- The doctor config has `symex_enabled: true` (the slice setup); the patient
  config has `symex_enabled: false` (the no-symex setup), copied as-is from the
  reference environment.
- `lib_mysqludf_sys.so` is installed into `/usr/lib/mysql/plugin` and the
  `sys_exec`/`sys_eval` functions are created at build time; this is what makes
  the `getuser.php` SQL injection (`CVE-2020-29283`) exploitable.
- Both configs point `ld_library_path` / `afl_preload` at `/wclibs`.
