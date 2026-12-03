#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""coldspan-10 并发双请求脚本 race_cs_10。

复现并验收两段争用：
  赛道一（开场场景）：锡苗袋22 没有铅封，两名交班员同时 POST /api/surveys/submit
                    —— 两次都必须被缺封闸拒绝（400，拒因含「铅封」），
                    正式贯验表零新增双绿，旁路账册留下两轨影子，齐套灯读未齐，
                    封详情对封号空缺。
  赛道二（封号锁）：同一枚完好封号 SEAL-RACE-LOCK 被两个请求同时贯验
                    —— 恰好一个 200 写双绿，另一个 409 封号锁拒绝，
                    同一封号在 handoff_survey 只有一行齐套已贯验绿行。

脚本默认自启一个临时数据目录的 uvicorn 服务（真实 HTTP 双请求）；
也可用 --base-url http://127.0.0.1:13100 对已运行服务发压（该服务需已含锡苗袋22夹具）。

退出码 0 = 全部验收通过；1 = 有失败。
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
BACKEND = REPO / "backend"
PORT_FALLBACK = 13110


def free_port() -> int:
    import socket

    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])
    finally:
        s.close()


def http_request(method: str, url: str, body: dict | None = None, cookie: str | None = None, timeout: int = 30):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json; charset=utf-8"}
    if cookie:
        headers["Cookie"] = cookie
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else {}, resp.headers
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            payload = {"detail": raw}
        return e.code, payload, e.headers


def is_created(status: int) -> bool:
    # Litestar 的 @post 成功默认返回 201；显式 Response 场景可能是 200
    return status in (200, 201)


def wait_up(base: str, deadline_s: int = 90) -> None:
    deadline = time.time() + deadline_s
    last = None
    while time.time() < deadline:
        try:
            status, _, _ = http_request("GET", f"{base}/api/session", timeout=5)
            if status == 200:
                return
        except Exception as e:  # noqa: BLE001
            last = e
        time.sleep(0.5)
    raise RuntimeError(f"服务在 {deadline_s}s 内未就绪：{last}")


class Report:
    def __init__(self) -> None:
        self.checks: list[tuple[str, bool, str]] = []

    def check(self, name: str, ok: bool, detail: str = "") -> bool:
        self.checks.append((name, bool(ok), detail))
        print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" -- {detail}" if detail else ""))
        return bool(ok)

    def all_ok(self) -> bool:
        return all(ok for _, ok, _ in self.checks)


def concurrent_two(fn_a, fn_b):
    """两个线程在同一屏障后同时发请求，返回 [result_a, result_b]（按线程顺序）。"""
    barrier = threading.Barrier(2)
    out: list = [None, None]

    def worker(idx: int, fn):
        barrier.wait()
        out[idx] = fn()

    t1 = threading.Thread(target=worker, args=(0, fn_a), name="race-A")
    t2 = threading.Thread(target=worker, args=(1, fn_b), name="race-B")
    t1.start(); t2.start(); t1.join(timeout=60); t2.join(timeout=60)
    assert not t1.is_alive() and not t2.is_alive(), "并发请求线程超时"
    return out


def db_counts(data_dir: Path) -> dict:
    conn = sqlite3.connect(data_dir / "coldspan.sqlite3", timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        def scalar(sql: str, args=()):
            return int(conn.execute(sql, args).fetchone()[0])

        return {
            "survey_total": scalar("SELECT COUNT(*) FROM handoff_survey"),
            "bag22_green": scalar(
                "SELECT COUNT(*) FROM handoff_survey WHERE box_code=? AND kit_light='齐套' AND status='已贯验'",
                ("锡苗袋22",),
            ),
            "bag22_formal": scalar("SELECT COUNT(*) FROM handoff_survey WHERE box_code=?", ("锡苗袋22",)),
            "bag22_shadow": scalar("SELECT COUNT(*) FROM bypass_ledger WHERE box_code=?", ("锡苗袋22",)),
            "lock_race": scalar("SELECT COUNT(*) FROM seal_number_lock WHERE seal_no=?", ("SEAL-RACE-LOCK",)),
            "race_green": scalar(
                "SELECT COUNT(*) FROM handoff_survey WHERE seal_no=? AND kit_light='齐套' AND status='已贯验'",
                ("SEAL-RACE-LOCK",),
            ),
        }
    finally:
        conn.close()


def run_against(base: str, data_dir: Path | None, rep: Report) -> None:
    # 登录（dispatcher 可写；两名交班员在服务层用不同 actor，HTTP 共用写账号）
    status, login, headers = http_request(
        "POST", f"{base}/api/login", {"username": "dispatcher", "password": "coldspan"}
    )
    rep.check("登录 dispatcher", is_created(status) and login.get("ok") is True, f"status={status}")
    set_cookie = headers.get("Set-Cookie", "")
    cookie = set_cookie.split(";", 1)[0] if set_cookie else "coldspan_session="
    rep.check("取得会话 Cookie", cookie.startswith("coldspan_session=") and len(cookie) > 20)

    # 赛道一：锡苗袋22 无封，双人并发贯验
    def post_bag22(survey_no: str):
        return http_request(
            "POST",
            f"{base}/api/surveys/submit",
            {"survey_no": survey_no, "box_code": "锡苗袋22"},
            cookie=cookie,
        )

    (s1, b1, _), (s2, b2, _) = concurrent_two(
        lambda: post_bag22("SV-RACE-22-A"), lambda: post_bag22("SV-RACE-22-B")
    )
    print(f"[race-1] 请求A status={s1} detail={b1.get('detail')}")
    print(f"[race-1] 请求B status={s2} detail={b2.get('detail')}")
    rep.check("赛道一 两请求均被拒(400)", s1 == 400 and s2 == 400, f"{s1}/{s2}")
    rep.check(
        "赛道一 拒因均含铅封",
        "铅封" in str(b1.get("detail", "")) and "铅封" in str(b2.get("detail", "")),
        f"{b1.get('detail')} | {b2.get('detail')}",
    )

    # 列表读拒因 + 无封戳
    st, view, _ = http_request("GET", f"{base}/api/surveys/view", cookie=cookie)
    bag_shadows = [r for r in view.get("shadows", []) if r.get("box_code") == "锡苗袋22"]
    rep.check("贯验列表读到锡苗袋22拒因影子", st == 200 and len(bag_shadows) >= 2,
              f"shadows={len(bag_shadows)}")
    rep.check("影子带无封戳与拒因", all(r.get("seal_stamp") == "无封" and "铅封" in r.get("reject_reason", "") for r in bag_shadows))

    # 齐套灯：无封不假亮（release_svc 读集合）
    st, light, _ = http_request(
        "GET", f"{base}/api/releases/kit-light?box_code=" + urllib.parse.quote("锡苗袋22"), cookie=cookie
    )
    rep.check("齐套灯读为未齐", st == 200 and light.get("kit_light") == "未齐" and light.get("sealed") is False,
              json.dumps(light, ensure_ascii=False))

    # 封详情：封号空缺
    st, seals, _ = http_request(
        "GET", f"{base}/api/seals/by-box/" + urllib.parse.quote("锡苗袋22"), cookie=cookie
    )
    rep.check("封详情核对无封号", st == 200 and seals.get("items") == [], json.dumps(seals, ensure_ascii=False))

    # 影子对账
    st, recon, _ = http_request("GET", f"{base}/api/linkage/shadow-reconcile", cookie=cookie)
    rep.check("旁路两轨影子对账平", st == 200 and recon.get("ok") is True, json.dumps(recon, ensure_ascii=False)[:400])

    # 赛道二：同一封号双人并发（先造一枚完好封）
    st, created, _ = http_request(
        "POST",
        f"{base}/api/seals",
        {"seal_no": "SEAL-RACE-LOCK", "box_code": "BOX-争用race", "route_seg": "race段→race站", "status": "完好"},
        cookie=cookie,
    )
    rep.check("赛道二 预置完好封号 SEAL-RACE-LOCK", is_created(st), f"status={st} body={created}")

    def post_same_seal(survey_no: str):
        return http_request(
            "POST",
            f"{base}/api/surveys/submit",
            {"survey_no": survey_no, "box_code": "BOX-争用race", "seal_no": "SEAL-RACE-LOCK"},
            cookie=cookie,
        )

    (c1, rb1, _), (c2, rb2, _) = concurrent_two(
        lambda: post_same_seal("SV-RACE-LOCK-A"), lambda: post_same_seal("SV-RACE-LOCK-B")
    )
    print(f"[race-2] 同封号 请求A status={c1} body={json.dumps(rb1, ensure_ascii=False)[:200]}")
    print(f"[race-2] 同封号 请求B status={c2} body={json.dumps(rb2, ensure_ascii=False)[:200]}")
    wins = [c for c in (c1, c2) if is_created(c)]
    locked = [c for c in (c1, c2) if c == 409]
    rep.check("赛道二 恰好一个成功(2xx)", len(wins) == 1, f"statuses={c1}/{c2}")
    rep.check("赛道二 另一个被封号锁拒绝(409)", len(locked) == 1, f"statuses={c1}/{c2}")

    # 数据库终态联查（脚本自启服务时有 data_dir；外部服务模式跳过直接库查）
    if data_dir is not None:
        counts = db_counts(data_dir)
        print(f"[db] {json.dumps(counts, ensure_ascii=False)}")
        rep.check("锡苗袋22 正式双绿行=0", counts["bag22_green"] == 0, str(counts))
        rep.check("锡苗袋22 正式贯验行=0（seed 不含其贯验单）", counts["bag22_formal"] == 0, str(counts))
        rep.check("锡苗袋22 旁路影子=4（两次×两轨）", counts["bag22_shadow"] == 4, str(counts))
        rep.check("同一封号绿行=1", counts["race_green"] == 1, str(counts))
        rep.check("封号锁=1", counts["lock_race"] == 1, str(counts))


def main() -> int:
    parser = argparse.ArgumentParser(description="coldspan-10 并发双请求 race_cs_10")
    parser.add_argument("--base-url", default=None, help="对已运行服务发压；默认自启临时 uvicorn")
    parser.add_argument("--keep-data", action="store_true", help="保留临时数据目录与服务日志")
    args = parser.parse_args()

    rep = Report()
    server_proc: subprocess.Popen | None = None
    data_dir: Path | None = None
    log_fh = None
    try:
        if args.base_url:
            base = args.base_url.rstrip("/")
            wait_up(base)
            run_against(base, None, rep)
        else:
            data_dir = Path(tempfile.mkdtemp(prefix="cs10-race-data-"))
            port = free_port()
            env = dict(os.environ)
            env["COLDSPAN_DATA"] = str(data_dir)
            env["PYTHONPATH"] = str(BACKEND) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
            env["COLDSPAN_FRONTEND"] = str(REPO / "frontend")
            log_path = data_dir / "race-server.log"
            log_fh = open(log_path, "wb")
            server_proc = subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "main:app",
                 "--host", "127.0.0.1", "--port", str(port),
                 "--app-dir", str(BACKEND)],
                cwd=str(BACKEND), env=env, stdout=log_fh, stderr=subprocess.STDOUT,
            )
            base = f"http://127.0.0.1:{port}"
            print(f"[race_cs_10] 自启服务 {base} data={data_dir} log={log_path}")
            wait_up(base)
            run_against(base, data_dir, rep)
    except Exception as e:  # noqa: BLE001
        rep.check(f"脚本执行异常：{type(e).__name__}: {e}", False)
        if server_proc is not None and log_fh is not None:
            try:
                log_fh.flush()
                print("---- server log tail ----")
                print("\n".join((data_dir / "race-server.log").read_text(errors="replace").splitlines()[-30:]))
            except Exception:  # noqa: BLE001
                pass
    finally:
        if server_proc is not None:
            server_proc.terminate()
            try:
                server_proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                server_proc.kill()
        if log_fh is not None:
            log_fh.close()
        if data_dir is not None and not args.keep_data:
            shutil.rmtree(data_dir, ignore_errors=True)

    print("\n==== race_cs_10 结论 ====")
    passed = sum(1 for _, ok, _ in rep.checks if ok)
    print(f"验收 {passed}/{len(rep.checks)} 项通过")
    if rep.all_ok():
        print("RACE_CS_10_PASS：无封双绿被堵、齐套灯不空亮、同封号不写第二行绿。")
        return 0
    print("RACE_CS_10_FAIL：存在未通过验收项，见上。")
    return 1


if __name__ == "__main__":
    sys.exit(main())
