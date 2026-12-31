#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
. tests/lifecycle.sh
project="tillweave-app-test-$(openssl rand -hex 6)"
TW_DB_ADMIN=$(openssl rand -hex 32)
TW_DB_MIGRATE=$(openssl rand -hex 32)
TW_DB_API=$(openssl rand -hex 32)
TW_DB_WORKER=$(openssl rand -hex 32)
TW_AGENT_TOKEN=$(openssl rand -hex 32)
# An inert fixture exercises file mounting without calling the provider.
TW_MODEL_KEY_FILE=./LICENSE
export TW_DB_ADMIN TW_DB_MIGRATE TW_DB_API TW_DB_WORKER TW_AGENT_TOKEN TW_MODEL_KEY_FILE TW_WEB_PORT=0
if [ -z "${TW_CANDIDATE_MANIFEST:-}" ]; then
    TW_DB_VERIFIED_REF=$(python -m deploy.prepare_db ref)
    export TW_DB_VERIFIED_REF
    TW_AGENT_NATIVE_CONTEXT=$(python -m agent.materials path native)
    TW_AGENT_WHEEL_CONTEXT=$(python -m agent.materials path pure)
    export TW_AGENT_NATIVE_CONTEXT TW_AGENT_WHEEL_CONTEXT
fi
compose() {
    if [ -n "${TW_CANDIDATE_MANIFEST:-}" ]; then
        set -- -f "${TW_IMAGE_FILE:?Set the candidate image overlay}" \
            -f "${TW_AGENT_IMAGE_FILE:?Set the candidate Agent image overlay}" "$@"
    fi
    docker compose -p "$project" -f compose.yaml -f deploy/compose/agent.yaml -f tests/compose/app.yml "$@"
}
verify_candidate_containers() {
    set --
    for service in db migrate api worker web agent; do
        id=$(compose ps -aq "$service")
        test -n "$id"
        set -- "$@" "$service=$id"
    done
    python tests/check_candidate.py "$TW_CANDIDATE_MANIFEST" containers "$@"
}
# Never install a cleanup trap until every project/overlay preflight succeeds.
compose config -q
if [ -n "${TW_CANDIDATE_MANIFEST:-}" ]; then
    python tests/check_candidate.py "$TW_CANDIDATE_MANIFEST" config "$project" \
        "$TW_IMAGE_FILE" "$TW_AGENT_IMAGE_FILE"
fi
guard_projects "$project"
if [ -n "${TW_CANDIDATE_MANIFEST:-}" ]; then
    compose up --no-build --pull never -d --wait --wait-timeout 180
    verify_candidate_containers
else
    built_services="api worker web agent"
    compose build $built_services
    test "$(python -m deploy.prepare_db ref)" = "$TW_DB_VERIFIED_REF"
    compose up --no-build --pull never -d --wait --wait-timeout 180
    python -m deploy.prepare_db containers "$(compose ps -aq db)" "$(compose ps -aq migrate)"
fi
url=http://$(compose port web 8080)
curl -fsS "$url/" | grep -q TillWeave
curl -fsS "$url/licenses.txt" | grep -q '@vue/runtime-dom'
curl -fsS "$url/api/health" >/dev/null
curl -fsS "$url/api/csrf" >/dev/null
test "$(curl -s -o /dev/null -w '%{http_code}' "$url/api/session")" = 401
compose exec -T worker python -c '
import pathlib, psycopg
with psycopg.connect(password=pathlib.Path("/run/secrets/db_worker").read_text().strip()) as conn:
    assert conn.execute("select current_user").fetchone()[0] == "tw_worker"
'
python - "$url" <<'PY'
import json, sys, urllib.request
from http.cookiejar import CookieJar
cookies = CookieJar()
client = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cookies))
base = sys.argv[1]+"/api/"
for _ in range(3):
    with client.open(base+"health") as response:
        assert response.status == 204 and response.read() == b""
        assert not response.headers.get_all("Set-Cookie")
    assert not list(cookies)
csrf = json.load(client.open(base+"csrf"))["token"]
try:
    client.open(urllib.request.Request(base+"login", b"username=nobody&password=invalid",
                                       {"X-CSRF-TOKEN": csrf}))
except urllib.error.HTTPError as response:
    assert response.code == 401
else:
    raise AssertionError("Unexpected login")
PY
test "$(compose exec -T db psql -XAt -U postgres -d tillweave -c "select count(*) from pg_stat_activity where usename='tw_api'")" -gt 0
compose stop agent
curl -fsS "$url/api/health" >/dev/null
curl -fsS "$url/api/csrf" >/dev/null
TW_DEMO_PASSWORD=$(openssl rand -hex 24)
export TW_DEMO_PASSWORD COMPOSE_PROJECT_NAME=$project
sh demo/install.sh
original=$(compose exec -T db psql -XAt -U postgres -d tillweave -c "select count(*) from tw.metric_version")
test "$original" -gt 0
TW_DEMO_PASSWORD=$(openssl rand -hex 24) sh demo/install.sh | grep -q 'already installed'
test "$original" = "$(compose exec -T db psql -XAt -U postgres -d tillweave -c 'select count(*) from tw.metric_version')"
python - "$url" <<'PY'
import json, os, sys, urllib.request
from http.cookiejar import CookieJar
base = sys.argv[1]+"/api/"
client = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))
def post(path, body):
    csrf = json.load(client.open(base+"csrf"))["token"]
    return client.open(urllib.request.Request(base+path, body, {"X-CSRF-TOKEN": csrf}))
assert post("login", ("username=viewer&password="+os.environ["TW_DEMO_PASSWORD"]).encode()).status == 204
tenant = "companies/a0000000-0000-0000-0000-000000000001"
assert len(json.load(post("session/"+tenant,b""))["stores"]) == 2
report = json.load(client.open(base+tenant+"/overview"))
assert report["difference"] == "-700.00" and report["comparable"] == 1
assert report["rows"][1]["current"]["received"] == 1
print("Verified idempotent demo login, scoped amounts and incomplete batch")
PY
if [ -n "${TW_CANDIDATE_MANIFEST:-}" ]; then
    verify_candidate_containers
fi
echo 'Verified isolated full stack and independent model service'
