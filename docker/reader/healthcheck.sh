#!/bin/bash
# firecrawl-local 0.1.0 starts Chrome once and never again. After a crash, pages that need
# JavaScript would quietly come back without their text. So stop it, and Docker starts it afresh.
exec 3<>/dev/tcp/127.0.0.1/3002 || exit 1
chrome=$(readlink /tmp/firecrawl-local-chrome-*/SingletonLock) || exit 0 # not started yet
read -rd '' running < "/proc/${chrome##*-}/cmdline"
[[ $running ]] || kill -9 $(< /proc/1/task/1/children)
