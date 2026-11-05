#!/usr/bin/env bash
# Tests for scripts/check-no-secrets.sh, in plain bash so they run wherever the
# checker runs. Each test_* runs in its own throwaway git repo with fake secrets
# glued from pieces at runtime (so no line here looks like one), then checks the
# checker's exit code and rule. The harness is in helpers.sh next to this file.
# Run from the repo root: bash scripts/tests/test-check-no-secrets.sh

# Tests are found by name at runtime, which shellcheck cannot see (SC2329: "never invoked").
# shellcheck disable=SC2329

# shellcheck source-path=SCRIPTDIR source=helpers.sh
source "$(dirname "$0")/helpers.sh" || exit 1

# ---- Tests: each content rule is blocked in staged and push mode ----
# A PEM private key block is blocked, with or without a word before PRIVATE.
test_private_key_blocked() {
  add_file id_rsa "$(fake_pem_begin "RSA ")" "not-a-real-key-body"
  add_file plain.txt "$(fake_pem_begin "")" "not-a-real-key-body"
  expect_blocked private-key "id_rsa:1: private-key" "plain.txt:1: private-key"
}

# An AWS access key id is blocked by its AKIA prefix.
test_aws_key_blocked() {
  add_file deploy.sh "AWS_ACCESS_KEY_ID=$(fake_aws_id)"
  expect_blocked token-prefix "deploy.sh:1: token-prefix"
}

# GitHub tokens are blocked: every classic kind letter, and fine-grained github_pat_.
test_github_token_blocked() {
  add_file ci.cfg "auth $(fake_github_token p)" "auth $(fake_github_token o)" \
    "auth $(fake_github_token u)" "auth $(fake_github_token s)" \
    "auth $(fake_github_token r)" "auth $(printf '%s' "github" "_pat_" "11AAAA0000bbbb_cccc")"
  expect_blocked token-prefix "ci.cfg:1: token-prefix" "ci.cfg:2: token-prefix" \
    "ci.cfg:3: token-prefix" "ci.cfg:4: token-prefix" "ci.cfg:5: token-prefix" "ci.cfg:6: token-prefix"
}

# Slack tokens are blocked: xoxb-, xoxa-, xoxp-, xoxr-, and xoxs-.
test_slack_token_blocked() {
  add_file notify.cfg "hook $(fake_slack_token b)" "hook $(fake_slack_token a)" \
    "hook $(fake_slack_token p)" "hook $(fake_slack_token r)" "hook $(fake_slack_token s)"
  expect_blocked token-prefix "notify.cfg:1: token-prefix" "notify.cfg:2: token-prefix" \
    "notify.cfg:3: token-prefix" "notify.cfg:4: token-prefix" "notify.cfg:5: token-prefix"
}

# A Google API key is blocked by its AIza prefix.
test_google_key_blocked() {
  add_file maps.js "const maps = '$(fake_google_id)';"
  expect_blocked token-prefix "maps.js:1: token-prefix"
}

# A human-chosen password in a C define is blocked by its PASSWORD name alone.
test_human_password_blocked() {
  add_file wifi.h "#define WIFI_PASSWORD \"$(fake_password)\""
  expect_blocked password-literal "wifi.h:1: password-literal"
}

# Passwords are blocked in env files (with or without export) and in YAML,
# including a compose environment: list item (- NAME=value, also quoted).
# Placeholders match exactly: Change-Me is not change-me, so it is blocked.
test_env_and_yaml_passwords_blocked() {
  add_file settings.env "MQTT_PASSWORD=$(fake_password)" "export DB_PASSWD=$(fake_password)" \
    "MQTT_TOKEN=Change-Me"
  add_file config.yml "broker:" "  mqtt_secret: $(fake_password)"
  add_file docker-compose.yml "services:" "  grafana:" "    environment:" \
    "      - GF_SECURITY_ADMIN_PASSWORD=$(fake_password)" "      - \"MQTT_PASSWORD=$(fake_password)\""
  expect_blocked password-literal "settings.env:1: password-literal" \
    "settings.env:2: password-literal" "settings.env:3: password-literal" "config.yml:2: password-literal" \
    "docker-compose.yml:4: password-literal" "docker-compose.yml:5: password-literal"
}

# Quoted literals in code are blocked: Python, JavaScript, JSON, and C pointers
# and char arrays (with or without const, static, or a size).
test_code_passwords_blocked() {
  add_file client.py "client.connect(host, password=\"$(fake_password)\")"
  add_file app.js "const opts = { authToken: '$(fake_password)' };"
  add_file conf.json "{ \"api_secret\": \"$(fake_password)\" }"
  add_file node.cpp "const char* MQTT_PASSWORD = \"$(fake_password)\";" \
    "char wifi_password[] = \"$(fake_password)\";" "static const char MQTT_PASSWORD[64] = \"$(fake_password)\";"
  expect_blocked password-literal "client.py:1: password-literal" "app.js:1: password-literal" \
    "conf.json:1: password-literal" "node.cpp:1: password-literal" "node.cpp:2: password-literal" \
    "node.cpp:3: password-literal"
}

# A long base64 or hex value given to a KEY name is blocked.
test_long_key_blocked() {
  add_file signing.env "SIGNING_KEY=$(fake_long_value)"
  add_file hmac.h "const char* HMAC_KEY = \"$(fake_long_value)\";"
  expect_blocked long-key "signing.env:1: long-key" "hmac.h:1: long-key"
}

# Files that must never be committed are blocked by name, even when renamed into one.
test_forbidden_files_blocked() {
  add_file notes.txt "# notes"
  git commit -q -m "Add notes"
  git mv notes.txt .env.production
  add_file .env "# local"
  add_file config/.env.local "# local"
  add_file node/include/secrets.h "# local"
  add_file certs/server.pem "# local"
  add_file certs/device.key "# local"
  add_file certs/bundle.p12 "# local"
  expect_blocked forbidden-file ": .env.production: forbidden-file" ": .env: forbidden-file" \
    ": config/.env.local: forbidden-file" ": node/include/secrets.h: forbidden-file" \
    ": certs/server.pem: forbidden-file" ": certs/device.key: forbidden-file" \
    ": certs/bundle.p12: forbidden-file"
}

# ---- Tests: what must pass, in staged and push mode ----
# The allowed placeholders pass in every literal form, with quotes or spaces around them.
test_placeholders_allowed() {
  add_file app.env "MQTT_PASSWORD=change-me" "INFLUXDB_TOKEN=REPLACE_ME" \
    "GRAFANA_ADMIN_PASSWORD=" "export MQTT_SECRET=\"<your-secret>\""
  add_file config.yml "password: change-me" "token: \"<your-token>\"" "secret:" \
    "  - MQTT_PASSWORD=change-me"
  add_file wifi.h "#define WIFI_PASSWORD \"change-me\"" \
    "const char* MQTT_PASSWORD = \" REPLACE_ME \";" "char wifi_password[] = \"change-me\";"
  expect_allowed
}

# References to values kept elsewhere pass: $VAR and ${VAR}, and unquoted code.
# In code, name: value is a type or an expression, so the YAML form only
# applies to .yml and .yaml files.
test_references_allowed() {
  add_file app.env "MQTT_PASSWORD=\${MQTT_PASSWORD}" "INFLUXDB_TOKEN=\$INFLUX_TOKEN"
  add_file compose.yml "  password: \${MQTT_PASSWORD}" "  token: \"\${INFLUXDB_TOKEN}\"" \
    "      - GF_SECURITY_ADMIN_PASSWORD=\${GRAFANA_ADMIN_PASSWORD}"
  add_file server.py "password = os.environ[\"MQTT_PASSWORD\"]" "token = cfg.password" \
    "    mqtt_password: str"
  add_file app.js "  password: cfg.password,"
  expect_allowed
}

# A KEY name with a short, non-secret value passes, such as a pin number.
test_key_pin_allowed() {
  add_file pins.h "#define KEY_PIN 32" "const int KEY_LED_PIN = 13;"
  expect_allowed
}

# The secrets.h include guard (a SECRET name with no value) in secrets.example.h passes.
test_include_guard_allowed() {
  add_file guard.h "#ifndef SECRETS_H" "#define SECRETS_H" "#endif  // SECRETS_H"
  expect_allowed
}

# An ordinary source file passes silently.
test_clean_file_allowed() {
  add_file main.py "import os" "" "PORT = 8883" "print(\"hello\")"
  expect_allowed
}

# The committed templates pass: .env.example and secrets.example.h.
test_env_example_allowed() {
  add_file .env.example "MQTT_HOST=<your-broker-hostname>" "MQTT_PASSWORD=change-me"
  add_file node/include/secrets.example.h "#define WIFI_PASSWORD \"change-me\""
  expect_allowed
}

# ---- Tests: push mode, tree mode, output, and usage ----
# A secret added then removed is still blocked on push, naming the commit that added it.
test_added_then_removed_blocked_on_push() {
  local added
  add_file settings.env "MQTT_PASSWORD=$(fake_password)"
  git commit -q -m "Add settings"
  added=$(git rev-parse --short HEAD)
  add_file settings.env "MQTT_PASSWORD=change-me"
  git commit -q -m "Remove the password"
  run_push
  assert_blocked password-literal \
    "check-no-secrets: settings.env:1: password-literal: MQTT_PASSWORD=**** (commit $added)"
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
# number is where the change sits: line 4 of app.env here.
test_output_masks_value() {
  local pw
  pw=$(fake_password)
  add_file app.env "MQTT_HOST=localhost" "MQTT_PORT=8883" "MQTT_USERNAME=node"
  git commit -q -m "Add app env"
  add_file app.env "MQTT_HOST=localhost" "MQTT_PORT=8883" "MQTT_USERNAME=node" "MQTT_PASSWORD=$pw"
  add_file client.py "connect(user=\"node\", password=\"$pw\", token=\"$(fake_github_token p)\")" \
    "password = \"Pa'ss$pw\"" "{ \"api_secret\": \"ab\\\"cd$pw\" }" \
    "connect(user_password=\"$pw\", admin_password=\"${pw}2024\")"
  add_file wifi.h "#define WIFI_PASSWORD \"it's-$pw\"" "#define MQTT_PASSWORD \"'$pw'\""
  add_file db.env "DB_SECRET=postgres://u:$pw@h/?t=$(fake_github_token p)"
  run_checker --staged
  assert_status 1
  assert_line "check-no-secrets: app.env:4: password-literal: MQTT_PASSWORD=****"
  assert_line "check-no-secrets: client.py:1: token-prefix: connect(user=\"node\", password=\"****\", token=\"****\")"
  assert_line "check-no-secrets: client.py:2: password-literal: password = \"****\""
  assert_line "check-no-secrets: client.py:3: password-literal: { \"api_secret\": \"****\" }"
  assert_line "check-no-secrets: client.py:4: password-literal: connect(user_password=\"****\", admin_password=\"****\")"
  assert_line "check-no-secrets: wifi.h:1: password-literal: #define WIFI_PASSWORD \"****\""
  assert_line "check-no-secrets: wifi.h:2: password-literal: #define MQTT_PASSWORD \"****\""
  assert_line "check-no-secrets: db.env:1: token-prefix: DB_SECRET=****"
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
  printf 'MQTT_PASSWORD=change-me\r\n' > placeholder.env
  printf 'MQTT_PASSWORD=%s\r\n' "$(fake_password)" > real.env
  git add placeholder.env
  expect_allowed
  git add real.env
  expect_blocked password-literal "real.env:1: password-literal: MQTT_PASSWORD=****"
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

# Focus 3: a staged binary file neither crashes the checker nor is reported,
# even with text inside that would trip a rule if it were read as lines.
test_binary_file_ignored() {
  printf 'PNG\0\0\377 password = \"%s\"\n' "$(fake_password)" > image.png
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
  add_file settings.env "MQTT_PASSWORD=$(fake_password)"
  git commit -q -m "Add settings"
  run_checker --push origin <<< "(delete) $ZERO_SHA refs/heads/old $(git rev-parse HEAD)"
  assert_allowed
}

# Keep this call last: test_* functions defined below it would never run.
run_all_tests
