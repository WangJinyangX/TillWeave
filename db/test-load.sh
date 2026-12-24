#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
export MSYS_NO_PATHCONV=1
project="tillweave-load-$(openssl rand -hex 6)"
TW_DB_ADMIN=$(openssl rand -hex 32)
TW_DB_MIGRATE=$(openssl rand -hex 32)
TW_DB_API=$(openssl rand -hex 32)
TW_DB_WORKER=$(openssl rand -hex 32)
TW_DEMO_PASSWORD=$(openssl rand -hex 24)
export TW_DB_ADMIN TW_DB_MIGRATE TW_DB_API TW_DB_WORKER TW_DEMO_PASSWORD TW_WEB_PORT=0 COMPOSE_PROJECT_NAME=$project
if [ -z "${TW_CANDIDATE_MANIFEST:-}" ]; then
    TW_DB_VERIFIED_REF=$(python -m deploy.prepare_db ref)
    export TW_DB_VERIFIED_REF
fi
compose() {
    if [ -n "${TW_CANDIDATE_MANIFEST:-}" ]; then
        if [ "${1:-}" = run ]; then
            shift
            set -- run --pull never "$@"
        fi
        set -- -f "${TW_IMAGE_FILE:?Set the candidate image overlay}" "$@"
    fi
    docker compose -f compose.yaml -f db/test/app.yml "$@"
}
verify_candidate_load() {
    set --
    for service in db migrate api worker web; do
        ids=$(compose ps -aq "$service")
        for id in $ids; do
            set -- "$@" "$service=$id"
        done
    done
    python db/test/check_candidate.py "$TW_CANDIDATE_MANIFEST" load-containers "$@"
}
if [ -n "${TW_CANDIDATE_MANIFEST:-}" ]; then
    python db/test/check_candidate.py "$TW_CANDIDATE_MANIFEST" config-fixture "$project" "${TW_IMAGE_FILE:?Set the candidate image overlay}"
fi
python db/test/check_candidate.py preflight "$project"
trap 'compose down' EXIT
docker info --format 'Docker {{.ServerVersion}} CPU {{.NCPU}} RAM {{.MemTotal}}'
if [ -n "${TW_CANDIDATE_MANIFEST:-}" ]; then
    compose up -d --no-build --pull never --wait --scale worker=2
    verify_candidate_load
else
    compose build api worker web
    test "$(python -m deploy.prepare_db ref)" = "$TW_DB_VERIFIED_REF"
    compose up -d --no-build --pull never --wait --scale worker=2
    python -m deploy.prepare_db containers "$(compose ps -aq db)" "$(compose ps -aq migrate)"
fi
sh demo/install.sh
compose exec -T db psql -Xq -v ON_ERROR_STOP=1 -U postgres -d tillweave <<'SQL'
BEGIN;
INSERT INTO tw.store(tenant_id,region_id,code,name)
SELECT tenant_id,region_id,'S'||n,'S'||n FROM tw.region CROSS JOIN generate_series(3,10) n
WHERE tenant_id='a0000000-0000-0000-0000-000000000001' AND code='E';
-- Use the 90 days immediately before the demo calendar, with the same product catalog.
INSERT INTO tw.sku_version(tenant_id,sku_id,effective_at,name,category,on_sale)
SELECT tenant_id,sku_id,'2026-09-02 00:00+08',name,category,on_sale
FROM tw.sku_version
WHERE tenant_id='a0000000-0000-0000-0000-000000000001' AND effective_at='2026-12-01 00:00+08';
INSERT INTO tw.store_calendar
SELECT s.tenant_id,store_id,date '2026-12-08'+n,1,s.region_id,
       ARRAY[tstzrange('2026-12-08 10:00+08'::timestamptz+n*interval '1 day',
                       '2026-12-08 22:00+08'::timestamptz+n*interval '1 day')]
FROM tw.store s JOIN tw.region r USING(tenant_id,region_id) CROSS JOIN generate_series(-97,-8) n
WHERE tenant_id='a0000000-0000-0000-0000-000000000001' AND r.code='E';
INSERT INTO tw.member(tenant_id,account_id,role,can_recompute)
SELECT 'b0000000-0000-0000-0000-000000000002',account_id,'DATA',true FROM tw.account WHERE login='operator';
INSERT INTO tw.region_grant
SELECT tenant_id,account_id,region_id FROM tw.region CROSS JOIN tw.account WHERE code='E' AND login='operator';
COMMIT;
SQL
compose run --rm -T --no-deps --entrypoint sh \
    -v ./demo/generate.py:/app/demo/generate.py:ro \
    -v ./demo/prepare.py:/app/demo/prepare.py:ro \
    -v ./db/test/load_seed.py:/app/load_seed.py:ro worker \
    -ec 'PGPASSWORD=$(cat /run/secrets/db_worker); export PGPASSWORD; exec python load_seed.py'
compose exec -T db psql -Xq -v ON_ERROR_STOP=1 -U postgres -d tillweave <<'SQL'
ANALYZE;
DO $$ BEGIN
    ASSERT (SELECT sum((result->>'orders')::integer)=90000 AND count(*)=900
            FROM tw.metric_version WHERE source='load');
END $$;
SQL
echo "Verified 90000 orders"
TW_API_ORIGIN="http://$(compose port web 8080)"
TW_TEST_DB=$(compose ps -q db)
export TW_API_ORIGIN TW_TEST_DB
python -u db/test/load_client.py
if [ -n "${TW_CANDIDATE_MANIFEST:-}" ]; then
    verify_candidate_load
fi
