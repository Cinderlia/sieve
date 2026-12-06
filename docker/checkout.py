#!/usr/bin/env python3

import os
import pathlib
import shlex
import subprocess
import sys

# lang_location from /Witcher, github repo, branch
GITHUB_REPOS = {
    '7': [
        ('php7/repo', "/php/php-src", "php-7.3.3"),
        ('php7/repo/ext/xdebug', "xdebug/xdebug", "3.0.4"),
    ],
    '8': [
        ('php8/repo', "/php/php-src", "php-8.4.21"),
        ('php8/repo/ext/xdebug', "xdebug/xdebug", "3.4.1"),
    ],
}


def check_origin(path: pathlib.Path, repo: str) -> None:
    origin_url = subprocess.run(shlex.split(
        "git remote get-url origin"), cwd=path, stdout=subprocess.PIPE).stdout.decode("utf-8")
    if repo not in origin_url:
        print(80 * "#")
        print(
            f"WARNING: remote 'origin' for {path.name} is different from checkout_all.py")
        print(
            f"This can be fixed simply by running `rm -rf {path}` and rerunning checkout_all.py")
        print(80 * "#", flush=True)


def main():
    print("Starting checkout")
    base_path = os.path.realpath(os.path.join(os.path.dirname(__file__),".."))

    if len(sys.argv) < 2:
        print("Usage: checkout.py <php_version>")
        print("  php_version: 7 or 8")
        sys.exit(1)

    php_version = sys.argv[1]
    print(f"Checking out PHP version: {php_version}")

    if php_version not in GITHUB_REPOS:
        print(f"Unsupported PHP version: {php_version}")
        print(f"Supported versions: {list(GITHUB_REPOS.keys())}")
        sys.exit(1)

    repos = GITHUB_REPOS[php_version]

    success = True
    for rpath, repo, branch in repos:
        repos_path = pathlib.Path(os.path.join(base_path, rpath))
        repo_url = f"https://github.com/{repo.lstrip('/')}.git"

        print(f'\tUpdating {repo}', flush=True)

        # Clone/pull sequentially: the xdebug checkout lives inside the PHP
        # source tree, so it must wait until the parent repository exists.
        if not repos_path.exists():
            p = subprocess.run(["git", "clone", "--no-single-branch", "--depth=1",
                                "-b", branch, repo_url, str(repos_path)],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        else:
            check_origin(repos_path, repo)
            p = subprocess.run(f"git pull origin {branch}", shell=True, cwd=str(repos_path),
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)

        if p.returncode != 0:
            success = False
            print("Error with execution ")
            print(p.stdout.decode("utf-8", "replace"))
            print(f"\033[31m{p.stderr.decode('utf-8', 'replace')}\033[0m")

    assert success


if __name__ == "__main__":
    main()