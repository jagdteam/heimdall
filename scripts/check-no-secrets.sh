#!/usr/bin/env bash
# check-no-secrets.sh: the repo's only local secret scanner. The pre-commit and
# pre-push hooks and CI run it to refuse any change that looks like a key,
# password, or token before it can reach GitHub.
#
# Usage: scripts/check-no-secrets.sh --staged | --push <remote> | --tree
#   --staged         added lines and new paths in the staged changes (pre-commit)
#   --push <remote>  every commit not yet on <remote>, read from pre-push stdin
#   --tree           every line of every tracked file (CI)
# Exits 0 when clean, 1 when anything looks secret, and 2 on bad usage or when
# git fails (then nothing can be called clean). Each hit is one stderr line,
# with the value masked as ****.
#
# Runs on macOS bash 3.2 and Git for Windows bash: no mapfile, associative
# arrays, ${x,,}, grep -P, or GNU-only flags. Paths are read NUL-separated, so
# names with spaces work and are never word-split.

# Compare plain bytes, so [A-Z] means only A to Z whatever the user's locale.
export LC_ALL=C

# ---- Rule patterns: POSIX extended regexes, matched with bash [[ =~ ]] ----

# private-key: the first line of a PEM private key block, with an optional word
# such as RSA, EC, or OPENSSH before PRIVATE.
PEM_PATTERN='-----BEGIN ([A-Z]+ )?PRIVATE KEY-----'

# token-prefix: credentials that start with a fixed prefix. In order: AWS key
# ids, classic GitHub tokens, fine-grained GitHub tokens, Slack tokens, Google API keys.
PREFIX_PATTERN='AKIA[0-9A-Z]{16}|gh[pousr]_[0-9A-Za-z]{36}|github_pat_[0-9A-Za-z_]+|xox[baprs]-[0-9A-Za-z-]+|AIza[0-9A-Za-z_-]{35}'

# long-key: a whole value of 32 or more base64 or hex characters.
LONG_VALUE_PATTERN='^[A-Za-z0-9+/=_-]{32,}$'

# ---- Literal forms: the places a name is given a value. Each pattern captures
# the name and the value, for the password-literal and long-key rules. ----

NAME_PATTERN='[A-Za-z_][A-Za-z0-9_]*'   # a variable name
QUOTE_PATTERN="[\"']"                   # a single or double quote
# env: NAME=value at the very start of a line, optionally after export.
ENV_FORM="^(export[[:space:]]+)?($NAME_PATTERN)=(.*)$"
# env as a YAML list item: - NAME=value, maybe quoted, as in a compose
# environment: list. Used only in .yml and .yaml files.
LIST_ENV_FORM="^[[:space:]]*-[[:space:]]+$QUOTE_PATTERN?($NAME_PATTERN)=(.*)$"
# YAML: name: value, also as a list item (- name: value) or with the name
# quoted. Used only in .yml and .yaml files: in code the same shape is a type
# annotation or an expression.
YAML_FORM="^[[:space:]]*(-[[:space:]]+)?$QUOTE_PATTERN?([A-Za-z_][A-Za-z0-9_.-]*)$QUOTE_PATTERN?[[:space:]]*:[[:space:]]*(.*)$"
# code: name = "value" or name: 'value' anywhere on a line, also with the name
# quoted (JSON, Python dicts). This covers C's const char* NAME = "value"; too.
# An unquoted value is a code expression such as cfg.password, not a literal.
CODE_FORM="($NAME_PATTERN)$QUOTE_PATTERN?[[:space:]]*[:=][[:space:]]*$QUOTE_PATTERN([^\"']*)$QUOTE_PATTERN"
# C: #define NAME "value". A define with no value, like an include guard, is not a literal.
DEFINE_FORM="^[[:space:]]*#[[:space:]]*define[[:space:]]+($NAME_PATTERN)[[:space:]]+$QUOTE_PATTERN([^\"']*)$QUOTE_PATTERN"
# C array: char NAME[] = "value"; const or static before it and a size inside
# the brackets are fine. [^]]* means anything up to the closing bracket.
ARRAY_FORM="char[[:space:]]+($NAME_PATTERN)[[:space:]]*\[[^]]*\][[:space:]]*=[[:space:]]*$QUOTE_PATTERN([^\"']*)$QUOTE_PATTERN"
# A value without the spaces and quotes around it, as group 1.
TRIM_PATTERN="^[[:space:]\"']*(.*[^[:space:]\"'])[[:space:]\"']*$"

# ---- State shared by the functions below ----

hit_count=0      # hits reported so far
commit_note=""   # " (commit <short sha>)" while push mode scans a commit

# Prints how to call this script and exits 2 (bad usage).
usage() {
  echo "usage: check-no-secrets.sh --staged | --push <remote> | --tree" >&2
  exit 2
}

# Prints an error with context and exits 2: the scan could not finish, so
# nothing may be called clean.
fail() {
  echo "check-no-secrets: error: $1" >&2
  exit 2
}

# Prints one hit to stderr and counts it.
# Arguments: where (path, or path:line), rule name, text with values masked.
report_hit() {
  hit_count=$((hit_count + 1))
  printf 'check-no-secrets: %s: %s: %s%s\n' "$1" "$2" "$3" "$commit_note" >&2
}

# Succeeds when a value is an allowed placeholder: empty, anything in <angle
# brackets>, change-me, or REPLACE_ME. Values arrive with the spaces, quotes,
# and Windows \r around them already stripped (see add_literal).
is_placeholder() {
  case $1 in
    "" | "<"*">" | change-me | REPLACE_ME) return 0 ;;
    *) return 1 ;;
  esac
}

# Adds one name and value pair to the lists literal_names and literal_values,
# with the spaces and quotes around the value stripped ([[:space:]] covers \r),
# so "change-me", 'change-me', and change-me all compare the same.
add_literal() {
  local value=""   # stays empty when the value is only spaces or quotes
  if [[ $2 =~ $TRIM_PATTERN ]]; then value=${BASH_REMATCH[1]}; fi
  literal_names+=("$1")
  literal_values+=("$value")
}

# Finds every place a line gives a name a literal value, in the forms above,
# and collects each with add_literal. The path decides whether the two YAML-only forms apply.
find_literals() {
  local path=$1 text=$2 rest match name value
  literal_names=()
  literal_values=()
  if [[ $text =~ $ENV_FORM ]]; then
    add_literal "${BASH_REMATCH[2]}" "${BASH_REMATCH[3]}"
  fi
  if [[ $path == *.yml || $path == *.yaml ]]; then
    if [[ $text =~ $YAML_FORM ]]; then add_literal "${BASH_REMATCH[2]}" "${BASH_REMATCH[3]}"; fi
    if [[ $text =~ $LIST_ENV_FORM ]]; then add_literal "${BASH_REMATCH[1]}" "${BASH_REMATCH[2]}"; fi
  fi
  if [[ $text =~ $DEFINE_FORM ]]; then
    add_literal "${BASH_REMATCH[1]}" "${BASH_REMATCH[2]}"
  fi
  if [[ $text =~ $ARRAY_FORM ]]; then
    add_literal "${BASH_REMATCH[1]}" "${BASH_REMATCH[2]}"
  fi
  # One line of code can give several names a literal, so after each match
  # keep looking in the rest of the line.
  rest=$text
  while [[ $rest =~ $CODE_FORM ]]; do
    match=${BASH_REMATCH[0]} name=${BASH_REMATCH[1]} value=${BASH_REMATCH[2]}
    rest=${rest#*"$match"}   # drop everything up to the end of this match
    add_literal "$name" "$value"
  done
}

# Prints the rule a name and literal value break, or nothing when they are fine.
# The name is upper-cased first, so password, Password, and PASSWORD all match.
# A name with both, like TOKEN_KEY, gets the stricter password-literal rule.
literal_rule() {
  local upper_name value=$2
  if [[ $value == \$* ]]; then return 0; fi   # $X or ${X}: a reference to a value kept elsewhere
  upper_name=$(printf '%s' "$1" | tr '[:lower:]' '[:upper:]')
  case $upper_name in
    *PASSWORD* | *PASSWD* | *SECRET* | *TOKEN*)
      if ! is_placeholder "$value"; then echo password-literal; fi ;;
    *KEY*)
      if [[ $value =~ $LONG_VALUE_PATTERN ]]; then echo long-key; fi ;;
  esac
}

# Checks one added line against the content rules and reports it once if any
# fires: the first rule that fires names the hit, and every flagged value on
# the line is masked as ****. Arguments: path, line number, line text.
scan_line() {
  local path=$1 line_number=$2
  local text=${3%$'\r'}   # drop the \r a Windows (CRLF) line ends with
  local rule="" masked=$text i pair_rule
  if [[ $text =~ $PEM_PATTERN ]]; then
    rule=private-key
    masked=${masked//"${BASH_REMATCH[0]}"/****}
  fi
  while [[ $masked =~ $PREFIX_PATTERN ]]; do      # repeat: a line can hold several tokens
    rule=${rule:-token-prefix}                     # keep the rule that fired first
    masked=${masked//"${BASH_REMATCH[0]}"/****}    # mask every copy of this token
  done
  find_literals "$path" "$text"
  for ((i = 0; i < ${#literal_names[@]}; i++)); do
    pair_rule=$(literal_rule "${literal_names[i]}" "${literal_values[i]}")
    if [ -n "$pair_rule" ]; then
      rule=${rule:-$pair_rule}
      masked=${masked//"${literal_values[i]}"/****}
    fi
  done
  if [ -n "$rule" ]; then
    report_hit "$path:$line_number" "$rule" "$masked"
  fi
}

# Checks a path's file name: real env files, the node's real secrets.h, and key
# or certificate files must never be committed. .env.example is the committed
# placeholder template, so it is allowed.
check_path() {
  local file_name=${1##*/}   # the name without its folders
  case $file_name in
    .env.example) ;;
    .env | .env.* | secrets.h | *.pem | *.key | *.p12)
      report_hit "$1" forbidden-file "this file must never be committed" ;;
  esac
}

# Reads a unified diff on stdin and prints "<line number><TAB><text>" for each
# added line. A hunk header "@@ -old +start,count @@" gives the new-file line
# number of the hunk's first line. Added and context lines count up from it;
# removed lines are not in the new file, so they do not count.
added_lines() {
  awk '
    /^diff --git / { in_hunk = 0; next }    # a new file header starts
    /^@@ / { split($3, start, ","); line = substr(start[1], 2) + 0; in_hunk = 1; next }
    !in_hunk { next }                       # header lines before the first hunk
    /^\+/ { print line "\t" substr($0, 2); line++; next }   # added: print without the +
    /^ / { line++ }                         # context: also in the new file
  '
}

# Scans one diff: forbidden file names among the paths it adds, copies, or
# renames, then every added line. The arguments say what to compare, the way
# git diff takes them: --cached for staged changes, or two commits or trees.
scan_diff() {
  local path patch record
  # Each path list goes to a file first, so a git failure stops the scan
  # instead of passing as an empty, clean diff.
  git diff --name-only -z --diff-filter=ACR "$@" > "$PATH_LIST" || fail "git diff $* failed"
  while IFS= read -r -d '' path; do
    check_path "$path"
  done < "$PATH_LIST"
  # d (lower case): every changed path except deletions, so removing a secret never trips the check.
  git diff --name-only -z --diff-filter=d "$@" > "$PATH_LIST" || fail "git diff $* failed"
  while IFS= read -r -d '' path; do
    # --literal-pathspecs: the path is a plain name, not a glob pattern. -U0: only
    # the changed lines. The --no-* flags keep the output plain whatever the user's
    # git config says (colors, external diff tools, text conversion filters).
    patch=$(git --literal-pathspecs diff --no-color --no-ext-diff --no-textconv -U0 "$@" -- "$path") ||
      fail "git diff $* -- $path failed"
    while IFS= read -r record; do
      scan_line "$path" "${record%%$'\t'*}" "${record#*$'\t'}"   # split "<line><TAB><text>"
    done < <(printf '%s\n' "$patch" | added_lines)
  done < "$PATH_LIST"
}

# --staged: scans the changes staged for the next commit (the pre-commit hook).
staged_lines() {
  scan_diff --cached
}

# Scans the changes one commit made, against its first parent (or against the
# empty tree for a first commit), and tags each hit with the commit's short sha.
commit_lines() {
  local parent
  parent=$(git rev-parse --verify --quiet "$1^") || parent=$EMPTY_TREE
  commit_note=" (commit $(git rev-parse --short "$1"))"
  scan_diff "$parent" "$1"
}

# --push: reads pre-push stdin, one "<local ref> <local sha> <remote ref>
# <remote sha>" line per ref being pushed, and scans every commit the push
# would add, one commit at a time, so a secret added and then removed in a
# later commit is still caught.
push_lines() {
  local remote=$1 local_ref local_sha commits commit
  while read -r local_ref local_sha _; do   # _ takes the remote ref and sha, not needed here
    if [[ $local_sha =~ ^0+$ ]]; then continue; fi   # all zeros: a branch delete adds nothing
    # Commits reachable from what is pushed, minus every commit already on the remote.
    commits=$(git rev-list "$local_sha" --not --remotes="$remote") ||
      fail "git rev-list $local_sha failed for $local_ref"
    for commit in $commits; do   # shas never hold spaces, so splitting on them is safe
      commit_lines "$commit"
    done
  done
}

# --tree: scans every line of every tracked file (CI), by diffing the index
# against the empty tree, so git shows each tracked file as wholly added.
tree_lines() {
  scan_diff --cached "$EMPTY_TREE"
}

# Checks the arguments, moves to the top of the repo so paths read the same from
# any folder, runs the chosen scan, and exits 1 with a summary on any hit.
main() {
  local top
  case $1 in
    --staged | --tree) if [ $# -ne 1 ]; then usage; fi ;;
    --push) if [ $# -ne 2 ] || [ -z "$2" ]; then usage; fi ;;
    *) usage ;;
  esac
  top=$(git rev-parse --show-toplevel) || fail "not inside a git repository"
  cd "$top" || fail "cannot enter $top"
  # The empty tree's id; the redirect (not a /dev/null argument) also works on Git for Windows.
  EMPTY_TREE=$(git hash-object -t tree --stdin < /dev/null) || fail "cannot hash the empty tree"
  PATH_LIST=$(mktemp) || fail "cannot make a temporary file"
  trap 'rm -f "$PATH_LIST"' EXIT
  case $1 in
    --staged) staged_lines ;;
    --push) push_lines "$2" ;;
    --tree) tree_lines ;;
  esac
  if [ "$hit_count" -gt 0 ]; then
    printf 'check-no-secrets: %s possible secret(s). Take each value (or file) out of the change; real values belong in .env or node/include/secrets.h, which git ignores.\n' "$hit_count" >&2
    exit 1
  fi
}

main "$@"
