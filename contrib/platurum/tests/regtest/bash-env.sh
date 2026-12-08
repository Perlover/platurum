# Platurum (BR-509): sourced by every non-interactive bash of a scenario run through BASH_ENV (driver.py sets it) — it
# names the step of tests/regtest/regtest.sh that failed, without a line of that script changed. Other bash scripts
# (the screen stand-in, the stand's scripts) are left alone.
#   REGTEST-STEP rc=<n> line <l>: <command>      a command that failed (also one the script tolerates: `set +e`, `|| true`
#                                                is not traced; the step is the one the EXIT line names)
#   REGTEST-EXIT rc=<n>: <command> | lines <caller lines> | functions <names>   the script ended with <n> != 0
# Both go to stderr, so a command substitution never captures them.
case "$0" in
  */tests/regtest/regtest.sh | tests/regtest/regtest.sh)
    set -E
    trap 'rc_=$?; printf "REGTEST-STEP rc=%s line %s: %s\n" "$rc_" "$LINENO" "$BASH_COMMAND" >&2' ERR
    trap 'rc_=$?; if [ "$rc_" -ne 0 ]; then printf "REGTEST-EXIT rc=%s: %s | lines %s | functions %s\n" "$rc_" "$BASH_COMMAND" "${BASH_LINENO[*]}" "${FUNCNAME[*]}" >&2; fi' EXIT
    ;;
esac
