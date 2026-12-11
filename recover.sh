#!/usr/bin/env bash
# 云主机重启后一键恢复甲骨文抢机
# 背景：这台云主机是"待机回收型"容器，空闲约半小时被回收重建，
#       cron 服务、crontab、抢机进程全丢（只有 /home/user 数据保留）。
# 用法：bash /home/user/oracle-a1/recover.sh
set -u
echo "[recover $(date +'%F %T')] 开始"

# 1. cron 服务
if ! service cron status >/dev/null 2>&1; then
  sudo service cron start >/dev/null 2>&1 && echo "  cron 已启动" || echo "  ⚠ cron 启动失败"
else
  echo "  cron 已在运行"
fi

# 2. crontab（每分钟 guard）
if crontab -l 2>/dev/null | grep -q 'oracle-a1/guard.sh'; then
  echo "  crontab 已存在"
else
  { crontab -l 2>/dev/null; echo '* * * * * /home/user/oracle-a1/guard.sh >/dev/null 2>&1'; } | crontab -
  echo "  crontab 已重建"
fi

# 3. 抢机进程
/home/user/oracle-a1/start.sh
sleep 4
if ss -ltn 2>/dev/null | grep -q 47123; then
  echo "  ✓ 抢机进程已运行（端口 47123）"
else
  echo "  ⚠ 未监听 47123，见 tail -5 wrapper.log"
  tail -5 /home/user/oracle-a1/wrapper.log
fi
