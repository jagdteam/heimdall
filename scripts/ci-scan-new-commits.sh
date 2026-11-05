#!/usr/bin/env bash
# ci-scan-new-commits.sh: CI's scan of every commit a push or pull request
# adds, one commit at a time, so a secret added in one commit and removed in a
# later one is still caught, even when it was pushed from a clone without hooks.
# Usage: scripts/ci-scan-new-commits.sh BASE HEAD
#   BASE: the branch's commit before the push, or a pull request's base commit.
#         Empty or all zeros (GitHub's value for a new branch) scans every
#         commit reachable from HEAD.
#   HEAD: the newest commit to scan.
# It reuses the checker's --push mode instead of a second scanner: a temporary
# ref at BASE stands in for what the remote already has, so the checker scans
# exactly the commits in BASE..HEAD. The ref is removed however the scan ends.
# Exits with the checker's code: 0 clean, 1 on any hit, 2 on bad usage or any
# git error (a sha this clone lacks, as after a force push), so a scan that
# could not run is never called clean. Portable to macOS bash 3.2 and Git for Windows bash.

# The checker sits in the same folder as this file.
CHECKER="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/check-no-secrets.sh"
# The temporary ref. The checker's --push ci-base skips every commit reachable
# from a ref under refs/remotes/ci-base/, so a ref there at BASE skips BASE's history.
BASE_REF=refs/remotes/ci-base/main
# The remote sha pre-push sends for a branch the remote does not have yet.
ZERO_SHA=0000000000000000000000000000000000000000

# Prints how to call this script and exits 2 (bad usage).
usage() {
  echo "usage: ci-scan-new-commits.sh BASE HEAD" >&2
  exit 2
}

# Prints an error with context and exits 2: an unfinished scan is never called clean.
fail() {
  echo "ci-scan-new-commits: error: $1" >&2
  exit 2
}

# Removes the temporary ref, and says so if git cannot, since a ref left
# behind would hide its commits from a later scan in the same clone.
remove_base_ref() {
  git update-ref -d "$BASE_REF" || echo "ci-scan-new-commits: error: cannot remove $BASE_REF" >&2
}

# Checks the arguments, points the temporary ref at BASE unless BASE is empty
# or all zeros, and runs the checker over BASE..HEAD, whose code becomes ours.
main() {
  local base="" head
  if [ $# -ne 2 ] || [ -z "$2" ]; then usage; fi
  # Each sha must name a commit in this clone: ^{commit} insists on a commit,
  # and --verify --quiet prints its full sha or nothing.
  head=$(git rev-parse --verify --quiet "$2^{commit}") || fail "HEAD $2 is not a commit git can find here"
  if [[ ! $1 =~ ^0*$ ]]; then   # anything but empty or all zeros is a real BASE
    base=$(git rev-parse --verify --quiet "$1^{commit}") || fail "BASE $1 is not a commit git can find here"
  fi
  if [ -n "$base" ]; then
    git update-ref "$BASE_REF" "$base" || fail "cannot point $BASE_REF at $base"
    trap remove_base_ref EXIT   # runs when the script ends, after the checker
  fi
  # The stdin line pre-push sends for pushing HEAD to a new branch; the ref
  # names are only labels. The checker's exit code is the script's last, so it is ours.
  bash "$CHECKER" --push ci-base <<< "refs/heads/ci $head refs/heads/ci $ZERO_SHA"
}

main "$@"
