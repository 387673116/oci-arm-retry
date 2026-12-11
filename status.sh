#!/usr/bin/env bash
cd /home/user/oracle-a1
echo "进程: $(pgrep -fc oci_retry_local.py || echo 0) 个"
echo "端口锁: $(ss -ltn | grep -c 47123)"
echo "最近日志:"; tail -8 retry.log
echo "成功记录:"; cat result_retry.json 2>/dev/null || echo "  (还没抢到)"
