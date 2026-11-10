#!/usr/bin/env bash
# Tests for the rules of scripts/check-no-secrets.sh: each content rule and
# literal form is blocked, and placeholders, references, and ordinary code pass,
# in staged and push mode. Each test_* runs in its own throwaway git repo with
# fake secrets glued from pieces at runtime (so no line here looks like one),
# then checks the checker's exit code and rule. The harness is in helpers.sh
# next to this file; test-check-no-secrets-modes.sh covers the modes and edge cases.
# Run from the repo root: bash scripts/tests/test-check-no-secrets-rules.sh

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

# A Python annotated default is a literal too: name: type = "value" with a plain,
# Optional, or union type, also as a def parameter, and the value is masked whole.
# Line 2's masked text is not asserted: written here with its quotes, it would
# itself be an annotated default, and the pre-commit hook would refuse this file.
test_annotated_defaults_blocked() {
  add_file settings.py "mqtt_password: str = \"$(fake_password)\"" \
    "password: Optional[str] = '$(fake_password)'" "password: str | None = \"$(fake_password)\"" \
    "def connect(host: str, password: str = \"$(fake_password)\") -> None:"
  expect_blocked password-literal "settings.py:1: password-literal: mqtt_password: str = \"****\"" \
    "settings.py:2: password-literal" \
    "settings.py:3: password-literal: password: str | None = \"****\"" \
    "settings.py:4: password-literal: def connect(host: str, password: str = \"****\") -> None:"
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
  add_file settings.py "mqtt_password: str = \"change-me\""
  expect_allowed
}

# References to values kept elsewhere pass: $VAR and ${VAR}, and unquoted code.
# In code, name: value is a type or an expression, so the YAML form only
# applies to .yml and .yaml files. A Python type with no default, or with a
# default that is not a quoted literal, passes too.
test_references_allowed() {
  add_file app.env "MQTT_PASSWORD=\${MQTT_PASSWORD}" "INFLUXDB_TOKEN=\$INFLUX_TOKEN"
  add_file compose.yml "  password: \${MQTT_PASSWORD}" "  token: \"\${INFLUXDB_TOKEN}\"" \
    "      - GF_SECURITY_ADMIN_PASSWORD=\${GRAFANA_ADMIN_PASSWORD}"
  add_file server.py "password = os.environ[\"MQTT_PASSWORD\"]" "token = cfg.password" \
    "    mqtt_password: str" "password: str = os.environ[\"MQTT_PASSWORD\"]" \
    "token: Optional[str] = None"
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

# npm version ranges pass even under a TOKEN-ish package name, as in a lockfile.
test_version_ranges_allowed() {
  add_file package-lock.json "    \"js-tokens\": \"^4.0.0\"," "    \"token-stream\": \"~1.2.3\"" \
    "    \"tokenizer\": \"3.1.3\"" "    \"some-token\": \">=2.0.0\"" "    \"tokenizer\": \"1.x\""
  expect_allowed
}

# A secret that only looks like a version is still blocked: letters before the digits.
test_version_lookalikes_blocked() {
  add_file conf.json "{ \"api_token\": \"$(fake_password)\" }" "{ \"api_token\": \"^$(fake_password)\" }"
  add_file lookalike.env "MQTT_PASSWORD=$(printf '%s' "s3cret" "-1.2")"
  expect_blocked password-literal "conf.json:1: password-literal" "conf.json:2: password-literal" \
    "lookalike.env:1: password-literal"
}

# Version-looking secrets in a source file are blocked: the skip is for npm manifests only.
test_version_lookalikes_in_source_blocked() {
  add_file config.py "MQTT_PASSWORD = \"$(printf '%s' "0.0-" "Xk3pQ7" "mZr9Tw")\""     "api_token = \"$(printf '%s' "2.1+" "9f8e7d" "6c5b4a")\""     "PIN_SECRET = \"$(printf '%s' "2026." "11." "10")\""
  expect_blocked password-literal "config.py:1: password-literal" "config.py:2: password-literal"     "config.py:3: password-literal"
}

# The same version range passes in package-lock.json and is blocked in config.py.
test_version_range_only_in_manifest() {
  add_file package-lock.json "    \"js-tokens\": \"^4.0.0\""
  expect_allowed
  add_file config.py "    \"js-tokens\": \"^4.0.0\""
  expect_blocked password-literal "config.py:1: password-literal"
}

# Keep this call last: test_* functions defined below it would never run.
run_all_tests
