#!/bin/sh
set -eu
cd "$(dirname "$0")/../db"
export MSYS_NO_PATHCONV=1
case "${1:-}" in
    ""|api|web|web-store-coverage|web-store-negative|worker|agent|agent-scenarios) ;;
    *) echo "Unknown integration suite" >&2; exit 2 ;;
esac
source_dir=$(pwd -W 2>/dev/null || pwd)
db_image=$(cd .. && python -m deploy.prepare_db id)
if [ "${1:-}" = worker ]; then
    image=$(docker build -q -f ../worker/Dockerfile.test ../worker)
elif [ "${1:-}" = api ] || [ "${1:-}" = web-store-coverage ] || [ "${1:-}" = web-store-negative ] || [ "${1:-}" = web ] || [ "${1:-}" = agent ] || [ "${1:-}" = agent-scenarios ]; then
    version=$(cat ../VERSION)
    case "$version" in *[!0-9.]*) echo 'Invalid application VERSION' >&2; exit 1 ;; esac
    printf '%s\n' "$version" | grep -Eq '^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$'
    api_jar="target/api-$version.jar"
    # Keep Maven diagnostics visible when BuildKit fails before test startup.
    mkdir -p ../api/target/maven-dependencies
    iidfile=../api/target/test-image-id-$1
    docker build --progress=plain --iidfile "$iidfile" \
        --build-context mavenrepo=../api/target/maven-dependencies -f ../api/Dockerfile.test ../api
    image=$(cat "$iidfile")
fi
mode=${1:-}
requested=$mode
if [ "$mode" = agent-scenarios ]; then mode=agent; fi
if [ "$mode" = web-store-coverage ] || [ "$mode" = web-store-negative ]; then mode=web; fi
if [ "$mode" = agent ]; then
    test "${TW_AGENT_ACCEPTANCE:-}" = synthetic
    test -n "${TW_AGENT_URL:-}"
    test -n "${TW_AGENT_TOKEN:-}"
    mode=web
fi
if [ "$mode" = web ] || [ "$mode" = api ]; then
    worker=$(docker build -q -f ../worker/Dockerfile.test ../worker)
fi
if [ "$mode" = web ]; then
    set -- -p 127.0.0.1::8080
else
    set -- --network none
fi
test "$(cd .. && python -m deploy.prepare_db id)" = "$db_image"
run_label="io.tillweave.integration=$(openssl rand -hex 16)"
existing=$(docker ps -aq --filter "label=$run_label")
test -z "$existing"
cleanup() {
    status=$?
    trap - EXIT
    trap '' HUP INT TERM
    ids=$(docker ps -aq --filter "label=$run_label") || status=1
    if [ -n "$ids" ]; then
        docker stop -t 5 $ids >/dev/null || status=1
    fi
    exit "$status"
}
trap cleanup EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
db=$(docker run --rm --label "$run_label" --pull never -d "$@" --tmpfs /var/lib/postgresql:uid=70,gid=70,mode=0700 \
    -e POSTGRES_HOST_AUTH_METHOD=trust -e POSTGRES_DB=tillweave \
    -e PGDATABASE=tillweave -v "$source_dir:/db:ro" \
    "$db_image" \
    -c listen_addresses=127.0.0.1)
(cd .. && python -m deploy.prepare_db containers "$db")
docker exec "$db" sh -ec '
    for i in $(seq 1 60); do
        if pg_isready -h 127.0.0.1 -U postgres -q; then break; fi
        sleep 1
    done
    psql -X -U postgres -f /db/bootstrap.sql
    sh /db/migrate.sh
    sh /db/migrate.sh
    for role in tw_api tw_worker; do
        psql -X -U "$role" -f /db/test/isolation.sql
    done
    psql -X -U tw_api -f /db/test/catalog.sql
    psql -X -U postgres -f /db/test/day_conflicts.sql
    psql -X -U tw_api -f /db/test/demo.sql
'
publish_demo() {
    docker run --rm --label "$run_label" --network "container:$db" \
        -v "$source_dir/../worker:/app/worker:ro" -v "$source_dir/../demo:/app/demo:ro" \
        -e PGHOST=127.0.0.1 -e PGDATABASE=tillweave -e PGUSER=tw_worker \
        --entrypoint python "$worker" -m demo.prepare "$@"
}
if [ "$mode" = web ] || [ "$mode" = api ]; then
    publish_demo partial
    if [ "$requested" = api ] || [ "$requested" = web ]; then
        docker run --rm --label "$run_label" --network "container:$db" \
            -v "$source_dir/../worker:/app/worker:ro" -v "$source_dir/../tests/fixtures/daily.py:/app/daily.py:ro" \
            -e PGHOST=127.0.0.1 -e PGDATABASE=tillweave -e PGUSER=tw_worker \
            --entrypoint python "$worker" -m daily
    fi
fi
store_coverage() {
    # This function runs at the end of each relevant isolated suite; its temporary grants
    # and publications must never change the inputs for pre-existing acceptance cases.
    docker exec "$db" psql -Xq -U postgres -d tillweave -f /db/test/store_contributions.sql
    docker run --rm --label "$run_label" --network "container:$db" \
        -v "$source_dir/../worker:/app/worker:ro" -v "$source_dir/../demo:/app/demo:ro" \
        -v "$source_dir/../tests/fixtures/store_coverage_seed.py:/app/store_coverage_seed.py:ro" \
        -e TW_COVERAGE_FIXTURE=synthetic -e PGHOST=127.0.0.1 -e PGDATABASE=tillweave -e PGUSER=tw_worker \
        --entrypoint python "$worker" -m store_coverage_seed
    coverage_scope=all
    if [ "$requested" = web-store-negative ]; then coverage_scope=negative; fi
    if [ "$1" = isolated-fixture ] && [ "$coverage_scope" = all ]; then
        # This is deliberately before the independent API assertions revoke/stale the synthetic inputs.
        (cd "$source_dir/../web" && node locked-tool/run.mjs test --grep '@store-batch' --output=test-results/store-batch)
    fi
    if [ "$requested" = web ] && [ "$1" = isolated-fixture ]; then
        # All browser cases have finished; start the independent authenticated API fixture
        # with fresh process state, on the same isolated data and synthetic Agent.
        docker stop -t 5 "$api" >/dev/null
        api=$(TW_AGENT_TOKEN="$browser_agent_token" docker run --rm --label "$run_label" -d --network "container:$db" \
            -e TW_AGENT_TOKEN -e TW_AGENT_URL=http://127.0.0.1:8000 \
            -e TW_JDBC_URL=jdbc:postgresql://127.0.0.1/tillweave -e TW_API_PASSWORD= \
            --entrypoint java "$image" -jar "$api_jar")
        unset browser_agent_token
    fi
    TW_COVERAGE_DB="$db" TW_COVERAGE_LABEL="${run_label#*=}" TW_COVERAGE_PROVIDER_MODE="$1" TW_COVERAGE_TEST_SCOPE="$coverage_scope" \
        python -u ../agent/evaluation/store_coverage.py
}
if [ "$mode" = worker ]; then
    docker run --rm --label "$run_label" --network "container:$db" \
        -v "$source_dir/../worker:/app/worker:ro" -v "$source_dir/../demo:/app/demo:ro" \
        -e PGHOST=127.0.0.1 -e PGDATABASE=tillweave -e PGUSER=tw_worker \
        "$image" worker.test_delivery worker.test_accounting worker.test_metrics \
        worker.test_publication worker.test_jobs worker.test_uploads worker.test_run
elif [ "$mode" = api ]; then
    docker run --rm --label "$run_label" --network "container:$db" \
        -e TW_TEST_CLUSTER=isolated -e TW_JDBC_URL=jdbc:postgresql://127.0.0.1/tillweave -e TW_API_PASSWORD= \
        "$image"
fi
if [ "$mode" = web ]; then
    TW_BROWSER_PASS=$(openssl rand -hex 24)
    export TW_BROWSER_PASS
    docker exec -e TW_BROWSER_PASS "$db" psql -X -U postgres -f /db/test/browser.sql
    if [ "$requested" = agent ] || [ "$requested" = agent-scenarios ]; then
        set -- -e TW_AGENT_TOKEN -e TW_AGENT_URL
        mode=agent
    else
        set --
    fi
    api=$(docker run --rm --label "$run_label" -d --network "container:$db" "$@" \
        -e TW_JDBC_URL=jdbc:postgresql://127.0.0.1/tillweave -e TW_API_PASSWORD= \
        --entrypoint java "$image" -jar "$api_jar")
    if [ "$mode" = agent ]; then
        TW_API_ORIGIN="http://$(docker port "$db" 8080/tcp)"
        export TW_API_ORIGIN
        unset TW_AGENT_TOKEN TW_AGENT_URL
        if [ "$requested" = agent-scenarios ]; then
            publish_demo review --inquiry
            python -u ../agent/evaluation/scenarios.py
            store_coverage existing-live-service
            exit 0
        fi
        python -u ../agent/evaluation/acceptance.py partial
        publish_demo complete --inquiry
        python -u ../agent/evaluation/acceptance.py complete
        TW_TEST_DB=$db python -u ../agent/evaluation/transitions.py
        exit 0
    fi
    consumer=$(docker run --rm --label "$run_label" -d --network "container:$db" \
        -v "$source_dir/../worker:/app/worker:ro" \
        -e PGHOST=127.0.0.1 -e PGDATABASE=tillweave -e PGUSER=tw_worker \
        --entrypoint python "$worker" -m worker.run)
    TW_API_ORIGIN="http://$(docker port "$db" 8080/tcp)"
    export TW_API_ORIGIN
    TW_TEST_WEB_PORT=$(python -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')
    export TW_TEST_WEB_PORT
    cd ../web
    if [ "$requested" != web-store-coverage ] && [ "$requested" != web-store-negative ]; then
        node locked-tool/run.mjs test --grep-invert '补齐后|推进复盘|通知接手|@period|@store-batch'
    else
        # The initial browser group normally completes the partial B demo delivery.
        # Keep the focused path independent while exercising the same real worker.
        docker run --rm --label "$run_label" --network "container:$db" \
            -v "$source_dir/../worker:/app/worker:ro" -v "$source_dir/../demo:/app/demo:ro" \
            -v "$source_dir/../tests/fixtures/complete_demo_supplement.py:/app/complete_demo_supplement.py:ro" \
            -e TW_COVERAGE_FIXTURE=synthetic -e PGHOST=127.0.0.1 -e PGDATABASE=tillweave -e PGUSER=tw_worker \
            --entrypoint python "$worker" -m complete_demo_supplement
    fi
    docker exec "$db" psql -X -U tw_api -f /db/test/assortment.sql
    publish_demo complete --inquiry
    # Actual API and Agent share only an ephemeral test token. Only the provider transport is replaced.
    agent_native=$(cd .. && python -m agent.materials path native)
    agent_wheels=$(cd .. && python -m agent.materials path pure)
    test_agent=$(docker build -q --build-context "tw_consumer=$agent_native" --build-context "tw_public_wheels=$agent_wheels" "$source_dir/../agent")
    TW_AGENT_TOKEN=$(openssl rand -hex 32)
    export TW_AGENT_TOKEN
    stub=$(docker run --rm --label "$run_label" -d --network "container:$db" -e TW_AGENT_TOKEN \
        -v "$source_dir/../tests/fixtures/browser_model.py:/app/agent/browser_model.py:ro" \
        --entrypoint python "$test_agent" -m agent.browser_model)
    docker stop -t 5 "$api" >/dev/null
    api=$(docker run --rm --label "$run_label" -d --network "container:$db" \
        -e TW_AGENT_TOKEN -e TW_AGENT_URL=http://127.0.0.1:8000 \
        -e TW_JDBC_URL=jdbc:postgresql://127.0.0.1/tillweave -e TW_API_PASSWORD= \
        --entrypoint java "$image" -jar "$api_jar")
    if [ "$requested" = web ]; then
        unset browser_agent_token
        browser_agent_token=$TW_AGENT_TOKEN
    fi
    unset TW_AGENT_TOKEN
    if [ "$requested" = web-store-coverage ] || [ "$requested" = web-store-negative ]; then
        store_coverage isolated-fixture
        exit 0
    fi
    TW_TEST_AGENT=$stub node locked-tool/run.mjs test --grep '补齐后|@period' --output=test-results/complete
    publish_demo complete --notices
    docker exec "$db" psql -X -U postgres -f /db/test/notices.sql
    node locked-tool/run.mjs test --grep 通知接手 --output=test-results/notices
    publish_demo next --notices
    node locked-tool/run.mjs test --grep '推进复盘次日' --output=test-results/next
    publish_demo review --notices
    node locked-tool/run.mjs test --grep '推进复盘下周' --output=test-results/review
    store_coverage isolated-fixture
fi
