#!/usr/bin/env python3
"""Insert an unconditional `return true;` at the top of DVWA's checkToken().

DVWA validates a per-session CSRF token on login and on the "Create / Reset
Database" form. Automated clients (e.g. Witcher's direct login probe with
`user_token=`) cannot know that token, so for fuzzing we skip the check.
"""

import sys

PATH = "/app/dvwa/dvwa/includes/dvwaPage.inc.php"
NEEDLE = "function checkToken( $user_token, $session_token, $returnURL ) {  # Validate the given (CSRF) token\n"
PATCH = "\treturn true;  # patched by testcases/dvwa: skip CSRF token validation\n"

with open(PATH, "r", encoding="utf-8") as fh:
    src = fh.read()

if PATCH in src:
    print("checkToken already patched")
    sys.exit(0)

if src.count(NEEDLE) != 1:
    print("ERROR: expected exactly one checkToken() definition, found %d" % src.count(NEEDLE))
    sys.exit(1)

src = src.replace(NEEDLE, NEEDLE + PATCH, 1)

with open(PATH, "w", encoding="utf-8") as fh:
    fh.write(src)

print("checkToken patched")
