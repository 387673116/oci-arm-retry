"""
oci-arm-retry  云主机(Linux)版
基线: WendyChen330/oci-arm-retry 的 oci_retry.py / 原 Windows 本地适配版
改动: Linux 路径 / 缩短超时 / 加快轮询(75-105s) / PushPlus 通知 / 多档轮换
目标: VM.Standard.A1.Flex  2 OCPU 12GB 或 4 OCPU 14GB / 100GB / Ubuntu 24.04
"""
import oci
import datetime
import json
import os
import random
import socket
import sys
import time
import urllib.request

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LOG_FILE = os.path.join(BASE_DIR, "retry.log")
RESULT_FILE = os.path.join(BASE_DIR, "result_retry.json")
PUSH_FILE = os.path.join(BASE_DIR, "pushplus.txt")
LOCAL_SETTINGS_FILE = os.path.join(BASE_DIR, "local_settings.json")
LOCK_PORT = 47123


def load_local_settings():
    """私有配置（不入库）：subnet_id / ad_name。也可用环境变量覆盖。"""
    if not os.path.exists(LOCAL_SETTINGS_FILE):
        return {}
    try:
        with open(LOCAL_SETTINGS_FILE, encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        print(f"local_settings.json 读取失败: {e}", flush=True)
        return {}


_local = load_local_settings()

INSTANCE_NAME_PREFIX = "arm-server"
MAX_INSTANCES = 2
UBUNTU_VERSION = "24.04"
TARGETS = [(2, 12)]
ARM_OCPUS, ARM_MEMORY_IN_GBS = TARGETS[0]
BOOT_VOLUME_SIZE_IN_GBS = 100
WAIT_RANGE = (75, 105)
SELF_CHECK_EVERY = 20
TIMEOUT = (10, 30)
NET_ERR_SLEEP = 30

AD_NAME = os.environ.get("OCI_AD_NAME") or _local.get("ad_name") or "KjKl:AP-OSAKA-1-AD-1"
AD_NAMES = []  # 启动时由 load_ads() 填充；尝试时按顺序轮换，避免死磕单一可用域
SUBNET_ID = os.environ.get("OCI_SUBNET_ID") or _local.get("subnet_id") or ""

# 单实例锁
_lock = socket.socket()
try:
    _lock.bind(("127.0.0.1", LOCK_PORT))
    _lock.listen(1)
except OSError:
    print("已有抢机实例在运行，本次退出")
    sys.exit(0)

config = oci.config.from_file()
COMPARTMENT_ID = config["tenancy"]

if not SUBNET_ID:
    raise SystemExit(
        "缺少 subnet_id：请在 local_settings.json 写入 {\"subnet_id\": \"ocid1.subnet...\"}，"
        "或设置环境变量 OCI_SUBNET_ID")


def trim_log(keep_hours=24):
    try:
        if not os.path.exists(LOG_FILE):
            return
        cutoff = time.time() - keep_hours * 3600
        kept = []
        with open(LOG_FILE, encoding="utf-8", errors="ignore") as f:
            for ln in f:
                if ln.startswith("[") and len(ln) > 20:
                    try:
                        ts = time.mktime(time.strptime(ln[1:20], "%Y-%m-%d %H:%M:%S"))
                        if ts >= cutoff:
                            kept.append(ln)
                        continue
                    except Exception:
                        pass
                kept.append(ln)
        with open(LOG_FILE, "w", encoding="utf-8") as f:
            f.writelines(kept)
    except Exception:
        pass


_trim_counter = 0


def log(msg):
    global _trim_counter
    line = f"[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
    try:
        print(line, flush=True)
    except Exception:
        pass
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass
    _trim_counter += 1
    if _trim_counter % 20 == 1:
        trim_log(24)


def push(title, body):
    try:
        token = os.environ.get("PUSHPLUS_TOKEN", "").strip()
        if not token and os.path.exists(PUSH_FILE):
            with open(PUSH_FILE, encoding="utf-8") as f:
                token = f.read().strip()
        if not token:
            return
        data = json.dumps({"token": token, "title": title, "content": body}).encode()
        req = urllib.request.Request(
            "https://www.pushplus.plus/send", data=data,
            headers={"Content-Type": "application/json"}, method="POST")
        urllib.request.urlopen(req, timeout=15).read()
    except Exception as e:
        log(f"推送失败: {e}")


def load_ssh_public_key():
    path = config.get("ssh_public_key_file")
    if not path:
        raise SystemExit("config 缺少 ssh_public_key_file")
    with open(path, encoding="utf-8-sig") as f:
        return f.read().strip()


SSH_PUBLIC_KEY = load_ssh_public_key()


def get_image():
    compute = oci.core.ComputeClient(config, timeout=TIMEOUT)
    images = compute.list_images(
        COMPARTMENT_ID,
        operating_system="Canonical Ubuntu",
        operating_system_version=UBUNTU_VERSION,
        shape="VM.Standard.A1.Flex",
        sort_by="TIMECREATED",
        sort_order="DESC",
    ).data
    if not images:
        raise RuntimeError(f"未找到 Ubuntu {UBUNTU_VERSION} ARM 镜像")
    return images[0].id


def load_ads():
    """拉取租户下的所有可用域；配置里指定的 AD_NAME 排最前，取不到就只用它。"""
    global AD_NAMES
    try:
        identity = oci.identity.IdentityClient(config, timeout=TIMEOUT)
        names = [a.name for a in identity.list_availability_domains(COMPARTMENT_ID).data]
    except Exception as e:
        log(f"取可用域失败，回退单 AD: {type(e).__name__}: {str(e)[:120]}")
        names = []
    if not names:
        names = [AD_NAME]
    elif AD_NAME in names:
        names.remove(AD_NAME)
        names.insert(0, AD_NAME)
    # 只拿到 1 个 AD 时，先看 subnet 是不是区域级（regional）。
    # 区域级 subnet 才能把实例放到同区其他 AD；AD 级 subnet 换 AD 会直接创建失败，
    # 那种情况就老老实实死磕这一个域，不瞎猜。
    if len(names) == 1:
        try:
            net = oci.core.VirtualNetworkClient(config, timeout=TIMEOUT)
            subnet_ad = net.get_subnet(SUBNET_ID).data.availability_domain
            if subnet_ad:
                log("subnet 是 AD 级（%s），只能在该 AD 创建，不补其他 AD" % subnet_ad.split(":")[-1])
            elif names[0].endswith("-AD-1"):
                prefix = names[0][:-5]
                names = names + [f"{prefix}-AD-2", f"{prefix}-AD-3"]
                log("subnet 是区域级，补足 AD-2 / AD-3 一起轮换，容量池扩大到 3 个域")
        except Exception as e:
            log(f"检查 subnet 失败，保持单 AD: {type(e).__name__}: {str(e)[:100]}")
    AD_NAMES = names
    log("可用域轮换: " + " / ".join(AD_NAMES))
    return AD_NAMES


def try_create(subnet_id, image_id, token, name, ad):
    compute = oci.core.ComputeClient(config, timeout=TIMEOUT)
    return compute.launch_instance(
        oci.core.models.LaunchInstanceDetails(
            compartment_id=COMPARTMENT_ID,
            display_name=name,
            availability_domain=ad,
            shape="VM.Standard.A1.Flex",
            shape_config=oci.core.models.LaunchInstanceShapeConfigDetails(
                ocpus=ARM_OCPUS,
                memory_in_gbs=ARM_MEMORY_IN_GBS,
            ),
            source_details=oci.core.models.InstanceSourceViaImageDetails(
                image_id=image_id,
                boot_volume_size_in_gbs=BOOT_VOLUME_SIZE_IN_GBS,
            ),
            create_vnic_details=oci.core.models.CreateVnicDetails(
                subnet_id=subnet_id,
                assign_public_ip=True,
            ),
            metadata={"ssh_authorized_keys": SSH_PUBLIC_KEY},
        ),
        opc_retry_token=token,
    ).data


def list_instances():
    compute = oci.core.ComputeClient(config, timeout=TIMEOUT)
    return compute.list_instances(COMPARTMENT_ID).data


def live_instances():
    return [x for x in list_instances()
            if x.lifecycle_state not in ("TERMINATED", "TERMINATING")]


def next_instance_name(live):
    """在已有实例名里找下一个没被占用的序号，生成 arm-server-N。"""
    used = set()
    for x in live:
        n = (x.display_name or "").strip()
        if n.startswith(INSTANCE_NAME_PREFIX):
            suf = n[len(INSTANCE_NAME_PREFIX):].lstrip("-_ ")
            if suf.isdigit():
                used.add(int(suf))
    i = 1
    while i in used:
        i += 1
    return f"{INSTANCE_NAME_PREFIX}-{i}"


def main():
    global ARM_OCPUS, ARM_MEMORY_IN_GBS
    log("=== oci-arm-retry 云主机版启动 ===  目标: A1.Flex "
        + " / ".join("%d核%dG" % (o, m) for o, m in TARGETS)
        + " / %dG / Ubuntu%s / 最多%d台" % (BOOT_VOLUME_SIZE_IN_GBS, UBUNTU_VERSION, MAX_INSTANCES))

    image_id = None
    for i in range(1, 11):
        try:
            image_id = get_image()
            log(f"镜像就绪: {image_id}")
            break
        except Exception as e:
            log(f"取镜像失败(第{i}次): {type(e).__name__} {e}")
            time.sleep(30)
    if not image_id:
        log("镜像始终取不到，退出")
        push("甲骨文抢机❌", "云主机版取镜像失败，进程退出")
        return

    load_ads()

    live = live_instances()
    if len(live) >= MAX_INSTANCES:
        log(f"已有 {len(live)} 台实例（{'、'.join(x.display_name for x in live)}），"
            f"达到上限 {MAX_INSTANCES} 台，不再抢")
        return
    target_name = next_instance_name(live)
    log(f"当前已有 {len(live)} 台，本轮目标 {target_name}（第 {len(live) + 1}/{MAX_INSTANCES} 台）")

    attempt = 0
    rate_hits = 0
    lo, hi = WAIT_RANGE
    good_streak = 0
    while True:
        attempt += 1
        ARM_OCPUS, ARM_MEMORY_IN_GBS = TARGETS[(attempt - 1) % len(TARGETS)]
        ad = AD_NAMES[(attempt - 1) % len(AD_NAMES)]
        spec = f"{ARM_OCPUS}核{ARM_MEMORY_IN_GBS}G@{ad.split(':')[-1]}"
        token = f"arm-{int(time.time()*1000)}-{random.randint(1000,9999)}"
        try:
            inst = try_create(SUBNET_ID, image_id, token, target_name, ad)
            log(f"✅ 成功! [{spec}] {inst.display_name} {inst.id} 状态={inst.lifecycle_state}")
            with open(RESULT_FILE, "w", encoding="utf-8") as f:
                json.dump({"id": inst.id, "name": inst.display_name,
                           "state": inst.lifecycle_state,
                           "time": f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S}"}, f, ensure_ascii=False)
            try:
                total = len(live_instances())
            except Exception:
                total = 0
            push("甲骨文抢机✅",
                 f"已创建 {inst.display_name} {ARM_OCPUS}核{ARM_MEMORY_IN_GBS}G / {BOOT_VOLUME_SIZE_IN_GBS}G")
            if total >= MAX_INSTANCES:
                log(f"抢到后共 {total} 台，达到上限 {MAX_INSTANCES}，收工")
                return
            log(f"抢到后共 {total} 台，未达上限 {MAX_INSTANCES}，退出本轮交下一轮续抢")
            sys.exit(3)
        except oci.exceptions.ServiceError as e:
            msg = str(e.message or e)
            code = getattr(e, "status", 0)
            if "capacity" in msg.lower():
                rate_hits = 0
                log(f"#{attempt} [{spec}] 没货 (Out of host capacity)")
            elif code == 429 or "TooManyRequests" in msg or "too many" in msg.lower():
                rate_hits += 1
                log(f"#{attempt} [{spec}] ⚠️ 限流 {rate_hits} 次: {msg[:120]}")
            else:
                log(f"#{attempt} [{spec}] 其他错误 {code}: {msg[:160]}")
        except Exception as e:
            log(f"#{attempt} [{spec}] 网络异常: {type(e).__name__}: {str(e)[:160]}")
            time.sleep(NET_ERR_SLEEP)
            continue

        if attempt % SELF_CHECK_EVERY == 0:
            try:
                live = live_instances()
                if len(live) >= MAX_INSTANCES:
                    log(f"自检: 已有 {len(live)} 台，达到上限 {MAX_INSTANCES}，停止抢机")
                    push("甲骨文抢机✅", f"已有 {len(live)} 台实例，达到目标，收工")
                    return
                log(f"自检: 当前 {len(live)} 台，继续抢 {target_name}")
            except Exception as e:
                log(f"自检失败: {type(e).__name__}")

        if rate_hits >= 1:
            # 一次限流只退避 100s（原来 300s，18 分钟一轮里白扔掉 5 分钟），
            # 连续限流再翻倍，上限 600s。
            wait = min(100 * (2 ** (rate_hits - 1)), 600)
            lo = max(lo, min(int(lo * 1.4), 200))
            hi = max(hi, min(int(hi * 1.4), 260))
            log(f"限流退避 {wait}s，基准间隔上调为 {lo}~{hi}s")
        else:
            good_streak += 1
            if good_streak >= 5 and lo > WAIT_RANGE[0]:
                lo = max(WAIT_RANGE[0], int(lo * 0.8))
                hi = max(WAIT_RANGE[1], int(hi * 0.8))
                good_streak = 0
                log(f"连续通畅，基准间隔回落为 {lo}~{hi}s")
            wait = random.randint(lo, hi)
        time.sleep(wait)


if __name__ == "__main__":
    main()
