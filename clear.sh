#!/bin/bash

script_dir="$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")"
. "${script_dir}/archive.sh"

if [ -f "${script_dir}/summarize_latest_test.py" ]; then
	python3 "${script_dir}/summarize_latest_test.py" \
		--run-dir "${result_date_dir}" \
		--output "${result_date_dir%/}/episode_summary.csv" || true
	cp -f "${result_date_dir%/}/episode_summary.csv" "${script_dir}/result/latest_episode_summary.csv" 2>/dev/null || true
fi

pythonPid=$(ps aux | grep 'python3 ./main.py' | grep -v grep | awk '{print $2}')
gradleJava8Pid=$(ps aux | grep /usr/lib/jvm/java-8-openjdk-amd64/bin/java.*gradle | grep -v grep | awk '{print $2}')
gradleJava17Pid=$(ps aux | grep /usr/lib/jvm/java-17-openjdk-amd64/bin/java.*gradle | grep -v grep | awk '{print $2}')
[ -n "${pythonPid}" ] && kill ${pythonPid} 2>/dev/null || true
[ -n "${gradleJava8Pid}" ] && kill ${gradleJava8Pid} 2>/dev/null || true
[ -n "${gradleJava17Pid}" ] && kill ${gradleJava17Pid} 2>/dev/null || true

killall chrome 2>/dev/null || true
killall chromedriver 2>/dev/null || true
container_ids=$(docker ps -aq)
[ -n "${container_ids}" ] && docker rm -f ${container_ids} >/dev/null 2>&1 || true
docker volume prune -f >/dev/null 2>&1 || true
docker network prune -f >/dev/null 2>&1 || true

rm -rf "${script_dir}/rlenvforapp/output/create"
rm -rf "${script_dir}/rlenvforapp/output/task_first_time_dom"
rm -rf "${script_dir}/rlenvforapp/output/task_last_dom"
rm -rf "${script_dir}/rlenvforapp/htmlSet"/*
rm -f "${script_dir}/rlenvforapp/exhausted_pages.json"
rm -f "${script_dir}/rlenvforapp/page_states.json"
rm -f "${script_dir}/rlenvforapp/submission_tracker.json"
rm -f "${script_dir}/rlenvforapp/alt_path_scheduler.json"
rm -rf "${script_dir}/aiguide_crawler/log"/*
rm -rf "${script_dir}/aiguide_crawler/directiveTreeGraphic"
rm -rf "${script_dir}/aiguide_crawler/crawler-record"
rm -rf "${script_dir}/aiguide_crawler/src/main/java/server_instance/dockerFile"/*.yml
rm -f "${script_dir}"/*.log
rm -f "${script_dir}/aiguide_python/output/site_map.json"
rm -f "${script_dir}/aiguide_python/output/credential_store.json"
# Also clean standalone output (ISP state is persisted in site_map.json)
rm -f "${script_dir}/output/site_map.json"
rm -f "${script_dir}/output/credential_store.json"
rm -f "${script_dir}/output/coverage.json"
rm -rf "${script_dir}/output/screenshots"

LANG=en.US date;
