#!/usr/bin/env bash
# Tests for the modes of scripts/check-no-secrets.sh: push and tree mode, the
# masked output, bad usage and failing tools, and the review focus edge cases
# (CRLF, paths with spaces, binary files, deleting .env, deleting a branch).
# Each test_* runs in its own throwaway git repo with fake secrets glued from
# pieces at runtime (so no line here looks like one). The harness is in
# helpers.sh next to this file; test-check-no-secrets-rules.sh covers the rules.
# Run from the repo root: bash scripts/tests/test-check-no-secrets-modes.sh

# Tests are found by name at runtime, which shellcheck cannot see (SC2329: "never invoked").
# shellcheck disable=SC2329

# shellcheck source-path=SCRIPTDIR source=helpers.sh
source "$(dirname "$0")/helpers.sh" || exit 1

# ---- Tests: push mode, tree mode, output, and usage ----
# A secret added then removed is still blocked on push, naming the commit that added it.
test_added_then_removed_blocked_on_push() {
  local added
  add_file settings.cfg "MQTT_PASSWORD=$(fake_password)"
  git commit -q -m "Add settings"
  added=$(git rev-parse --short HEAD)
  add_file settings.cfg "MQTT_PASSWORD=change-me"
  git commit -q -m "Remove the password"
  run_push
  assert_blocked password-literal \
    "check-no-secrets: settings.cfg:1: password-literal: MQTT_PASSWORD=**** (commit $added)"
}

# Tree mode scans every line of every committed file, not only changes, and skips files not yet in git.
test_tree_mode_scans_committed_files() {
  add_file notes.txt "line one" "line two" "MQTT_PASSWORD=$(fake_password)"
  add_file .env "# local"
  git commit -q -m "Add notes"
  printf '%s\n' "$(fake_github_token p)" > scratch.txt
  run_checker --tree
  assert_blocked password-literal "notes.txt:3: password-literal" ": .env: forbidden-file"
  refute_reported scratch.txt "scratch.txt, which is not in git"
}

# Each hit is one whole line naming path, line, and rule, with every flagged
# value hidden whole as ****: values holding the other quote or an escaped
# quote, a value inside a longer one, and a token inside a value. The line
# number is where the change sits: line 4 of app.cfg here.
test_output_masks_value() {
  local pw
  pw=$(fake_password)
  add_file app.cfg "MQTT_HOST=localhost" "MQTT_PORT=8883" "MQTT_USERNAME=node"
  git commit -q -m "Add app env"
  add_file app.cfg "MQTT_HOST=localhost" "MQTT_PORT=8883" "MQTT_USERNAME=node" "MQTT_PASSWORD=$pw"
  add_file client.py "connect(user=\"node\", password=\"$pw\", token=\"$(fake_github_token p)\")" \
    "password = \"Pa'ss$pw\"" "{ \"api_secret\": \"ab\\\"cd$pw\" }" \
    "connect(user_password=\"$pw\", admin_password=\"${pw}2024\")"
  add_file wifi.h "#define WIFI_PASSWORD \"it's-$pw\"" "#define MQTT_PASSWORD \"'$pw'\""
  add_file db.cfg "DB_SECRET=postgres://u:$pw@h/?t=$(fake_github_token p)"
  run_checker --staged
  assert_status 1
  assert_line "check-no-secrets: app.cfg:4: password-literal: MQTT_PASSWORD=****"
  assert_line "check-no-secrets: client.py:1: token-prefix: connect(user=\"node\", password=\"****\", token=\"****\")"
  assert_line "check-no-secrets: client.py:2: password-literal: password = \"****\""
  assert_line "check-no-secrets: client.py:3: password-literal: { \"api_secret\": \"****\" }"
  assert_line "check-no-secrets: client.py:4: password-literal: connect(user_password=\"****\", admin_password=\"****\")"
  assert_line "check-no-secrets: wifi.h:1: password-literal: #define WIFI_PASSWORD \"****\""
  assert_line "check-no-secrets: wifi.h:2: password-literal: #define MQTT_PASSWORD \"****\""
  assert_line "check-no-secrets: db.cfg:1: token-prefix: DB_SECRET=****"
  assert_reported "check-no-secrets: 8 possible secret(s)."
  refute_reported "$pw" "part of the raw password"
}

# Bad usage exits 2: no mode, an unknown mode, push without a remote, an extra
# argument, and running outside a git repo.
test_bad_usage_exits_2() {
  run_checker
  assert_status 2
  run_checker --everything
  assert_status 2
  run_checker --push
  assert_status 2
  run_checker --staged extra
  assert_status 2
  mkdir "$TEST_ROOT/not-a-repo" && cd "$TEST_ROOT/not-a-repo" || exit 1
  GIT_CEILING_DIRECTORIES=$TEST_ROOT run_checker --tree   # keep git from finding a repo above
  assert_status 2
  assert_reported "not inside a git repository"
}

# A failing tool exits 2, never 0: a broken awk, or a pushed sha git cannot find.
# A broken tr cannot let a password through either, since the checker needs no tr.
test_tool_failure_exits_2() {
  add_file wifi.h "#define WIFI_PASSWORD \"$(fake_password)\""
  PATH="$(broken_tool_dir awk):$PATH" run_checker --staged
  assert_status 2
  assert_reported "error: awk"
  PATH="$(broken_tool_dir tr):$PATH" run_checker --staged
  assert_blocked password-literal
  run_checker --push origin <<< "refs/heads/main 1111111111111111111111111111111111111111 refs/heads/main $ZERO_SHA"
  assert_status 2
  assert_reported "error: git rev-list"
}

# ---- Tests: review focus cases ----
# Focus 1, CRLF from Windows: change-me followed by \r is still a placeholder,
# and a real password followed by \r is still blocked, with no \r in the report.
test_crlf_lines_checked_like_lf() {
  printf 'MQTT_PASSWORD=change-me\r\n' > placeholder.cfg
  printf 'MQTT_PASSWORD=%s\r\n' "$(fake_password)" > real.cfg
  git add placeholder.cfg
  expect_allowed
  git add real.cfg
  expect_blocked password-literal "real.cfg:1: password-literal: MQTT_PASSWORD=****"
  refute_reported $'\r' "a carriage return"
}

# Focus 2: paths with spaces are scanned and reported whole. A name with glob
# characters is a plain name too: notes[1].txt must not pull in notes1.txt.
test_path_with_spaces_reported_whole() {
  add_file "my config/wifi settings.h" "#define WIFI_PASSWORD \"$(fake_password)\""
  add_file "old certs/my server.pem" "# local"
  add_file "notes[1].txt" "# clean"
  add_file notes1.txt "MQTT_PASSWORD=$(fake_password)"
  expect_blocked password-literal "my config/wifi settings.h:1: password-literal" \
    ": old certs/my server.pem: forbidden-file" "notes1.txt:1: password-literal"
  refute_reported "notes[1].txt" "a hit blamed on notes[1].txt"
}

# Focus 3: a staged binary file neither crashes the checker nor is reported when
# nothing secret is in it. (A binary file holding a secret is blocked: see
# test_nul_file_scanned in test-check-no-secrets-rules.sh.)
test_binary_file_ignored() {
  printf 'PNG\0\0\377 just bytes \0\n' > image.png
  git add image.png
  expect_allowed
  run_checker --tree
  assert_allowed
}

# Focus 4: staging the deletion of a committed .env is allowed, and so is
# pushing that fix once the commit that added .env is already on the remote.
test_env_deletion_allowed() {
  git init -q --bare "$TEST_ROOT/env-deletion-remote.git"
  git remote add origin "$TEST_ROOT/env-deletion-remote.git"
  add_file .env "MQTT_PASSWORD=$(fake_password)"
  git commit -q -m "Add env by mistake"
  git push -q origin main
  git rm -q --cached .env
  expect_allowed
}

# Focus 5: pre-push stdin for a branch delete (all-zero local sha) exits 0,
# even with an unpushed secret in history, because a delete adds nothing.
test_branch_delete_push_allowed() {
  add_file settings.cfg "MQTT_PASSWORD=$(fake_password)"
  git commit -q -m "Add settings"
  run_checker --push origin <<< "(delete) $ZERO_SHA refs/heads/old $(git rev-parse HEAD)"
  assert_allowed
}

# Commit messages are scanned in push mode: a secret in a message is blocked, masked,
# and names the commit; a clean message passes. Staged mode has no message yet.
test_commit_message_scanned_on_push() {
  local pw bad
  pw=$(fake_password)
  add_file main.py "print(\"hello\")"
  git commit -q -m "Add main"
  add_file other.py "print(\"other\")"
  git commit -q -m "Add other" -m "MQTT_PASSWORD=$pw" -m "pushed with $(fake_github_token p)"
  bad=$(git rev-parse --short HEAD)
  run_push
  assert_blocked password-literal "check-no-secrets: commit-message:3: password-literal: MQTT_PASSWORD=**** (commit $bad)" \
    "check-no-secrets: commit-message:5: token-prefix: pushed with **** (commit $bad)"
  refute_reported "$pw" "the raw password"
  refute_reported "$(fake_github_token p)" "the raw token"
  assert_reported "check-no-secrets: 2 possible secret(s)."
}

# A clean commit message passes in push mode.
test_clean_commit_message_allowed_on_push() {
  add_file main.py "print(\"hello\")"
  git commit -q -m "Add main" -m "A second paragraph, with a URL like https://example.invalid/path."
  run_push
  assert_allowed
}

# Keep this call last: test_* functions defined below it would never run.
run_all_tests
