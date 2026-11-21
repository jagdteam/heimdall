#!/usr/bin/env bash
# Shared harness for every test-*.sh file in this folder, which each source
# this file: fake secret builders, a fresh git repo per test, ways to
# run the checker, the assertions, and the runner. Plain bash 3.2, no test framework.

# The checker lives one folder up from this file.
CHECKER="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/check-no-secrets.sh"

# Ignore this machine's global and system git config (hooks, commit signing,
# default branch), so the results are the same on every laptop and in CI.
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1

# The sha pre-push sends for a ref that does not exist yet or is being deleted.
ZERO_SHA=0000000000000000000000000000000000000000

# One scratch folder holds every test repo; it is removed however the run ends.
TEST_ROOT=$(mktemp -d) || exit 1
trap 'rm -rf "$TEST_ROOT"' EXIT

# GIT_CONFIG_GLOBAL does not cover the per-user ignore and attributes files
# (~/.config/git/ignore and attributes), so point them at an empty folder too.
export XDG_CONFIG_HOME="$TEST_ROOT/xdg"

# ---- Fake secrets, each glued from pieces at runtime so no line here matches a rule ----

# A human-style Wi-Fi password, the kind people pick themselves. The word has
# no link to the team or the project; only its shape matters.
fake_password() { printf '%s' "sun" "flower42"; }
# An AWS access key id: AKIA plus 16 capitals or digits.
fake_aws_id() { printf '%s' "AK" "IA" "TESTONLY0000FAKE"; }
# A classic GitHub token: gh, the kind letter given (p, o, u, s, r), _, 36 letters or digits.
fake_github_token() { printf '%s' "gh" "$1" "_" "abcdefghijklmnopqrstuvwxyz0123456789"; }
# A Slack token: xox, the kind letter given (b, a, p, r, s), -, then letters and digits.
fake_slack_token() { printf '%s' "xo" "x$1" "-" "1234567890-abcdefghij"; }
# A Google API key: AIza plus 35 letters, digits, _ or -.
fake_google_id() { printf '%s' "AI" "za" "abcdefghijklmnopqrstuvwxyz012345678"; }
# A 40-character base64-looking value, long enough for the long-key rule.
fake_long_value() { printf '%s' "abcdefghijklmnopqrst" "uvwxyzABCDEFGHIJKLMN"; }
# A 16-character letters-and-digits value, too short for the 32-character long-key rule.
fake_short_value() { printf '%s' "abcd1234" "efgh5678"; }
# The first line of a PEM private key block, with the word given before PRIVATE
# ("RSA ", "OPENSSH ", or "" for none).
fake_pem_begin() { printf '%s' "-----BEGIN ${1}PRIV" "ATE KEY-----"; }

# ---- Running the checker ----

# Writes the given lines to a file, making its folders as needed, and stages it.
# A failed git add stops the test with that cause, not a misleading checker result.
add_file() {
  local path=$1
  shift
  mkdir -p "$(dirname "$path")"
  printf '%s\n' "$@" > "$path"
  if ! git add -- "$path"; then
    echo "  add_file: git add $path failed"
    exit 1
  fi
}

# Runs the checker with the given arguments. Its exit code goes in $status and
# its stderr in the file $ERR; stderr is never printed, in case it holds a value.
run_checker() {
  ran="check-no-secrets $*"
  ran=${ran% }   # no trailing space when there are no arguments
  "$CHECKER" "$@" 2> "$ERR"
  status=$?
}

# Makes a folder with a fake command of the given name that always fails, and
# prints the folder, to put first on PATH and show the checker fails closed.
broken_tool_dir() {
  local dir="$TEST_ROOT/broken-$1"
  mkdir -p "$dir" && printf '#!/bin/sh\nexit 1\n' > "$dir/$1" && chmod +x "$dir/$1"
  printf '%s' "$dir"
}

# Runs push mode with the stdin pre-push gets when HEAD goes to a new branch on origin.
run_push() {
  run_checker --push origin <<< "refs/heads/main $(git rev-parse HEAD) refs/heads/main $ZERO_SHA"
}

# ---- Assertions: each failure prints the command and what was expected, then
# exits the test's subshell. None of them prints a fake value. ----

# Fails the test unless the last run exited with the given code.
assert_status() {
  if [ "$status" != "$1" ]; then
    echo "  $ran: exited $status, expected $1"
    exit 1
  fi
}

# Fails the test unless the last run's stderr contains the given text.
assert_reported() {
  if ! grep -qF -- "$1" "$ERR"; then
    echo "  $ran: stderr lacks \"$1\""
    exit 1
  fi
}

# Fails the test unless one whole line of the last run's stderr is exactly the
# text, so a masked line with anything left over (****leak) still fails.
assert_line() {
  if ! grep -qxF -- "$1" "$ERR"; then
    echo "  $ran: stderr has no line \"$1\""
    exit 1
  fi
}

# Fails the test if the last run's stderr contains the text. The second
# argument describes the text for the message, so a fake value is never echoed.
refute_reported() {
  if grep -qF -- "$1" "$ERR"; then
    echo "  $ran: stderr shows $2"
    exit 1
  fi
}

# Asserts the last run exited 1 and its stderr names the rule and every text after it.
assert_blocked() {
  local rule=$1 text
  shift
  assert_status 1
  assert_reported ": $rule: "
  for text in "$@"; do assert_reported "$text"; done
}

# Asserts the last run exited 0 and printed nothing.
assert_allowed() {
  assert_status 0
  if [ -s "$ERR" ]; then
    echo "  $ran: printed to stderr, expected nothing"
    exit 1
  fi
}

# Expects the staged files to be blocked as assert_blocked checks, in staged
# mode (pre-commit) and again in push mode once committed (pre-push).
expect_blocked() {
  run_checker --staged
  assert_blocked "$@"
  git commit -q -m "Add test files"
  run_push
  assert_blocked "$@"
}

# Expects the staged files to pass silently in staged mode and, once committed, in push mode.
expect_allowed() {
  run_checker --staged
  assert_allowed
  git commit -q -m "Add test files"
  run_push
  assert_allowed
}

# ---- Runner ----

# Runs one test inside a fresh repo of its own. The caller runs this in a
# subshell, so a failed assertion's exit, or a cd, cannot leak into other tests.
run_test() {
  ERR="$TEST_ROOT/$1.stderr"
  mkdir "$TEST_ROOT/$1" && cd "$TEST_ROOT/$1" || exit 1
  git init -q -b main
  git config user.name "Secret Check Test"
  git config user.email "test@example.invalid"
  "$1"
}

# Runs every test_* function, prints ok or FAIL for each (with the reason under
# a failure), and exits 1 if any test failed.
run_all_tests() {
  local name reason failed=0
  for name in $(declare -F | awk '$3 ~ /^test_/ { print $3 }'); do
    if reason=$(run_test "$name" 2>&1); then
      echo "ok $name"
    else
      echo "FAIL $name"
      failed=1
    fi
    if [ -n "$reason" ]; then echo "$reason"; fi
  done
  exit "$failed"
}
