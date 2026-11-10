#!/usr/bin/env bash
# Shared harness for every test-*.sh file in this folder, which each source
# this file: a scratch folder, the assertions, and the runner. Plain bash 3.2,
# no test framework, the same shape as scripts/tests/helpers.sh.

# INFRA_DIR is used by the test files that source this one, and $status and
# $ran are set by them, which shellcheck cannot see when it checks this file
# alone (SC2034: "appears unused", SC2154: "referenced but not assigned").
# shellcheck disable=SC2034,SC2154

# The infra folder under test, one folder up from this file, made absolute so
# tests can cd anywhere.
INFRA_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# One scratch folder holds every test's files; it is removed however the run
# ends. A test file that starts containers adds its own cleanup before this.
TEST_ROOT=$(mktemp -d) || exit 1
trap 'rm -rf "$TEST_ROOT"' EXIT

# ---- Assertions: each failure prints what was expected, then exits the
# test's subshell. None of them prints a password. ----

# Fails the test unless the last run exited with the given code.
assert_status() {
  if [ "$status" != "$1" ]; then
    echo "  $ran: exited $status, expected $1"
    exit 1
  fi
}

# Fails the test if the last run exited 0, for commands that must be refused.
assert_failed() {
  if [ "$status" = 0 ]; then
    echo "  $ran: exited 0, expected a failure"
    exit 1
  fi
}

# Fails the test unless the file $OUT, the last run's output, is exactly the
# given lines in order. Each expected line is a separate argument.
assert_output() {
  local expected
  expected=$(printf '%s\n' "$@")
  if [ "$(cat "$OUT")" != "$expected" ]; then
    echo "  $ran: output was:"
    sed 's/^/    /' "$OUT"
    echo "  expected:"
    printf '    %s\n' "$@"
    exit 1
  fi
}

# Fails the test unless the file $OUT contains the given text.
assert_output_has() {
  if ! grep -qF -- "$1" "$OUT"; then
    echo "  $ran: output lacks \"$1\""
    exit 1
  fi
}

# ---- Runner ----

# Runs one test in a fresh scratch folder of its own. The caller runs this in
# a subshell, so a failed assertion's exit, or a cd, cannot leak into other tests.
run_test() {
  OUT="$TEST_ROOT/$1.out"
  mkdir "$TEST_ROOT/$1" && cd "$TEST_ROOT/$1" || exit 1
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
  return "$failed"
}
