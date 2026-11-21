# scripts

Repo tooling. For now that is the secret check, which the git hooks and CI run to refuse any change that looks like a key, password, or token before it reaches GitHub.

## check-no-secrets.sh

```
bash scripts/check-no-secrets.sh --staged | --push <remote> | --tree
```

| Mode | Run by | Scans |
|---|---|---|
| `--staged` | pre-commit hook | Added lines and new file paths in the staged changes. Deletions are never flagged. |
| `--push <remote>` | pre-push hook; CI, through `ci-scan-new-commits.sh` | Every commit not yet on `<remote>`, one at a time, for the refs git sends on stdin, so a secret added and then removed in a later commit is still caught. Each commit's message is scanned too, reported as `commit-message:<line>`. |
| `--tree` | CI | Every line of every file in the repo (`git ls-files`). |

Exit codes: 0 clean; 1 one or more hits; 2 bad usage, not inside a git repo, or a tool (git, awk, tr) failed, so a broken scan never passes as clean.

Each hit is one line on stderr, `check-no-secrets: <path>:<line>: <rule>: <text>`, with every flagged value replaced by `****`. Push mode adds the commit's short sha. A last line gives the hit count and the fix.

| Rule | Catches |
|---|---|
| `private-key` | A PEM private key block |
| `token-prefix` | AWS key ids, GitHub and Slack tokens, and Google API keys, by their fixed prefixes |
| `password-literal` | A name containing PASSWORD, PASSWD, PASSPHRASE, SECRET, or TOKEN, or the word PSK, PWD, PW, or PASS (`wifiPass`, `WIFI_PW`, `psk`; not `passed` or `compass`), or the word SSID in C and C++ files (`#define WIFI_SSID "..."`), given a literal value that is not a placeholder |
| `long-key` | A name containing KEY given a literal of 32 or more base64 or hex characters, or of 16 to 31 letters and digits that include both a letter and a digit |
| `url-credentials` | A password inside a URL, as in `mqtts://node:<password>@host`, unless it is a placeholder or a reference |
| `forbidden-file` | A file named, in any letter case, `.env`, `.env.*` (except `.env.example`), `*.env`, `.envrc`, `secrets.h` or `secrets.h.*`, `credentials.json`, `*.pem`, `*.key`, `*.p12`, `*.pfx`, `*.p8`, `*.ppk`, `*.jks`, `*.keystore`, `*.crt`, or an SSH private key (`id_rsa`, `id_dsa`, `id_ecdsa`, `id_ed25519`, with or without a suffix). `*.pub` public keys, such as `keys/node-01.pub`, pass. |

`.gitignore` lists the same names. Git ignores in the letter case your filesystem uses (`core.ignorecase`), so on Linux `.ENV` is caught by the check but not ignored. Certificates are blocked because each machine makes its own with `infra/make-certs.sh`, into the ignored `infra/certs/`.

`password-literal` and `long-key` read a value given to a name in these forms: env lines (`NAME=value` at the start of a line, optionally after `export`); in `.yml` and `.yaml` files also YAML (`name: value`) and compose list items (`- NAME=value`); quoted values in code (`name = "value"`, `name: "value"`); Python annotated defaults in `.py` files (`name: str = "value"`, also in `def` parameters; in other languages the same shape is a switch case or an `if`); and C (`#define NAME "value"`, `const char* NAME = "value";`, `char NAME[] = "value";`).

They knowingly skip unquoted values outside env lines and YAML (INI `name = value`, Dockerfile `ENV NAME=value` and `ARG NAME=value`), commented-out env and YAML lines (`# NAME=value`), and values passed by position (`WiFi.begin("ssid", "pw")`). gitleaks in CI is the backstop there: it catches random, high-entropy values in those places, but not a human-chosen password. A file git treats as binary (a NUL byte, or `binary` or `-diff` in `.gitattributes`) is scanned as text, line by line with each NUL read as a space, so a password in one is still found.

Placeholders that pass: an empty value, anything inside `<` and `>`, `change-me`, `REPLACE_ME`, and `****` (how this script shows a masked value). A reference to a value kept elsewhere passes: `$NAME`, `${NAME}`, `${NAME:?message}`, `${NAME:-}` with an upper-case name, and a whole-value `$(command)`. In shell scripts (`.sh`, `.bash`, `.githooks/`) a lower-case variable such as `$password` is a reference too. Anything else that starts with `$` (`$hunter22`) is a password. A hit never shows a raw value: every quoted value after a flagged name on the line is masked as well.

### Left to gitleaks

These are known gaps, left because a rule for them would flag ordinary code in `node/` (C and C++), `server/` and `drone/` (Python), `gjallarhorn/` (TypeScript), and `infra/` and `scripts/` (shell), or because a regex cannot read them. gitleaks in CI is the backstop, and it catches random, high-entropy values but not a human-chosen password.

- Unquoted values outside env lines and YAML (INI, Dockerfile `ENV` and `ARG`), commented-out env and YAML lines, and values passed by position (`WiFi.begin("ssid", "pw")`).
- Typed defaults outside Python (`const password: string = "x"` in TypeScript, and the same in Go or Rust). The Python form is limited to `.py` and `.pyi` files because `case TOKEN_A: name = "x";` is an ordinary switch case in C, C++, and JavaScript; the same line is still a false hit in a `.py` file, where it is also valid code.
- An SSID outside C and C++ files: `ssid: "TELLO-..."` is test data in `gjallarhorn/`, and a rule there fails the real tree.
- Secret names with none of the words above (`auth`, `credential`, `otp`, `pin`), and a KEY value of 15 or fewer characters, or of 16 to 31 characters that holds only letters, only digits, or a `-`, `_`, `/`, or `+`. A shorter or wordlike value looks like an ordinary string (`KEY_ALGORITHM = "ecdsa-with-SHA256"`).
- A URL login whose password holds a space. Template fields (`{password}`, `%s`) and the other placeholders and references pass.
- File names beyond the list above, such as `.netrc`, `.pgpass`, `*.cer`, or a service-account JSON under another name. A PEM private key in any of them is still caught by `private-key`.
- A secret split across NUL bytes, or hidden inside a compressed or encoded blob.
- A commit message is scanned at push and in CI, not at commit time: there is no `commit-msg` hook, so a secret in a message stays in local history until the push is refused and the message is reworded. Branch names, tag messages, and pull request text are not scanned.

## ci-scan-new-commits.sh

```
bash scripts/ci-scan-new-commits.sh BASE HEAD
```

CI runs this on every push and pull request to scan each commit in `BASE..HEAD` one at a time, so a secret added in one commit and removed in a later one is still caught, even when it was pushed from a clone without hooks. It points a temporary ref at BASE and runs `check-no-secrets.sh --push`, so the rules and output are the checker's, then removes the ref. An empty or all-zero BASE (GitHub's value for a new branch) scans every commit reachable from HEAD. A full sha this clone does not have, as after a force push, scans the commits on HEAD that `origin/main` lacks, or every commit reachable from HEAD when there is no `origin/main` or HEAD is already on it. Before the scan it removes any ref left under `refs/remotes/ci-base/` by an earlier run that was killed, since the checker would trust it and skip its history. It exits with the checker's code; a BASE that is neither a commit here nor a full sha, or a HEAD this clone does not have, exits 2.

## Tests

```
for test_file in scripts/tests/test-*.sh; do bash "$test_file"; done
```

The loop runs every test file in `tests/`, so a new one is never skipped; CI runs the same loop. `test-check-no-secrets-rules.sh` tests the checker's rules and literal forms, `test-check-no-secrets-modes.sh` its modes, output, and edge cases, `test-hooks.sh` runs real commits and pushes through the hooks, and `test-ci-scan-new-commits.sh` checks which commits the CI scan covers. Each file prints `ok` or `FAIL` per test and exits 0 only when all pass. Every test runs in a throwaway git repo, and every fake secret is glued together from pieces at runtime, so no committed line looks like one. `tests/helpers.sh` is the shared harness. All of it is plain bash, written for macOS bash 3.2 and Git for Windows bash; CI runs it on Ubuntu.

CI also lints every committed shell script and hook with shellcheck 0.11.0, using this same command. To run it locally:

```
git ls-files -z '*.sh' '.githooks/*' | xargs -0 shellcheck -x
```
