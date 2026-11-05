#!/usr/bin/env bash
# Tests for the git hooks in .githooks/: pre-commit must refuse a commit that
# stages a secret, pre-push must refuse a push that carries a committed one,
# and neither may block clean work. Each test_* runs in its own throwaway git
# repo holding copies of this repo's hooks and checker at the same paths, with
# hooks turned on the way a clone turns them on, then runs git as a person
# would. Fake secrets are glued from pieces at runtime, so no line here looks
# like one. The harness is in helpers.sh next to this file.
# Run from the repo root: bash scripts/tests/test-hooks.sh

# Tests are found by name at runtime, which shellcheck cannot see (SC2329: "never invoked").
# shellcheck disable=SC2329

# shellcheck source-path=SCRIPTDIR source=helpers.sh
source "$(dirname "$0")/helpers.sh" || exit 1

# The repo whose hooks are under test: two folders up from this file. Made
# absolute now, because each test runs from inside its own temporary repo.
REPO_ROOT=$(cd "$(dirname "$0")/../.." && pwd) || exit 1

# ---- Setup and assertions for hook tests ----

# Copies the hooks and the checker from the repo under test into the current
# test repo at the same paths, commits them as a clone would have them, then
# turns hooks on as each clone does (git config core.hooksPath .githooks). A
# missing file fails the test, since a hook that is not there cannot be shown to work.
use_repo_hooks() {
  local path
  for path in .githooks/pre-commit .githooks/pre-push scripts/check-no-secrets.sh; do
    mkdir -p "$(dirname "$path")"
    if ! cp "$REPO_ROOT/$path" "$path" || ! git add -- "$path"; then
      echo "  use_repo_hooks: cannot copy and stage $path from $REPO_ROOT"
      exit 1
    fi
  done
  if ! git commit -q -m "Add hooks and secret check"; then
    echo "  use_repo_hooks: the setup commit failed"
    exit 1
  fi
  git config core.hooksPath .githooks
}

# Makes an empty bare repo beside the test repo and adds it as origin, standing
# in for GitHub. Its path goes in $ORIGIN for assert_origin_main.
add_origin() {
  ORIGIN="$PWD-origin.git"
  git init -q --bare "$ORIGIN"
  git remote add origin "$ORIGIN"
}

# Runs git with the given arguments, so the hooks fire as they would for a
# person. Its exit code goes in $status and its stderr, where git puts hook
# output, in the file $ERR; stdout is dropped. Nothing captured is printed.
run_git() {
  ran="git $*"
  git "$@" > /dev/null 2> "$ERR"
  status=$?
}

# Fails the test unless HEAD is still the given commit: a refused commit adds nothing.
assert_head() {
  if [ "$(git rev-parse HEAD)" != "$1" ]; then
    echo "  $ran: HEAD moved, expected it to stay at $1"
    exit 1
  fi
}

# Fails the test unless origin's main branch is the given commit, or is
# missing when the argument is empty: a refused push leaves origin as it was.
assert_origin_main() {
  local actual
  actual=$(git --git-dir="$ORIGIN" rev-parse -q --verify refs/heads/main)
  if [ "$actual" != "$1" ]; then
    echo "  $ran: origin main is \"$actual\", expected \"$1\""
    exit 1
  fi
}

# ---- Tests: pre-commit ----
# A fake GitHub token, staged and committed, is refused by the pre-commit hook:
# the checker names the rule, the token is never printed, and no commit is made.
test_pre_commit_hook_blocks_staged_secret() {
  local before
  use_repo_hooks
  before=$(git rev-parse HEAD)
  add_file deploy.cfg "auth $(fake_github_token p)"
  run_git commit -q -m "Add deploy config"
  assert_blocked token-prefix "deploy.cfg:1: token-prefix"
  refute_reported "$(fake_github_token p)" "the fake token"
  assert_head "$before"
}

# A clean commit goes through the pre-commit hook silently: the hook must not block ordinary work.
test_pre_commit_hook_allows_clean_commit() {
  local before
  use_repo_hooks
  before=$(git rev-parse HEAD)
  add_file main.py "PORT = 8883" "print(\"hello\")"
  run_git commit -q -m "Add main"
  assert_allowed
  if [ "$(git rev-parse HEAD^)" != "$before" ]; then
    echo "  $ran: made no new commit on top of $before"
    exit 1
  fi
}

# ---- Tests: pre-push ----
# A fake GitHub token committed with --no-verify (which skips pre-commit) is
# refused by the pre-push hook: the checker names the rule and the commit, the
# token is never printed, and origin gets nothing.
test_pre_push_hook_blocks_committed_secret() {
  local added
  use_repo_hooks
  add_origin
  add_file deploy.cfg "auth $(fake_github_token p)"
  git commit -q --no-verify -m "Add deploy config"
  added=$(git rev-parse --short HEAD)
  run_git push -q origin main
  assert_blocked token-prefix "deploy.cfg:1: token-prefix" "(commit $added)"
  refute_reported "$(fake_github_token p)" "the fake token"
  assert_origin_main ""
}

# A clean push goes through the pre-push hook silently, including the commit
# that holds the hooks and checker themselves, and origin's main moves to it.
test_pre_push_hook_allows_clean_push() {
  use_repo_hooks
  add_origin
  add_file main.py "PORT = 8883" "print(\"hello\")"
  git commit -q -m "Add main"
  run_git push -q origin main
  assert_allowed
  assert_origin_main "$(git rev-parse HEAD)"
}

# ---- Tests: failing closed ----
# With the checker gone from the clone, both hooks refuse and say why, so a
# missing or moved checker never lets a commit or a push through unchecked.
test_hooks_refuse_without_checker() {
  use_repo_hooks
  add_origin
  rm scripts/check-no-secrets.sh
  add_file main.py "print(\"hello\")"
  run_git commit -q -m "Add main"
  assert_status 1
  assert_reported "pre-commit: secret check not found"
  git commit -q --no-verify -m "Add main"
  run_git push -q origin main
  assert_status 1
  assert_reported "pre-push: secret check not found"
  assert_origin_main ""
}

# Keep this call last: test_* functions defined below it would never run.
run_all_tests
