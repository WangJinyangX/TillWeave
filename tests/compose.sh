#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
. tests/lifecycle.sh
project="tillweave-test-$(openssl rand -hex 6)"
TW_DB_ADMIN=$(openssl rand -hex 32)
TW_DB_MIGRATE=$(openssl rand -hex 32)
export TW_DB_ADMIN TW_DB_MIGRATE
compose() {
    docker compose -p "$project" --project-directory deploy/compose -f deploy/compose/database.yaml -f tests/compose/compose.yml "$@"
}
sql() {
    compose exec -T db psql -X -v ON_ERROR_STOP=1 -U postgres -d tillweave -Atc "$1"
}
TW_DB_VERIFIED_REF=$(python -m deploy.prepare_db ref)
export TW_DB_VERIFIED_REF
verify_db() {
    test "$(python -m deploy.prepare_db ref)" = "$TW_DB_VERIFIED_REF"
    python -m deploy.prepare_db containers "$(compose ps -aq db)" "$(compose ps -aq migrate)" "$(compose ps -aq probe)"
}
compose config -q
guard_projects "$project"
create_test_volume "$project"
compose up -d --no-build --pull never
verify_db
test "$(docker wait "$(compose ps -aq probe)")" = 0
test "$(compose logs --no-log-prefix probe)" = ready
# The cancellation test must observe a commit from another connection.
db_id=$(compose ps -aq db)
python - "$db_id" <<'PY'
import subprocess
import sys
from agent.evaluation.candidate_guard import transition_observer

db = sys.argv[1]
with transition_observer(db) as observe:
    marker = "select exists(select 1 from tw.tenant where name='restart marker')"
    if observe(marker) != "f":
        raise AssertionError("Unexpected existing restart marker")
    subprocess.run(["docker", "exec", db, "psql", "-Xq", "-v", "ON_ERROR_STOP=1",
                    "-U", "postgres", "-d", "tillweave", "-c",
                    "INSERT INTO tw.tenant(name) VALUES ('restart marker')"], check=True)
    if observe(marker) != "t":
        raise AssertionError("Observer missed a committed restart marker")
PY
compose down
verify_volume
test "$(python -m deploy.prepare_db ref)" = "$TW_DB_VERIFIED_REF"
compose up -d --no-build --pull never
verify_db
test "$(sql "SELECT name FROM tw.tenant")" = 'restart marker'
test "$(sql "SELECT count(*) FROM tw.migration")" = "$(ls db/migrations/*.sql | wc -l | tr -d ' ')"
compose down
verify_volume
test "$(python -m deploy.prepare_db ref)" = "$TW_DB_VERIFIED_REF"
if compose -f tests/compose/drift.yml up -d --no-build --pull never; then
    echo 'Drift did not block startup' >&2
    exit 1
fi
verify_db
compose logs migrate | grep 'Changed migration: migrations/001_organization.sql'
test "$(docker inspect -f '{{.State.Status}}' "$(compose ps -aq probe)")" = created
test "$(sql "SELECT name FROM tw.tenant")" = 'restart marker'
echo "Verified restart and migration failure. Retiring test volume: ${project}_pgdata"
