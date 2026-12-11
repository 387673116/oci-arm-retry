# oci-arm-retry

甲骨文云（Oracle Cloud Infrastructure）**免费 ARM 实例自动抢机脚本** —— Linux 版。

甲骨文免费套餐的 `VM.Standard.A1.Flex`（ARM，最多 4 OCPU / 24GB）长期处于 "Out of host capacity"，手动抢基本没戏。这个脚本按节奏反复发创建请求，抢到就停、并推送通知。

## 特性

- 目标机型：`VM.Standard.A1.Flex`，按 `2 OCPU / 12GB` → `4 OCPU / 14GB` 多档轮换
- 系统：Canonical Ubuntu 24.04 ARM，引导卷 100GB
- 轮询间隔 75~105 秒随机，降低被风控概率
- 单实例锁（本地端口 47123），重复启动自动退出
- 抢到 / 出错通过 **PushPlus** 推送到微信
- 内置日志裁剪（保留 24 小时）
- 带 `guard.sh` 每分钟自检 + `recover.sh` 机器重启后一键恢复

## 目录结构

```
oci_retry_local.py        抢机主脚本
start.sh / stop.sh        启动 / 停止
status.sh                 查看进程、端口、最近日志
guard.sh                  cron 每分钟调用，进程没了就拉起
recover.sh                机器重启后一键恢复（cron + crontab + 进程）
local_settings.example.json  私有配置模板（复制成 local_settings.json）
pushplus.txt.example         推送 token 模板（复制成 pushplus.txt）
```

## 依赖

```bash
# Python 3.8+ 与 OCI SDK
pip install oci
```

脚本里按 `/opt/python3.12/bin/python3` 调用，如路径不同请改 `start.sh` / `guard.sh` / `recover.sh` 里的解释器路径。

## 配置

### 1. OCI 凭据：`~/.oci/config`

```ini
[DEFAULT]
user=ocid1.user.oc1..xxxx
fingerprint=xx:xx:...
tenancy=ocid1.tenancy.oc1..xxxx
region=ap-osaka-1
key_file=/home/<user>/.oci/oci_api_key.pem
ssh_public_key_file=/home/<user>/.ssh/id_rsa.pub
```

`ssh_public_key_file` 是创建实例时注入的公钥，必须存在。

### 2. 私有参数：`local_settings.json`（不入库）

```bash
cp local_settings.example.json local_settings.json
```

```json
{
  "subnet_id": "ocid1.subnet.oc1.<region>.aaaaaaaa...",
  "ad_name": "XXXX:AP-OSAKA-1-AD-1"
}
```

也可以用环境变量 `OCI_SUBNET_ID` / `OCI_AD_NAME` 覆盖，优先级：环境变量 > local_settings.json > 默认值。

### 3. 推送：`pushplus.txt`（不入库）

```bash
echo '你的pushplus token' > pushplus.txt
```

或设环境变量 `PUSHPLUS_TOKEN`。不需要推送就别建这个文件，脚本会跳过。

## 用法

```bash
./start.sh     # 后台启动（setsid nohup，退出 SSH 不影响）
./status.sh    # 看状态
./stop.sh      # 停止
./recover.sh   # 机器重启 / 被回收重建后，一键恢复 cron + 抢机进程
```

日志：`retry.log`（主日志）、`wrapper.log`（外层守护循环）、`guard.log`（自检记录）。

## 保活

```bash
crontab -e
# 加一行：
* * * * * /path/to/oci-arm-retry/guard.sh >/dev/null 2>&1
```

`guard.sh` 检查端口 47123，没监听就调 `start.sh`。

## 注意

- 脚本抓不到机器也会一直跑，注意 API 调用频率与账号风控；间隔别调太小。
- `local_settings.json`、`pushplus.txt`、`*.log`、`result_retry.json` 已在 `.gitignore` 中，**不要提交**。
- 抢到实例后脚本正常退出，外层 wrapper 检测到 `rc=0` 也会停止循环。
- 本项目基于社区思路改写（WendyChen330/oci-arm-retry），仅供自用学习。
