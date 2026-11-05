# scripts

Repo tooling. For now that is the secret check, which the git hooks and CI run to refuse any change that looks like a key, password, or token before it reaches GitHub.

## check-no-secrets.sh

```
bash scripts/check-no-secrets.sh --staged | --push <remote> | --tree
```

| Mode | Run by | Scans |
|---|---|---|
| `--staged` | pre-commit hook | Added lines and new file paths in the staged changes. Deletions are never flagged. |
| `--push <remote>` | pre-push hook; CI, through `ci-scan-new-commits.sh` | Every commit not yet on `<remote>`, one at a time, for the refs git sends on stdin, so a secret added and then removed in a later commit is still caught. |
| `--tree` | CI | Every line of every file in the repo (`git ls-files`). |

Exit codes: 0 clean; 1 one or more hits; 2 bad usage, not inside a git repo, or a tool (git, awk) failed, so a broken scan never passes as clean.

Each hit is one line on stderr, `check-no-secrets: <path>:<line>: <rule>: <text>`, with every flagged value replaced by `****`. Push mode adds the commit's short sha. A last line gives the hit count and the fix.

| Rule | Catches |
|---|---|
| `private-key` | A PEM private key block |
| `token-prefix` | AWS key ids, GitHub and Slack tokens, and Google API keys, by their fixed prefixes |
| `password-literal` | A name containing PASSWORD, PASSWD, SECRET, or TOKEN given a literal value that is not a placeholder |
| `long-key` | A name containing KEY given a literal of 32 or more base64 or hex characters |
| `forbidden-file` | A file named `.env`, `.env.*` (except `.env.example`), `secrets.h`, `*.pem`, `*.key`, or `*.p12` |

`password-literal` and `long-key` read a value given to a name in these forms: env lines (`NAME=value` at the start of a line, optionally after `export`); in `.yml` and `.yaml` files also YAML (`name: value`) and compose list items (`- NAME=value`); quoted values in code (`name = "value"`, `name: "value"`); Python annotated defaults (`name: str = "value"`, also in `def` parameters); and C (`#define NAME "value"`, `const char* NAME = "value";`, `char NAME[] = "value";`).

They knowingly skip unquoted values outside env lines and YAML (INI `name = value`, Dockerfile `ENV NAME=value` and `ARG NAME=value`), commented-out env and YAML lines (`# NAME=value`), and values passed by position (`WiFi.begin("ssid", "pw")`). gitleaks in CI is the backstop there: it catches random, high-entropy values in those places, but not a human-chosen password. Neither scanner reads files git treats as binary.

Placeholders that pass: an empty value, anything inside `<` and `>`, `change-me`, `REPLACE_ME`. A value starting with `$` is a reference, not a literal.

## ci-scan-new-commits.sh

```
bash scripts/ci-scan-new-commits.sh BASE HEAD
```

CI runs this on every push and pull request to scan each commit in `BASE..HEAD` one at a time, so a secret added in one commit and removed in a later one is still caught, even when it was pushed from a clone without hooks. It points a temporary ref at BASE and runs `check-no-secrets.sh --push`, so the rules and output are the checker's, then removes the ref. An empty or all-zero BASE (GitHub's value for a new branch) scans every commit reachable from HEAD. It exits with the checker's code; a sha this clone does not have exits 2.

## Tests

```
for test_file in scripts/tests/test-*.sh; do bash "$test_file"; done
```

The loop runs every test file in `tests/`, so a new one is never skipped; CI runs the same loop. `test-check-no-secrets-rules.sh` tests the checker's rules and literal forms, `test-check-no-secrets-modes.sh` its modes, output, and edge cases, `test-hooks.sh` runs real commits and pushes through the hooks, and `test-ci-scan-new-commits.sh` checks which commits the CI scan covers. Each file prints `ok` or `FAIL` per test and exits 0 only when all pass. Every test runs in a throwaway git repo, and every fake secret is glued together from pieces at runtime, so no committed line looks like one. `tests/helpers.sh` is the shared harness. All of it is plain bash, written for macOS bash 3.2 and Git for Windows bash; CI runs it on Ubuntu.

CI also lints every committed shell script and hook with shellcheck 0.11.0, using this same command. To run it locally:

```
git ls-files -z '*.sh' '.githooks/*' | xargs -0 shellcheck -x
```
