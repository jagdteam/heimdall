#!/usr/bin/env bash
# Tests for scripts/ci-scan-new-commits.sh, CI's scan of every commit in
# BASE..HEAD. Each test_* builds commits in its own throwaway git repo with
# fake secrets glued from pieces at runtime (so no line here looks like one),
# runs the scan with shas the way the workflow passes them, and checks the exit
# code, the rule, and that the scan's temporary ref is gone afterwards. The
# harness is in helpers.sh next to this file.
# Run from the repo root: bash scripts/tests/test-ci-scan-new-commits.sh

# Tests are found by name at runtime, which shellcheck cannot see (SC2329: "never invoked").
# shellcheck disable=SC2329

# shellcheck source-path=SCRIPTDIR source=helpers.sh
source "$(dirname "$0")/helpers.sh" || exit 1

# The script under test, one folder up from this file. Made absolute now,
# because each test runs from inside its own temporary repo.
CI_SCAN="$(cd "$(dirname "$0")/.." && pwd)/ci-scan-new-commits.sh"

# ---- Running the scan and checking its cleanup ----

# Runs the CI scan with the given BASE and HEAD. Its exit code goes in $status
# and its stderr in the file $ERR; stderr is never printed, in case it holds a value.
run_ci_scan() {
  ran="ci-scan-new-commits $*"
  bash "$CI_SCAN" "$@" 2> "$ERR"
  status=$?
}

# Fails the test if the scan left its temporary ref behind, which would hide
# those commits from a later scan in the same clone.
refute_base_ref() {
  if git show-ref --verify --quiet refs/remotes/ci-base/main; then
    echo "  $ran: left refs/remotes/ci-base/main behind"
    exit 1
  fi
}

# ---- Tests ----
# A secret added in one commit and removed in the next, both after BASE, is
# blocked, naming the commit that added it.
test_added_then_removed_in_range_blocked() {
  local base added
  add_file main.py "print(\"hello\")"
  git commit -q -m "Add main"
  base=$(git rev-parse HEAD)
  add_file settings.cfg "MQTT_PASSWORD=$(fake_password)"
  git commit -q -m "Add settings"
  added=$(git rev-parse --short HEAD)
  add_file settings.cfg "MQTT_PASSWORD=change-me"
  git commit -q -m "Remove the password"
  run_ci_scan "$base" "$(git rev-parse HEAD)"
  assert_blocked password-literal \
    "check-no-secrets: settings.cfg:1: password-literal: MQTT_PASSWORD=**** (commit $added)"
  refute_base_ref
}

# Only commits after BASE are scanned: a secret already in BASE's history is
# not reported again (CI reported it when that commit came in), and a clean
# range passes silently.
test_clean_range_allowed() {
  local base
  add_file settings.cfg "MQTT_PASSWORD=$(fake_password)"
  git commit -q -m "Add settings"
  base=$(git rev-parse HEAD)
  add_file main.py "print(\"hello\")"
  git commit -q -m "Add main"
  run_ci_scan "$base" "$(git rev-parse HEAD)"
  assert_allowed
  refute_base_ref
}

# An all-zero or empty BASE, which GitHub sends for the first push of a
# branch, scans every commit reachable from HEAD.
test_zero_base_scans_every_commit() {
  local head
  add_file settings.cfg "MQTT_PASSWORD=$(fake_password)"
  git commit -q -m "Add settings"
  add_file settings.cfg "MQTT_PASSWORD=change-me"
  git commit -q -m "Remove the password"
  head=$(git rev-parse HEAD)
  run_ci_scan "$ZERO_SHA" "$head"
  assert_blocked password-literal "settings.cfg:1: password-literal"
  run_ci_scan "" "$head"
  assert_blocked password-literal "settings.cfg:1: password-literal"
}

# The old head of a branch that was force-pushed: a full sha this clone lacks,
# as GitHub sends it in the push event's before field.
GONE_SHA=3333333333333333333333333333333333333333

# Makes the given commit origin/main, as CI's clone of the repo has it.
set_origin_main() {
  git update-ref refs/remotes/origin/main "$1"
}

# After a force push, BASE is gone from CI's clone. The scan then covers the
# commits on HEAD that origin/main lacks, says so, and passes when they are
# clean; a secret already in main's history is not reported again.
test_force_pushed_branch_scans_what_main_lacks() {
  add_file settings.cfg "MQTT_PASSWORD=$(fake_password)"
  git commit -q -m "Add settings"
  add_file settings.cfg "MQTT_PASSWORD=change-me"
  git commit -q -m "Remove the password"
  set_origin_main HEAD
  git switch -q -c feature
  add_file main.py "print(\"hello\")"
  git commit -q -m "Add main"
  run_ci_scan "$GONE_SHA" "$(git rev-parse HEAD)"
  assert_status 0
  assert_reported "BASE $GONE_SHA is not in this clone"
  assert_reported "the commits on HEAD that origin/main lacks"
  refute_base_ref
}

# A secret added and removed in a force-pushed branch's commits is still
# blocked, naming the commit that added it.
test_force_pushed_branch_secret_blocked() {
  local added
  add_file main.py "print(\"hello\")"
  git commit -q -m "Add main"
  set_origin_main HEAD
  git switch -q -c feature
  add_file settings.cfg "MQTT_PASSWORD=$(fake_password)"
  git commit -q -m "Add settings"
  added=$(git rev-parse --short HEAD)
  add_file settings.cfg "MQTT_PASSWORD=change-me"
  git commit -q -m "Remove the password"
  run_ci_scan "$GONE_SHA" "$(git rev-parse HEAD)"
  assert_blocked password-literal \
    "check-no-secrets: settings.cfg:1: password-literal: MQTT_PASSWORD=**** (commit $added)"
  refute_base_ref
}

# When main lacks none of HEAD's commits (a force push to main itself) or the
# clone has no origin/main, the scan covers every commit reachable from HEAD,
# since scanning more is safe and scanning nothing is not.
test_force_push_with_nothing_off_main_scans_every_commit() {
  local head
  add_file settings.cfg "MQTT_PASSWORD=$(fake_password)"
  git commit -q -m "Add settings"
  add_file settings.cfg "MQTT_PASSWORD=change-me"
  git commit -q -m "Remove the password"
  head=$(git rev-parse HEAD)
  run_ci_scan "$GONE_SHA" "$head"
  assert_blocked password-literal "settings.cfg:1: password-literal"
  assert_reported "every commit reachable from HEAD"
  set_origin_main HEAD
  run_ci_scan "$GONE_SHA" "$head"
  assert_blocked password-literal "settings.cfg:1: password-literal"
  assert_reported "every commit reachable from HEAD"
}

# Makes a folder with a git that fails only on merge-base and runs every other
# git command as usual, and prints the folder, to put first on PATH.
merge_base_broken_dir() {
  local dir="$TEST_ROOT/broken-merge-base"
  # The $1 is the fake git's own argument, written into it unexpanded.
  # shellcheck disable=SC2016
  mkdir -p "$dir" && printf '#!/bin/sh\nif [ "$1" = merge-base ]; then exit 128; fi\nexec "%s" "$@"\n' \
    "$(command -v git)" > "$dir/git" && chmod +x "$dir/git"
  printf '%s' "$dir"
}

# A git error while checking whether HEAD is on origin/main exits 2, so a
# force-pushed branch is never scanned less than it should be.
test_force_push_git_error_exits_2() {
  local head
  add_file main.py "print(\"hello\")"
  git commit -q -m "Add main"
  set_origin_main HEAD
  git switch -q -c feature
  add_file other.py "print(\"other\")"
  git commit -q -m "Add other"
  head=$(git rev-parse HEAD)
  PATH="$(merge_base_broken_dir):$PATH" run_ci_scan "$GONE_SHA" "$head"
  assert_status 2
  assert_reported "error: cannot tell whether HEAD"
  refute_base_ref
}

# A BASE that is neither a commit here nor a full sha, a HEAD git cannot
# find, the wrong number of arguments, or a broken git exits 2, never 0, and
# leaves no temporary ref behind.
test_bad_sha_exits_2() {
  local head
  add_file main.py "print(\"hello\")"
  git commit -q -m "Add main"
  head=$(git rev-parse HEAD)
  run_ci_scan no-such-branch "$head"
  assert_status 2
  assert_reported "error: BASE"
  run_ci_scan 1111111 "$head"
  assert_status 2
  assert_reported "error: BASE"
  run_ci_scan "$head" 2222222222222222222222222222222222222222
  assert_status 2
  assert_reported "error: HEAD"
  refute_base_ref
  run_ci_scan "$head"
  assert_status 2
  PATH="$(broken_tool_dir git):$PATH" run_ci_scan "$head" "$head"
  assert_status 2
}

# A stale ref under refs/remotes/ci-base/ (left by a run that was killed) is cleared
# before the scan, so it cannot hide commits on an all-zero BASE or any other BASE.
test_stale_base_ref_is_cleared() {
  local head
  add_file settings.cfg "MQTT_PASSWORD=$(fake_password)"
  git commit -q -m "Add settings"
  add_file settings.cfg "MQTT_PASSWORD=change-me"
  git commit -q -m "Remove the password"
  head=$(git rev-parse HEAD)
  git update-ref refs/remotes/ci-base/main "$head"
  git update-ref refs/remotes/ci-base/other "$head"
  run_ci_scan "$ZERO_SHA" "$head"
  assert_blocked password-literal "settings.cfg:1: password-literal"
  refute_base_ref
  git update-ref refs/remotes/ci-base/main "$head"
  run_ci_scan "" "$head"
  assert_blocked password-literal "settings.cfg:1: password-literal"
  if git show-ref --verify --quiet refs/remotes/ci-base/other; then
    echo "  $ran: left refs/remotes/ci-base/other behind"
    exit 1
  fi
}

# Keep this call last: test_* functions defined below it would never run.
run_all_tests
