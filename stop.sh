#!/usr/bin/env bash
for p in $(ss -ltnp 2>/dev/null | grep ':47123' | grep -oP 'pid=\K[0-9]+'); do kill -9 $p 2>/dev/null; echo "killed python pid=$p"; done
for p in $(ps -eo pid,cmd | grep -F 'while true; do python3 /home/user/oracle-a1/oci_retry_local.py' | grep -v grep | awk '{print $1}'); do kill -9 $p 2>/dev/null; echo "killed wrapper pid=$p"; done
sleep 1
ss -ltn 2>/dev/null | grep -q '127.0.0.1:47123' && echo "仍在运行" || echo "已停止"
