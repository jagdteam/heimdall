# Contributing to heimdall

These rules apply to every change, from every teammate and from any AI agent working for one. The course grades the git history and the docs, and a hostile review team reads the repo looking for credentials, so none of this is optional.

## One-time setup

Follow the setup in `README.md`. The step that matters most here is turning on the git hooks, once per clone, from the repo root:

```
git config core.hooksPath .githooks
```

Then accept the invite to the team's Jira site, `jagstudio.atlassian.net`. Ask giuseppi if you have none.

## Tickets, branches, and pull requests

Every change starts from a ticket in the Jira project HMDL (board: https://jagstudio.atlassian.net/jira/software/projects/HMDL/boards/3). The ticket key, such as `HMDL-12`, goes in the branch name and the pull request title, so the GitHub for Atlassian app links both to the ticket.

The scaffold (step 1) was committed straight to `main`. From then on, nothing is pushed straight to `main`:

1. Pick or make the ticket, assign it to yourself, and move it to In Progress.
2. Branch from an up-to-date `main`. Name the branch `feature/HMDL-N-short-topic` for new behavior, docs, or setup, or `fix/HMDL-N-short-topic` for a correction, for example `feature/HMDL-12-bmp280-read`.
3. Commit on the branch. Before each push, run every test file and fix any `FAIL`:

   ```
   for test_file in scripts/tests/test-*.sh; do bash "$test_file"; done
   ```

4. Push the branch and open a pull request into `main`. Title it `[TAG] : Description (HMDL-N)`, for example `[FEAT] : Add BMP280 read loop (HMDL-12)`, and fill in the template. Move the ticket to In Review and put the pull request link in a comment on it.
5. One teammate reviews and approves before the merge.
6. Merge with a merge commit. Never squash: the course grades each person's git history and forbids squashing a teammate's work. When a pull request merges into `main`, Jira moves its ticket to Done.

On the GitHub free plan, a private repo cannot require an approval or block a direct push to `main`, so this flow is a team rule that each of us keeps.

## Commits

- One line in the form `[TAG] : Description`, imperative, plain English after the tag: `[FEAT] : Add BMP280 read loop`, not `feat(node): ...`. No ticket key in commit titles; the branch and the pull request title carry it.
- Tags: `[FEAT]` new behavior, `[FIX]` a correction, `[TEST]` tests only, `[DOCS]` docs only, `[CHORE]` setup and config.
- Commit early and often, in small steps.
- Commit only your own work, under your own name and email (`git config user.name` and `git config user.email`). Never commit for a teammate, batch their work into yours, or squash their history; the history is how the course decides who did what.
- No AI attribution: no "Generated with" lines and no co-author trailers.
- Stage files by explicit path (`git add <path>`), not `git add .` or `git add -A`, so nothing unplanned gets in.

## Code standards

- Object-oriented design: a class models one real thing, such as a sensor, the signer, the verifier, or the publisher. No layers of interfaces nobody can explain.
- Clean code: small functions with one job, names that say what they do, no dead code. Files at most 300 lines, functions at most 50.
- Test first: write the test, run it and see it fail, then write the code that makes it pass. Host-side logic (payload packing, tamper math, signature checks, altitude) is tested off the device; hardware drivers are checked on the device.
- Comments: every function and class gets a comment on what it does and why, and every non-obvious line gets a short one. Any teammate must be able to explain any line at the graded checkoff.
- Never swallow an error: log it with context, then re-throw it or stop. The one exception is damaged video from the drone (`drone/`): a frame lost on the wireless link is logged and counted, and the stream goes on, since the next keyframe repairs it.
- Python: 3.11+, one virtualenv per package (`server/`, `drone/`), `pyproject.toml` (not requirements.txt), Ruff for lint and format.
- Firmware: PlatformIO with the Arduino framework; every pin in one header, one comment per pin.
- Gjallarhorn (`gjallarhorn/`): Node 22. Before pushing, run `npm ci`, `npm test`, and `npm run typecheck` from `gjallarhorn/`, the same commands CI runs on every pull request that changes it.
- Node (`node/`): run `pio test -e native` and `pio run -e esp32` from `node/`, the same commands CI runs on every pull request that changes `node/` or `keys/server.pub`. CI has no `include/secrets.h` and no `infra/certs/ca.crt`, so it builds with the placeholders in `include/secrets.example.h` and an empty CA header; a build that needs either to compile fails there.
- Server (`server/`): with Docker running, run `ruff check .`, `ruff format --check .`, and `python -m pytest` from `server/`, the same commands CI runs on every pull request that changes `server/`, `infra/`, `contracts/`, or `docs/data-schema.md`. CI installs from `server/constraints.txt` and fails if any test is skipped, so a test that skips on your laptop because Docker is off will still run there.
- Infra (`infra/`) and the dashboard (`dashboard/`): with Docker running, run `bash infra/tests/test-make-certs.sh`, `bash infra/tests/test-broker.sh`, `bash infra/tests/test-stack.sh`, and `bash infra/tests/test-dashboard.sh` from the repo root, the same commands CI runs on every pull request that changes `infra/` or `dashboard/`.

## Secrets

Never commit a credential: API keys, Wi-Fi passwords, MQTT passwords, TLS private keys, InfluxDB or Grafana tokens, or TAK config with passwords.

- Real values live only in `.env` at the repo root and in `node/include/secrets.h`. Git ignores both; they stay on your machine.
- `.env.example` and `node/include/secrets.example.h` hold placeholders only. Never put a real token in an example file, even for testing.
- Three checks back this up: the pre-commit hook scans what you stage, the pre-push hook scans every commit you are about to push, and CI scans every file in the repo, each commit a push or pull request adds, and the full history with gitleaks. `scripts/README.md` lists the rules.

If a hook blocks you, it prints the file, line, and rule, with the value masked as `****`:

1. Take the value out of the file. A real credential goes in `.env` or `secrets.h`. If the value is not a secret, use a placeholder (`change-me` or `<...>`) or read it from the environment.
2. Blocked at commit: stage the fixed file and commit again.
3. Blocked at push: the value is in a commit you have not pushed, and a later commit that removes it is not enough. Rewrite your unpushed commits: `git commit --amend` if it is the last one, or `git rebase -i` to edit an older one.
4. If a real secret ever left your machine, treat it as leaked: change or revoke it and tell the team.

Never get past a hook with `--no-verify`. CI still scans every push, and the history is graded.

## Language and writing

- No targeting or weapons language anywhere: code, comments, docs, commit messages, pull requests. Heimdall is a mapping and situational awareness project. "Track" appears only as the TAK term for a detected entity.
- No em dashes and no emoji.
- Docs are short and specific: numbers over adjectives, no marketing words. Write failures down honestly; the course scores honest failures above clean data.
