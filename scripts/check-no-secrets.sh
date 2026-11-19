#!/usr/bin/env bash
# check-no-secrets.sh: the repo's only local secret scanner. The pre-commit and
# pre-push hooks and CI run it to refuse any change that looks like a key,
# password, or token before it can reach GitHub.
# Usage: scripts/check-no-secrets.sh --staged | --push <remote> | --tree
#   --staged (pre-commit): added lines and new paths in the staged changes
#   --push <remote> (pre-push): every commit not yet on <remote>, from stdin
#   --tree (CI): every line of every file in git (git ls-files)
# Push mode also scans each commit's message. A file with a NUL byte, or marked binary
# or -diff in .gitattributes, is scanned as text too.
# Exits 0 clean, 1 on any hit, 2 on bad usage or any tool failure (git, awk, tr), so a
# broken tool never passes as clean. Each hit is one stderr line, with values masked as ****.
# Portable to macOS bash 3.2 and Git for Windows bash: no mapfile, associative
# arrays, ${x,,}, grep -P, or GNU-only flags. Paths are read NUL-separated.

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
# long-key, short form: a whole value of 16 to 31 letters and digits that holds both a
# letter and a digit (checked apart, in literal_rule), so a word or a pin number is not one.
SHORT_VALUE_PATTERN='^[A-Za-z0-9]{16,31}$'

# ---- Literal forms: where a name is given a value, for password-literal and long-key ----

NAME_PATTERN='[A-Za-z_][A-Za-z0-9_]*'   # a variable name
QUOTE_PATTERN="[\"']"                   # a single or double quote
# A quoted value ends only at its matching closing quote, and a backslash-escaped
# quote does not end it, so "it's" and "a\"b" are each one value: [^"\\] is any
# character but a quote or backslash, and \\. is a backslash with the next character.
DOUBLE_QUOTED='"(([^"\\]|\\.)*)"'
SINGLE_QUOTED=${DOUBLE_QUOTED//'"'/"'"}   # the same pattern with ' in place of "
# Either kind. After a form's name group (1), group 3 holds a double-quoted
# value's text and group 5 a single-quoted one's; only one of the two is set.
QUOTED_VALUE="($DOUBLE_QUOTED|$SINGLE_QUOTED)"
# env: NAME=value at the very start of a line, optionally after export.
ENV_FORM="^(export[[:space:]]+)?($NAME_PATTERN)=(.*)$"
# env as a YAML list item: - NAME=value, maybe quoted, as in a compose
# environment: list. Used only in .yml and .yaml files.
LIST_ENV_FORM="^[[:space:]]*-[[:space:]]+$QUOTE_PATTERN?($NAME_PATTERN)=(.*)$"
# YAML: name: value, also as a list item or with the name quoted. Only in .yml
# and .yaml files: in code the same shape is a type annotation or an expression.
YAML_FORM="^[[:space:]]*(-[[:space:]]+)?$QUOTE_PATTERN?([A-Za-z_][A-Za-z0-9_.-]*)$QUOTE_PATTERN?[[:space:]]*:[[:space:]]*(.*)$"
# code: name = "value" or name: 'value' anywhere, the name maybe quoted (JSON), and C's
# const char* NAME = "value";. An unquoted value is code (cfg.password), not a literal.
CODE_FORM="($NAME_PATTERN)$QUOTE_PATTERN?[[:space:]]*[:=][[:space:]]*$QUOTED_VALUE"
# Python annotated default: name: type = "value", also as a def parameter; name: str
# with no = passes. Only in .py and .pyi files: in C or JavaScript the same shape is
# a switch case or an if (case TOKEN_A: name = "x";), not a literal. [][A-Za-z0-9_.,| ]* is the type's tail: brackets (a ] first in a
# bracket list is a plain ]), letters, digits, _ . , | and spaces, as in str | None.
ANNOTATED_FORM="($NAME_PATTERN)[[:space:]]*:[[:space:]]*[A-Za-z_][][A-Za-z0-9_.,| ]*=[[:space:]]*$QUOTED_VALUE"
# C: #define NAME "value". A define with no value, like an include guard, is not a literal.
DEFINE_FORM="^[[:space:]]*#[[:space:]]*define[[:space:]]+($NAME_PATTERN)[[:space:]]+$QUOTED_VALUE"
# C array: char NAME[] = "value"; const or static before it and a size inside
# the brackets are fine. [^]]* means anything up to the closing bracket.
ARRAY_FORM="char[[:space:]]+($NAME_PATTERN)[[:space:]]*\[[^]]*\][[:space:]]*=[[:space:]]*$QUOTED_VALUE"
# A value without the spaces and quotes around it, as group 1, for comparing.
TRIM_PATTERN="^[[:space:]\"']*(.*[^[:space:]\"'])[[:space:]\"']*$"
# A URL with a login in it (scheme, //, user, a colon, password, @, host), the password as
# group 1. The user and the password stop at a space, a quote, /, ?, #, or @, so a port
# (host:8080/path) or an @ later in the path is not a login.
URL_FORM="[A-Za-z][A-Za-z0-9+.-]*://[^[:space:]/?#@:\"'<>]+:([^[:space:]/?#@\"']+)@"

# Names that mean a secret without containing PASSWORD, PASSWD, PASSPHRASE, SECRET, TOKEN,
# or KEY: the words PSK, PWD, PW, and PASS, and SSID in C and C++ files (the node's
# #define WIFI_SSID; elsewhere an ssid is a network name in test data). A word is set off
# by a non-letter or a case change, so wifiPass, WIFI_PW, and psk count but passed,
# compass, and PASSENGER do not. Three spellings: lower case, upper case, and Capitalized
# after a lower-case letter. These are the word lists; has_word builds the patterns.
WORDS_LOWER='psk|pwd|pw|pass'
WORDS_UPPER='PSK|PWD|PW|PASS'
WORDS_CAMEL='Psk|Pwd|Pw|Pass'

# A whole value that refers to a value kept elsewhere: $NAME or ${NAME}, with an
# environment-style upper-case name, ${NAME:?message}, or ${NAME:-} (an empty default); or a
# command substitution.
# In a shell script (is_reference) any variable name counts, as locals there are lower case.
# $hunter22 in a config file is a password that starts with a $, not a reference.
# shellcheck disable=SC2016  # the $ is a regex character here, not an expansion
REFERENCE_PATTERN='^\$([A-Z_][A-Z0-9_]*|\{[A-Z_][A-Z0-9_]*(:?\?[^}]*|:?-)?\})$|^\$\(.*\)$'
# shellcheck disable=SC2016  # as above
SHELL_REFERENCE_PATTERN='^\$([A-Za-z_][A-Za-z0-9_]*|\{[A-Za-z_][A-Za-z0-9_]*(:?\?[^}]*|:?-)?\})$'

# A whole value that is an npm or semver version or range, such as ^4.0.0, ~1.2.3,
# >=2.0.0, v1.2, or 1.x: optional operators, optional v, a number, then one or two
# .number parts (x, X, or * allowed in any part), then an optional -prerelease and +build. Lockfiles hold
# these under package names like js-tokens, which would otherwise read as a TOKEN name.
# literal_rule skips them only in files named package.json or package-lock.json.
VERSION_PATTERN='^[~^<>=]*v?([0-9]+|[xX*])(\.([0-9]+|[xX*])){1,2}(-[0-9A-Za-z.-]+)?(\+[0-9A-Za-z.-]+)?$'

hit_count=0      # hits reported so far
commit_note=""   # " (commit <short sha>)" while push mode scans a commit

# Prints how to call this script and exits 2 (bad usage).
usage() {
  echo "usage: check-no-secrets.sh --staged | --push <remote> | --tree" >&2
  exit 2
}

# Prints an error with context and exits 2: an unfinished scan is never called clean.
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

# Succeeds when a value is an allowed placeholder: empty, <anything>, change-me,
# REPLACE_ME, or ****, which is how this script shows a masked value. literal_rule strips the spaces, quotes, and \r around values first.
is_placeholder() {
  case $1 in
    "" | "<"*">" | change-me | REPLACE_ME | "****") return 0 ;;
    *) return 1 ;;
  esac
}

# Succeeds when a value is a template field filled in later: {password}, %s, or %(password)s,
# as in an f-string or a format string that builds a URL.
is_template() {
  case $1 in
    "{"*"}" | "%s" | "%("*")s") return 0 ;;
    *) return 1 ;;
  esac
}

# Succeeds when a value is a reference to a value kept elsewhere, not a literal (see
# REFERENCE_PATTERN). The second argument is the file's path: in a shell script
# (.sh, .bash, or under .githooks) a lower-case variable name is a reference too.
is_reference() {
  if [[ $1 =~ $REFERENCE_PATTERN ]]; then return 0; fi
  case $2 in
    *.sh | *.bash | .githooks/*) [[ $1 =~ $SHELL_REFERENCE_PATTERN ]] ;;
    *) return 1 ;;
  esac
}

# Succeeds when a name holds one of the words, given as three lists: lower case,
# upper case, and Capitalized (WORDS_LOWER and the two after it).
has_word() {
  local lower="(^|[^A-Za-z])($2)([^a-z]|\$)" upper="(^|[^A-Za-z])($3)([^A-Za-z]|\$)"
  local camel="(^|[^A-Za-z]|[a-z])($4)([^a-z]|\$)"
  [[ $1 =~ $lower || $1 =~ $upper || $1 =~ $camel ]]
}

# Adds one name and its value, exactly as written, to the lists literal_names
# and literal_values. The raw value is what gets masked, so no part of it shows.
add_literal() {
  literal_names+=("$1")
  literal_values+=("$2")
}

# Finds every place a line gives a name a literal value, in the forms above,
# and collects each with add_literal. The path decides whether the two YAML-only forms apply.
find_literals() {
  local path=$1 text=$2 form forms rest match name value
  literal_names=()
  literal_values=()
  if [[ $text =~ $ENV_FORM ]]; then add_literal "${BASH_REMATCH[2]}" "${BASH_REMATCH[3]}"; fi
  if [[ $path == *.yml || $path == *.yaml ]]; then
    if [[ $text =~ $YAML_FORM ]]; then add_literal "${BASH_REMATCH[2]}" "${BASH_REMATCH[3]}"; fi
    if [[ $text =~ $LIST_ENV_FORM ]]; then add_literal "${BASH_REMATCH[1]}" "${BASH_REMATCH[2]}"; fi
  fi
  # Quoted forms: groups 3 and 5 are a double- or single-quoted value's text (see QUOTED_VALUE).
  if [[ $text =~ $DEFINE_FORM ]]; then add_literal "${BASH_REMATCH[1]}" "${BASH_REMATCH[3]}${BASH_REMATCH[5]}"; fi
  if [[ $text =~ $ARRAY_FORM ]]; then add_literal "${BASH_REMATCH[1]}" "${BASH_REMATCH[3]}${BASH_REMATCH[5]}"; fi
  # One line of code can hold several literals, so keep looking after each match.
  forms=("$CODE_FORM")
  if [[ $path == *.py || $path == *.pyi ]]; then forms+=("$ANNOTATED_FORM"); fi
  for form in "${forms[@]}"; do
    rest=$text
    while [[ $rest =~ $form ]]; do
      match=${BASH_REMATCH[0]} name=${BASH_REMATCH[1]} value=${BASH_REMATCH[3]}${BASH_REMATCH[5]}
      rest=${rest#*"$match"}   # drop everything up to the end of this match
      add_literal "$name" "$value"
    done
  done
}

# Prints the rule a name and literal value break, or nothing when they are fine.
# The value is compared without the spaces and quotes around it ([[:space:]]
# covers \r). The name matches in any case, and a name with both words, like
# TOKEN_KEY, gets the stricter password-literal rule. A version-looking value is
# skipped only when the file (third argument) is package.json or package-lock.json.
# A name with one of the words PSK, PWD, PW, or PASS (or SSID, in C and C++) gets the
# password-literal rule too.
literal_rule() {
  local kind="" value="" file_name=${3##*/}   # value stays empty when it is only spaces or quotes
  if [[ $2 =~ $TRIM_PATTERN ]]; then value=${BASH_REMATCH[1]}; fi
  if is_reference "$value" "$3"; then return 0; fi   # $X or ${X}: a reference to a value kept elsewhere
  shopt -s nocasematch   # only for this case: password, Password, and PASSWORD all match
  case $1 in
    *PASSWORD* | *PASSWD* | *PASSPHRASE* | *SECRET* | *TOKEN*) kind=password-literal ;;
    *KEY*) kind=long-key ;;
  esac
  shopt -u nocasematch   # back to exact matching: placeholders and patterns are case-sensitive
  if has_word "$1" "$WORDS_LOWER" "$WORDS_UPPER" "$WORDS_CAMEL"; then kind=password-literal; fi
  case $3 in
    *.h | *.hpp | *.c | *.cpp | *.cc | *.ino) if has_word "$1" ssid SSID Ssid; then kind=password-literal; fi ;;
  esac
  if [ "$kind" = password-literal ] && ! is_placeholder "$value" && ! { [[ $value =~ $VERSION_PATTERN ]] && [[ $file_name == package.json || $file_name == package-lock.json ]]; }; then
    echo password-literal
  fi
  if [ "$kind" = long-key ]; then
    if [[ $value =~ $LONG_VALUE_PATTERN ]]; then
      echo long-key
    elif [[ $value =~ $SHORT_VALUE_PATTERN && $value =~ [A-Za-z] && $value =~ [0-9] ]]; then
      echo long-key
    fi
  fi
}

# Prints the text with each value in the flagged list masked as ****, longest
# first, so a value that holds a shorter flagged one is still hidden whole.
mask_flagged() {
  local masked=$1 value length
  for ((length = ${#1}; length > 0; length--)); do   # no value is longer than the line
    for value in "${flagged[@]}"; do
      if ((${#value} == length)); then masked=${masked//"$value"/****}; fi
    done
  done
  printf '%s' "$masked"
}

# Adds every quoted value after the first occurrence of a name in the text to the
# flagged list, so a hit never shows a raw value, even one in a shape no form reads
# (a quoted type before the default, where the type is read as the value and the default is not).
flag_quoted_after() {
  local rest=${2#*"$1"} match value
  rest=${rest#*[:=]}   # past the name's closing quote and its : or =, so that quote starts no value
  while [[ $rest =~ $QUOTED_VALUE ]]; do
    match=${BASH_REMATCH[0]} value=${BASH_REMATCH[2]}${BASH_REMATCH[4]}
    rest=${rest#*"$match"}
    if [ -n "$value" ]; then flagged+=("$value"); fi
  done
}

# Checks one added line against the content rules and reports it once if any
# fires: the first rule that fires names the hit. Every flagged value is found
# in the original line, then all are masked. Arguments: path, line number, text.
scan_line() {
  local path=$1 line_number=$2
  local text=${3%$'\r'}   # drop the \r a Windows (CRLF) line ends with
  local rule="" rest i pair_rule first_name="" url_password
  flagged=()   # the values to mask, for mask_flagged
  if [[ $text =~ $PEM_PATTERN ]]; then
    rule=private-key
    flagged+=("${BASH_REMATCH[0]}")
  fi
  rest=$text
  while [[ $rest =~ $PREFIX_PATTERN ]]; do   # repeat: a line can hold several tokens
    rule=${rule:-token-prefix}                # keep the rule that fired first
    flagged+=("${BASH_REMATCH[0]}")
    rest=${rest#*"${BASH_REMATCH[0]}"}       # look again after this token
  done
  find_literals "$path" "$text"
  for ((i = 0; i < ${#literal_names[@]}; i++)); do
    pair_rule=$(literal_rule "${literal_names[i]}" "${literal_values[i]}" "$path")
    if [ -n "$pair_rule" ]; then
      rule=${rule:-$pair_rule}
      flagged+=("${literal_values[i]}")
      if [ -z "$first_name" ]; then first_name=${literal_names[i]}; fi
    fi
  done
  if [ -n "$first_name" ]; then flag_quoted_after "$first_name" "$text"; fi
  rest=$text
  while [[ $rest =~ $URL_FORM ]]; do   # repeat: a line can hold several URLs
    rest=${rest#*"${BASH_REMATCH[0]}"}
    url_password=${BASH_REMATCH[1]}
    if ! is_placeholder "$url_password" && ! is_reference "$url_password" "$path" && ! is_template "$url_password"; then
      rule=${rule:-url-credentials}
      flagged+=("$url_password")
    fi
  done
  if [ -n "$rule" ]; then
    report_hit "$path:$line_number" "$rule" "$(mask_flagged "$text")"
  fi
}

# Reports a file name that must never be committed, in any letter case: real env files
# (.env, .env.*, *.env, .envrc), the node's real secrets.h and its copies, private key
# and keystore files (*.pem, *.key, *.p12, *.pfx, *.p8, *.ppk, *.jks, *.keystore, id_rsa
# and the other SSH key names), certificates (*.crt; each machine makes its own, see
# infra/make-certs.sh), and credentials.json. .env.example, the template, and *.pub
# public keys are allowed.
check_path() {
  local file_name=${1##*/}   # the name without its folders
  shopt -s nocasematch   # only for this case: .env, .ENV, and .Env all match
  case $file_name in
    .env.example | *.pub) ;;
    .env | .env.* | *.env | .envrc | secrets.h | secrets.h.* | credentials.json | \
      *.pem | *.key | *.p12 | *.pfx | *.p8 | *.ppk | *.jks | *.keystore | *.crt | \
      id_rsa | id_rsa.* | id_dsa | id_dsa.* | id_ecdsa | id_ecdsa.* | id_ed25519 | id_ed25519.*)
      report_hit "$1" forbidden-file "this file must never be committed" ;;
  esac
  shopt -u nocasematch   # back to exact matching
}

# Reads a unified diff on stdin and prints "<line number><TAB><text>" for each added
# line. A hunk header "@@ -old +start,count @@" gives the hunk's first new-file line
# number; added and context lines count up from it, removed lines do not.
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
  local path record
  # Each path list (and later each file's added lines) goes to a file first, so
  # a git or awk failure stops the scan instead of passing as an empty, clean diff.
  git diff --name-only -z --diff-filter=ACR "$@" > "$PATH_LIST" || fail "git diff $* failed"
  while IFS= read -r -d '' path; do
    check_path "$path"
  done < "$PATH_LIST"
  # d (lower case): every changed path except deletions, so removing a secret never trips the check.
  git diff --name-only -z --diff-filter=d "$@" > "$PATH_LIST" || fail "git diff $* failed"
  while IFS= read -r -d '' path; do
    # --literal-pathspecs: the path is a plain name, not a glob. -U0: changed lines only.
    # The --no-* flags keep the output plain whatever the user's git config says.
    git --literal-pathspecs diff --no-color --no-ext-diff --no-textconv -U0 "$@" -- "$path" > "$PATCH_FILE" ||
      fail "git diff $* -- $path failed"
    # A file git treats as binary (a NUL byte, or binary or -diff in .gitattributes) shows
    # only "Binary files differ". Diff it again as text, with each NUL a space, so
    # nothing in it goes unread.
    grep -q '^Binary files ' "$PATCH_FILE"
    case $? in
      0)
        git --literal-pathspecs diff --no-color --no-ext-diff --no-textconv --text -U0 "$@" -- "$path" > "$RAW_FILE" ||
          fail "git diff --text $* -- $path failed"
        tr '\0' ' ' < "$RAW_FILE" > "$PATCH_FILE" || fail "tr could not read the diff of $path"
        ;;
      1) ;;
      *) fail "grep could not read the diff of $path" ;;
    esac
    added_lines < "$PATCH_FILE" > "$LINE_LIST" || fail "awk could not read the diff of $path"
    while IFS= read -r record; do
      scan_line "$path" "${record%%$'\t'*}" "${record#*$'\t'}"   # split "<line><TAB><text>"
    done < "$LINE_LIST"
  done < "$PATH_LIST"
}

# --staged: scans the changes staged for the next commit (the pre-commit hook).
staged_lines() {
  scan_diff --cached
}

# Scans a commit's message, line by line, with the same content rules as a file; a hit
# is reported as commit-message:<line>. The message follows the first empty line of the
# raw commit object, which starts with its tree, parent, author, and committer headers.
scan_message() {
  local line number=0 in_headers=1
  git cat-file commit "$1" > "$LINE_LIST" || fail "git cat-file commit $1 failed"
  while IFS= read -r line || [ -n "$line" ]; do
    if [ "$in_headers" -eq 1 ]; then
      if [ -z "$line" ]; then in_headers=0; fi
      continue
    fi
    number=$((number + 1))
    scan_line commit-message "$number" "$line"
  done < "$LINE_LIST"
}

# Scans the changes one commit made, against its first parent (or against the
# empty tree for a first commit), and tags each hit with the commit's short sha.
commit_lines() {
  local parent short
  parent=$(git rev-parse --verify --quiet "$1^") || parent=$EMPTY_TREE
  short=$(git rev-parse --short "$1") || fail "git rev-parse $1 failed"
  commit_note=" (commit $short)"
  scan_message "$1"
  scan_diff "$parent" "$1"
}

# --push: reads pre-push stdin ("<local ref> <local sha> <remote ref> <remote sha>"
# per ref) and scans every commit the push would add, one at a time, so a secret
# added and then removed in a later commit is still caught.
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

# --tree: scans every line of every file in git (CI), by diffing the index
# against the empty tree, so git shows each of those files as wholly added.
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
  WORK_DIR=$(mktemp -d) || fail "cannot make a temporary folder"
  trap 'rm -rf "$WORK_DIR"' EXIT
  PATH_LIST=$WORK_DIR/paths LINE_LIST=$WORK_DIR/lines   # scan_diff's work files
  PATCH_FILE=$WORK_DIR/patch RAW_FILE=$WORK_DIR/raw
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
