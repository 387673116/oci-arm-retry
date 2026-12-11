#!/usr/bin/env bash
cd /home/user/oracle-a1
if ss -ltn 2>/dev/null | grep -q '127.0.0.1:47123'; then echo "已在运行(端口47123占用)"; exit 0; fi
setsid nohup bash -c 'while true; do /opt/python3.12/bin/python3 /home/user/oracle-a1/oci_retry_local.py; rc=$?; if [ $rc -eq 0 ]; then echo "[wrap $(date +"%F %T")] 正常退出(已抢到/已有实例)，包装停止"; break; fi; echo "[wrap $(date +"%F %T")] 异常退出 rc=$rc，60s后重启"; sleep 60; done' >> /home/user/oracle-a1/wrapper.log 2>&1 &
sleep 3
if ss -ltn 2>/dev/null | grep -q '127.0.0.1:47123'; then echo "已启动，端口47123监听中"; else echo "启动失败，见 wrapper.log"; tail -3 wrapper.log; fi
