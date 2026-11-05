# scripts

Repo tooling. For now that is the secret check, which the git hooks and CI run to refuse any change that looks like a key, password, or token before it reaches GitHub.

## check-no-secrets.sh

```
bash scripts/check-no-secrets.sh --staged | --push <remote> | --tree
```

| Mode | Run by | Scans |
|---|---|---|
| `--staged` | pre-commit hook | Added lines and new file paths in the staged changes. Deletions are never flagged. |
| `--push <remote>` | pre-push hook | Every commit not yet on `<remote>`, one at a time, for the refs git sends on stdin, so a secret added and then removed in a later commit is still caught. |
| `--tree` | CI | Every line of every file in the repo (`git ls-files`). |

Exit codes: 0 clean; 1 one or more hits; 2 bad usage, not inside a git repo, or a tool (git, awk, tr) failed, so a broken scan never passes as clean.

Each hit is one line on stderr, `check-no-secrets: <path>:<line>: <rule>: <text>`, with every flagged value replaced by `****`. Push mode adds the commit's short sha. A last line gives the hit count and the fix.

| Rule | Catches |
|---|---|
| `private-key` | A PEM private key block |
| `token-prefix` | AWS key ids, GitHub and Slack tokens, and Google API keys, by their fixed prefixes |
| `password-literal` | A name containing PASSWORD, PASSWD, SECRET, or TOKEN given a literal value that is not a placeholder |
| `long-key` | A name containing KEY given a literal of 32 or more base64 or hex characters |
| `forbidden-file` | A file named `.env`, `.env.*` (except `.env.example`), `secrets.h`, `*.pem`, `*.key`, or `*.p12` |

Placeholders that pass: an empty value, anything inside `<` and `>`, `change-me`, `REPLACE_ME`. A value starting with `$` is a reference, not a literal.

## Tests

```
for test_file in scripts/tests/test-*.sh; do bash "$test_file"; done
```

The loop runs every test file in `tests/`, so a new one is never skipped; CI runs the same loop. `test-check-no-secrets-rules.sh` tests the checker's rules and literal forms, `test-check-no-secrets-modes.sh` its modes, output, and edge cases, and `test-hooks.sh` runs real commits and pushes through the hooks. Each file prints `ok` or `FAIL` per test and exits 0 only when all pass. Every test runs in a throwaway git repo, and every fake secret is glued together from pieces at runtime, so no committed line looks like one. `tests/helpers.sh` is the shared harness. All of it is plain bash, written for macOS bash 3.2 and Git for Windows bash; CI runs it on Ubuntu.

CI also lints every script with shellcheck 0.11.0. To run the same lint locally:

```
shellcheck -x scripts/check-no-secrets.sh scripts/tests/*.sh .githooks/pre-commit .githooks/pre-push
```
