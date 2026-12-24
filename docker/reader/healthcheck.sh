#!/bin/bash
# firecrawl-local 0.1.0 starts Chrome once and never again. After a crash, pages that need
# JavaScript would quietly come back without their text. So stop it, and Docker starts it afresh.
# With CHECK_ONLY it only says so: cloud/ does the restarting there.
exec 3<> /dev/tcp/127.0.0.1/3002 || exit 1
printf 'GET /health HTTP/1.1\r\nHost: localhost\r\nAuthorization: Bearer %s\r\nConnection: close\r\n\r\n' \
    "$FIRECRAWL_LOCAL_TOKEN" >&3
read -rt 5 _ status _ <&3
[[ $status == 200 ]] || exit 1

shopt -s nullglob
profiles=(/tmp/firecrawl-local-chrome-*) # made just before Chrome starts, and kept when it crashes
chrome_runs() {
    local lock command
    for lock in "${profiles[@]/%//SingletonLock}"; do
        command=
        lock=$(readlink "$lock") && read -rd '' command < "/proc/${lock##*-}/cmdline"
        [[ $command ]] && return
    done
    return 1
} 2> /dev/null
[[ ${#profiles[@]} == 0 ]] || chrome_runs || { sleep 5 && chrome_runs; } ||
    { [[ $CHECK_ONLY ]] && exit 1; kill -9 $(< /proc/1/task/1/children); }
