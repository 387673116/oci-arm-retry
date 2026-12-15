#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""甲骨文抢机 · 每日早报

每天早上（北京时间 07:30）由 GitHub Actions 触发，查一次 OCI 实例现状，
把结果用 PushPlus 推到微信。只读，不发创建请求，不影响正在跑的抢机任务。
"""
import datetime
import json
import os
import sys
import urllib.request

import oci

CST = datetime.timezone(datetime.timedelta(hours=8))
TARGET = int(os.environ.get("TARGET_COUNT", "2"))
REGION_ALIAS = {"ap-osaka-1": "大阪", "ap-tokyo-1": "东京", "ap-singapore-1": "新加坡",
                "ap-hongkong-1": "香港", "ap-seoul-1": "首尔", "us-ashburn-1": "阿什本"}


def push(title, body):
    token = os.environ.get("PUSHPLUS_TOKEN", "").strip()
    if not token and os.path.exists("pushplus.txt"):
        token = open("pushplus.txt", encoding="utf-8").read().strip()
    if not token:
        print("没有 PUSHPLUS_TOKEN，跳过推送")
        return False
    data = json.dumps({"token": token, "title": title, "content": body}).encode()
    req = urllib.request.Request("https://www.pushplus.plus/send", data=data,
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        print(urllib.request.urlopen(req, timeout=20).read().decode()[:200])
        return True
    except Exception as e:
        print("推送失败:", e)
        return False


def public_ip_of(net, compartment, instance_id):
    try:
        atts = oci.pagination.list_call_get_all_results(
            net.list_vnic_attachments, compartment, instance_id=instance_id).data
        for a in atts:
            vnic = net.get_vnic(a.vnic_id).data
            if vnic.public_ip:
                return vnic.public_ip
    except Exception:
        pass
    return ""


def recent_runs():
    """读最近一轮 Actions 运行状态，判断抢机是否还活着（只读 GITHUB_TOKEN）。"""
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    tok = os.environ.get("GITHUB_TOKEN", "")
    if not repo or not tok:
        return ""
    url = f"https://api.github.com/repos/{repo}/actions/workflows/retry.yml/runs?per_page=1"
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {tok}",
                                              "Accept": "application/vnd.github+json"})
    try:
        d = json.load(urllib.request.urlopen(req, timeout=20))
        runs = d.get("workflow_runs", [])
        if not runs:
            return "查不到运行记录"
        r = runs[0]
        t = datetime.datetime.fromisoformat(r["created_at"].replace("Z", "+00:00")).astimezone(CST)
        if r["status"] != "completed":
            return f"最近一轮 {t:%m-%d %H:%M} 开跑，仍在进行，每 20 分钟一轮"
        state = "正常结束" if r["conclusion"] == "success" else f"异常（{r['conclusion']}）"
        return f"最近一轮 {t:%m-%d %H:%M} 已{state}，每 20 分钟一轮"
    except Exception as e:
        return f"（查运行状态失败：{type(e).__name__}）"


def main():
    cfg = oci.config.from_file()
    tenancy = cfg["tenancy"]
    region = cfg.get("region", "")
    compute = oci.core.ComputeClient(cfg, timeout=60)
    net = oci.core.VirtualNetworkClient(cfg, timeout=60)

    insts = [i for i in oci.pagination.list_call_get_all_results(
        compute.list_instances, tenancy).data
        if i.lifecycle_state not in ("TERMINATED", "TERMINATING")]

    now = datetime.datetime.now(CST)
    ok = len(insts) >= TARGET
    lines = [f"状态：{'✅ 已抢到 ' if ok else '⏳ 还没抢到（'}"]
    if ok:
        lines[0] += f"{len(insts)}/{TARGET} 台"
    else:
        lines[0] += f"{len(insts)}/{TARGET} 台）"

    if insts:
        lines.append("")
        for n, i in enumerate(insts, 1):
            sc = i.shape_config
            spec = f"{int(sc.ocpus)} 核 {int(sc.memory_in_gbs)}G" if sc and sc.ocpus else i.shape
            ip = public_ip_of(net, tenancy, i.id)
            made = i.time_created.astimezone(CST).strftime("%m-%d %H:%M")
            lines.append(f"{n}) {i.display_name}")
            lines.append(f"   {spec} · {i.shape} · {i.lifecycle_state}")
            lines.append(f"   IP {ip or '（无公网IP）'} · {(REGION_ALIAS.get(region, region))} · 建于 {made}")
    else:
        lines.append("")
        lines.append("账号里目前 0 台 A1 实例，抢机脚本仍在按 20 分钟一轮的节奏跑。")

    rr = recent_runs()
    if rr:
        lines.append("")
        lines.append(f"抢机进程：{rr}")
    lines.append(f"报告时间：{now:%m-%d %H:%M}")

    body = "\n".join(lines)
    print(body)
    push(f"甲骨文抢机日报 {'已抢到' if ok else '暂无'} {now:%m-%d}", body)
    return 0


if __name__ == "__main__":
    sys.exit(main())
