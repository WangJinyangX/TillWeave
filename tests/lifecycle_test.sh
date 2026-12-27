#!/bin/sh
# Exercise real exit traps in a child shell, replacing only Docker and its preflight.
set -eu
cd "$(dirname "$0")/.."
if [ "$#" -gt 0 ]; then
    . tests/lifecycle.sh
    scenario=$1
    project=tillweave-test-0123456789ab
    python() { test "$3" != "$project-copy" || test "$scenario" != collision; }
    compose() {
        echo "$COMPOSE_PROJECT_NAME $*"
        test "$scenario:$COMPOSE_PROJECT_NAME" != "down-error:$project"
    }
    docker() {
        case "$2" in
            create) return 0 ;;
            inspect) test "$scenario" != inspect-error && echo "$observed" ;;
            rm) echo "retire $3" ;;
            *) exit 3 ;;
        esac
    }
    guard_projects "$project" "$project-copy"
    observed=mine
    if [ "$scenario" = foreign ]; then observed=foreign; fi
    openssl() { echo mine; }
    create_test_volume "$project"
    case "$scenario" in
        replaced) observed=other ;;
        fail) exit 7 ;;
        TERM|INT|HUP) kill -"$scenario" "$$" ;;
        backup)
            source_project=$project
            backup_root=".local/$project.01234567"
            OS=Windows_NT
            retire_backup() { echo "recycle $backup_root"; } ;;
    esac
    exit 0
fi
check() {
    status=0
    output=$(sh tests/lifecycle_test.sh "$1") || status=$?
    test "$status" = "$2"
    test "$output" = "$3"
}
down='tillweave-test-0123456789ab down
tillweave-test-0123456789ab-copy down'
all="$down
retire tillweave-test-0123456789ab_pgdata"
check collision 1 ""
check success 0 "$all"
check fail 7 "$all"
check TERM 143 "$all"
check HUP 129 "$all"
check INT 130 "$all"
check foreign 1 "$down"
check inspect-error 1 "$down"
check backup 0 "$all
recycle .local/tillweave-test-0123456789ab.01234567"
check replaced 1 "$down"
check down-error 1 "$all"
check success 0 "$all"
echo "Verified exit, interruption, preflight, ownership and repeated cleanup"
