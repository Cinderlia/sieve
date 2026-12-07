# bWAPP testcase

An OOTB (out-of-the-box) container for [bWAPP](https://sourceforge.net/projects/bwapp/)
v2.2 running on Sieve's PHP 7.3 runtime, with the database preloaded and the
Witcher configs + AST already in place.

## Contents

| Path | Purpose |
| --- | --- |
| `Dockerfile` | Builds `sieve/bwapp` on top of `sieve/php7run`. |
| `bwapp.conf` | Apache alias `/bwapp` -> `/app/bwapp`. |
| `init.sql` | Creates the `root@127.0.0.1` account bWAPP connects with. |
| `bwapp.sql` | Dump of a bWAPP database installed once (`install.php`). |
| `entrypoint.sh` | Starts MySQL, Apache and Xvfb when the container starts. |
| `configs/` | Project configs; copied to `/home/sv/bwapp/`. |

## Build

```console
$ docker build --allow network.host \
      --build-arg http_proxy=http://127.0.0.1:1080 \
      --build-arg https_proxy=http://127.0.0.1:1080 \
      -t sieve/bwapp -f testcases/bwapp/Dockerfile testcases/bwapp
```

## Run

```console
$ docker run -d --name bwapp --privileged --shm-size=2g \
      -p 8080:80 sieve/bwapp
```

Open <http://127.0.0.1:8080/bwapp/bWAPP/login.php> and log in as `bee` / `bug`
(the database is already installed).

## Fuzzing

```console
$ docker exec -it bwapp su - sv
$ cd /home/sv/bwapp
```

## Notes

- `admin/settings.php` uses `127.0.0.1` (not `localhost`): the image's PHP and
  MySQL do not share a socket path.
- `/bwapp/bWAPP/install.php?install=yes` re-creates the database if needed.
