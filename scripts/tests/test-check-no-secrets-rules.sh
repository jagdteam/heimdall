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
  add_file settings.cfg "MQTT_PASSWORD=$(fake_password)" "export DB_PASSWD=$(fake_password)" \
    "MQTT_TOKEN=Change-Me"
  add_file config.yml "broker:" "  mqtt_secret: $(fake_password)"
  add_file docker-compose.yml "services:" "  grafana:" "    environment:" \
    "      - GF_SECURITY_ADMIN_PASSWORD=$(fake_password)" "      - \"MQTT_PASSWORD=$(fake_password)\""
  expect_blocked password-literal "settings.cfg:1: password-literal" \
    "settings.cfg:2: password-literal" "settings.cfg:3: password-literal" "config.yml:2: password-literal" \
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
  refute_reported "$(fake_password)" "the raw password, as the single-quoted default on line 2 would leak it"
}

# A long base64 or hex value given to a KEY name is blocked.
test_long_key_blocked() {
  add_file signing.cfg "SIGNING_KEY=$(fake_long_value)"
  add_file hmac.h "const char* HMAC_KEY = \"$(fake_long_value)\";"
  expect_blocked long-key "signing.cfg:1: long-key" "hmac.h:1: long-key"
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
  add_file app.cfg "MQTT_PASSWORD=change-me" "INFLUXDB_TOKEN=REPLACE_ME" \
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
  add_file app.cfg "MQTT_PASSWORD=\${MQTT_PASSWORD}" "INFLUXDB_TOKEN=\$INFLUX_TOKEN"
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
  add_file lookalike.cfg "MQTT_PASSWORD=$(printf '%s' "s3cret" "-1.2")"
  expect_blocked password-literal "conf.json:1: password-literal" "conf.json:2: password-literal" \
    "lookalike.cfg:1: password-literal"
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

# ---- Tests: HMDL-69, the gaps the first version of the checker let through ----
# File names are matched in any letter case, and private key, keystore, and
# certificate names, credential files, and every spelling of an env file are blocked.
test_forbidden_file_names_blocked() {
  add_file id_rsa "# local"
  add_file ssh/id_ed25519 "# local"
  add_file certs/a.crt "# local"
  add_file certs/a.jks "# local"
  add_file certs/a.pfx "# local"
  add_file certs/a.keystore "# local"
  add_file credentials.json "{}"
  add_file node/Secrets.h "# local"
  add_file node/secrets.h.bak "# local"
  add_file conf/.ENV "# local"
  add_file certs/ca.KEY "# local"
  add_file conf/prod.env "# local"
  add_file conf/.envrc "# local"
  expect_blocked forbidden-file ": id_rsa: forbidden-file" ": ssh/id_ed25519: forbidden-file" \
    ": certs/a.crt: forbidden-file" ": certs/a.jks: forbidden-file" ": certs/a.pfx: forbidden-file" \
    ": certs/a.keystore: forbidden-file" ": credentials.json: forbidden-file" \
    ": node/Secrets.h: forbidden-file" ": node/secrets.h.bak: forbidden-file" \
    ": conf/.ENV: forbidden-file" ": certs/ca.KEY: forbidden-file" \
    ": conf/prod.env: forbidden-file" ": conf/.envrc: forbidden-file"
}

# Public keys and the templates still pass by name, in any letter case.
test_public_key_and_template_names_allowed() {
  add_file keys/node-01.pub "-----BEGIN PUBLIC KEY-----" "not-a-real-key-body"
  add_file keys/server.pub "-----BEGIN PUBLIC KEY-----" "not-a-real-key-body"
  add_file ssh/id_rsa.pub "# public"
  add_file .env.example "MQTT_PASSWORD=change-me"
  add_file node/include/secrets.example.h "#define WIFI_PASSWORD \"change-me\""
  expect_allowed
}

# A value that only starts with $ is a password, not a reference: a reference is
# an environment-style name ($MQTT_PASSWORD, ${MQTT_PASSWORD}), not any word.
test_dollar_prefixed_password_blocked() {
  add_file app.cfg "MQTT_PASSWORD=\$$(fake_password)" "export DB_PASSWORD=\"\$$(fake_password)\"" \
    "INFLUXDB_TOKEN=\${$(fake_password)}" "MQTT_SECRET=\$MQTT_SECRET_$(fake_password)"
  expect_blocked password-literal "app.cfg:1: password-literal: MQTT_PASSWORD=****" \
    "app.cfg:2: password-literal" "app.cfg:3: password-literal" "app.cfg:4: password-literal"
  refute_reported "$(fake_password)" "the raw password"
}

# Real references pass, in env files, YAML, and shell scripts: $NAME, ${NAME},
# the same in quotes, ${NAME:?message}, ${NAME:-}, and a command substitution; in a
# shell script a lower-case local variable is a reference too.
# The values are single-quoted on purpose: the $ must reach the checker unexpanded.
# shellcheck disable=SC2016
test_real_references_allowed() {
  add_file app.cfg 'MQTT_PASSWORD=$MQTT_PASSWORD' 'MQTT_PASSWORD=${MQTT_PASSWORD}' \
    'MQTT_PASSWORD="$MQTT_PASSWORD"' 'MQTT_PASSWORD="${MQTT_PASSWORD:?set it in .env}"' \
    'GRAFANA_PASSWORD=${GRAFANA_PASSWORD:-}' 'INFLUXDB_TOKEN=$(openssl rand -hex 24)' 'DB_PASSWORD=$DB_PASSWORD_2'
  add_file run.sh 'password="$MQTT_PASSWORD"' 'token=$(cat /run/secrets/token)' 'password="$pw"' 'token=${tok}'
  add_file compose.yml '  password: ${MQTT_PASSWORD}' '  token: "$INFLUXDB_TOKEN"'
  expect_allowed
}

# A file with a NUL byte is scanned like text, so a password in it is blocked.
test_nul_file_scanned() {
  printf 'PNG\0\0\377 password = \"%s\"\n' "$(fake_password)" > image.png
  git add image.png
  expect_blocked password-literal "image.png:1: password-literal"
  refute_reported "$(fake_password)" "the raw password"
}

# A file marked -diff or binary in .gitattributes is scanned too: git would
# otherwise show it as "Binary files differ" and the checker would see no lines.
test_marked_binary_file_scanned() {
  add_file .gitattributes "*.dat -diff" "*.bin binary"
  add_file blob.dat "MQTT_PASSWORD=$(fake_password)"
  add_file blob.bin "api_token = \"$(fake_password)\""
  expect_blocked password-literal "blob.dat:1: password-literal: MQTT_PASSWORD=****" \
    "blob.bin:1: password-literal"
  refute_reported "$(fake_password)" "the raw password"
}

# A binary file with nothing secret in it still passes silently.
test_clean_binary_file_allowed() {
  printf '\0\001\002\377\376 just bytes\n\200\0' > image.png
  printf 'MQTT_PORT=8883\n' > blob.dat
  add_file .gitattributes "*.dat -diff"
  git add image.png blob.dat
  expect_allowed
}

# Names beyond PASSWORD, PASSWD, SECRET, TOKEN, and KEY are checked: PSK, PWD,
# PW, PASS, a passphrase, and an SSID, in any case or camelCase.
test_other_secret_names_blocked() {
  add_file wifi.cfg "WIFI_PW=$(fake_password)" "PWD=$(fake_password)" "psk=$(fake_password)" \
    "passphrase: \"$(fake_password)\"" "const char* wifiPass = \"$(fake_password)\";" \
    "WIFI_PASS = \"$(fake_password)\""
  add_file wifi.h "#define WIFI_SSID \"$(fake_password)\"" "const char* ssid = \"$(fake_password)\";"
  expect_blocked password-literal "wifi.cfg:1: password-literal: WIFI_PW=****" \
    "wifi.cfg:2: password-literal" "wifi.cfg:3: password-literal" "wifi.cfg:4: password-literal" \
    "wifi.cfg:5: password-literal" "wifi.cfg:6: password-literal" \
    "wifi.h:1: password-literal: #define WIFI_SSID \"****\"" "wifi.h:2: password-literal"
  refute_reported "$(fake_password)" "the raw password"
}

# Words that only contain those letters are not secret names, and placeholders
# and references pass under the new names too.
test_other_secret_names_not_overreaching() {
  add_file words.py "status = \"passed\"" "compass = \"north\"" "bypass = \"yes\"" \
    "pwd = os.getcwd()" "PASSENGER = \"adult\"" "passport = \"ok\"" "Pwdir = \"x\""
  add_file wifi.cfg "WIFI_PW=change-me" "PWD=\$(pwd)" "psk=<your-psk>" "ssid:" "WIFI_PASS=\${WIFI_PASS}"
  add_file wifi.h "#define WIFI_SSID \"<your-wifi-ssid>\""
  add_file wifi.test.ts "const w = { ssid: \"TELLO-TEST\", signalPct: 71 };"
  expect_allowed
}

# Credentials inside a URL are blocked and the password is masked.
test_url_credentials_blocked() {
  add_file client.py "broker = \"mqtts://node:$(fake_password)@broker.example.invalid:8883\""
  add_file notes.txt "see postgres://admin:$(fake_password)@db/app and ftp://u:$(fake_password)@h"
  add_file config.yml "url: http://u:$(fake_password)@localhost:8086"
  expect_blocked url-credentials "client.py:1: url-credentials: broker = \"mqtts://node:****@broker.example.invalid:8883\"" \
    "notes.txt:1: url-credentials: see postgres://admin:****@db/app and ftp://u:****@h" \
    "config.yml:1: url-credentials"
  refute_reported "$(fake_password)" "the raw password"
}

# URLs without a password, with a placeholder or reference, or with an @ after
# the path pass. The values are single-quoted so the $ reaches the checker unexpanded.
# shellcheck disable=SC2016
test_urls_allowed() {
  add_file urls.txt 'mqtts://node:${MQTT_PASSWORD}@broker:8883' 'mqtts://node:$MQTT_PASSWORD@broker' \
    'https://user:<password>@example.invalid' 'https://user:change-me@example.invalid' \
    'https://user@example.invalid/path' 'http://localhost:8086' 'git@github.com:org/repo.git' \
    'https://example.invalid:8080/a@b' 'mqtts://user:@broker' 'mqtts://node:$(cat pw)@broker' \
    'url = f"mqtts://{user}:{password}@{host}"' 'mqtts://%s:%s@broker' 'mqtts://%(user)s:%(password)s@broker'
  expect_allowed
}

# A KEY name given a letters-and-digits value of 16 to 31 characters is blocked as long-key.
test_short_key_blocked() {
  add_file signing.cfg "API_KEY=$(fake_short_value)"
  add_file hmac.h "const char* HMAC_KEY = \"$(fake_short_value)\";"
  expect_blocked long-key "signing.cfg:1: long-key: API_KEY=****" "hmac.h:1: long-key"
  refute_reported "$(fake_short_value)" "the raw key"
}

# KEY names with words, names, or numbers given as values pass.
test_short_key_lookalikes_allowed() {
  add_file keys.py "CACHE_KEY = \"user_profile_cache\"" "key = \"timestamp\"" \
    "KEY_ALGORITHM = \"ecdsa-with-SHA256\"" "KEY_ID = \"node-01\"" "API_KEY = \"1234567890123456\""
  add_file pins.h "#define KEY_PIN 32"
  expect_allowed
}

# The Python annotated default applies to .py files only: in C++ and JavaScript
# the same shape is a switch case or an if, not a literal.
test_annotated_form_only_in_python() {
  add_file sw.cpp "case TOKEN_A: name = \"x\";" "if (!password) { error = \"x\"; }"
  add_file sw.js "if (!password) error = \"x\";" "case TOKEN_A: name = \"x\"; break;"
  expect_allowed
}

# A hit never shows a raw value: a quoted type before the default masks the
# default after it too, as in a password given a quoted type and then a value.
test_quoted_annotation_value_masked() {
  add_file settings.py "password: \"str\" = \"$(fake_password)\""
  expect_blocked password-literal "settings.py:1: password-literal"
  refute_reported "$(fake_password)" "the raw password"
}

# Keep this call last: test_* functions defined below it would never run.
run_all_tests
