# Shared by the POSIX Compose suites. Never inherit the checkout's daily .env.
export COMPOSE_DISABLE_ENV_FILE=1 MSYS_NO_PATHCONV=1
export TW_TEST_FIXTURE=1
if [ -z "${TW_CANDIDATE_MANIFEST:-}" ]; then
    unset TW_IMAGE_FILE TW_AGENT_IMAGE_FILE
fi
owned_projects=
backup_root=
volume=
built_services=

verify_volume() {
    test "$(docker volume inspect --format '{{index .Labels "io.tillweave.test"}}' "$volume")" = "$owner"
}

create_test_volume() {
    owner=$(openssl rand -hex 16)
    volume=$1_pgdata
    docker volume create --label "io.tillweave.test=$owner" "$volume"
    # Docker also returns success if a volume of that name already exists.
    verify_volume
}

retire_backup() {
    case "$backup_root" in
        .local/"$source_project".????????)
            if [ -L .local ] || [ -L "$backup_root" ]; then
                return 1
            elif [ "${OS:-}" = Windows_NT ] || uname -s | grep -Eq "^(MINGW|MSYS|CYGWIN)"; then
                TW_TEST_BACKUP="$backup_root" powershell.exe -NoProfile -NonInteractive -Command '
                    $ErrorActionPreference="Stop"
                    Add-Type -AssemblyName Microsoft.VisualBasic
                    foreach ($item in ".local",$env:TW_TEST_BACKUP) {
                        if ((Get-Item -LiteralPath $item).Attributes -band [IO.FileAttributes]::ReparsePoint) { exit 1 }
                    }
                    $path=(Resolve-Path -LiteralPath $env:TW_TEST_BACKUP).Path
                    [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteDirectory($path,"OnlyErrorDialogs","SendToRecycleBin","ThrowException")
                    if (Test-Path -LiteralPath $path) { exit 1 }
                ' || return 1
            else
                rm -r -- "$backup_root" || return 1
            fi ;;
        *) return 1 ;;
    esac
}

cleanup() {
    status=$?
    trap - EXIT
    trap '' HUP INT TERM
    for suite in $owned_projects; do
        COMPOSE_PROJECT_NAME=$suite compose down || status=1
        if [ -n "${built_services:-}" ]; then
            images=$(docker image ls --filter "label=com.docker.compose.project=$suite" --format '{{.Repository}}:{{.Tag}}') || status=1
            for service in $built_services; do
                tag="$suite-$service:latest"
                if printf '%s\n' "$images" | grep -Fxq "$tag"; then
                    docker image rm "$tag" || status=1
                fi
            done
        fi
    done
    if [ -n "$volume" ]; then
        if verify_volume; then
            docker volume rm "$volume" || status=1
        else
            echo "Cannot verify ownership of $volume. Leaving it untouched." >&2
            status=1
        fi
    fi
    if [ -n "$backup_root" ]; then
        retire_backup || status=1
    fi
    exit "$status"
}

guard_projects() {
    for suite do
        python tests/check_candidate.py preflight "$suite"
    done
    owned_projects="$*"
    trap cleanup EXIT
    trap 'exit 129' HUP
    trap 'exit 130' INT
    trap 'exit 143' TERM
}
