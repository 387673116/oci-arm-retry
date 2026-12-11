#!/usr/bin/env bash
# 保活：端口 47123 未监听即拉起（脚本自身单实例锁）
if ss -ltn 2>/dev/null | grep -q '127.0.0.1:47123'; then exit 0; fi
/home/user/oracle-a1/start.sh >> /home/user/oracle-a1/guard.log 2>&1
