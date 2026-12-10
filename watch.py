"""올리 사이트 멈춤 감시 — PC가 꺼져 있어도 GitHub Actions에서 돈다.

1분마다 사이트의 확인 길(/api/watch/ping)을 부르고, 연속 3번 실패하면(약 2~3분) 선생님 휴대폰으로 알림을 한 번 보낸다.
사이트가 꺼져 있으면 서버를 거치는 알림은 못 가므로, 살아 있을 때 1시간마다 받아 둔 '미리 만든 알림'
(기기별 서명·암호화 끝난 요청, 23시간 유효)을 푸시 서버로 그대로 보낸다. 다시 열리면 '다시 열렸어요'를 한 번(서버 경유).

비밀은 저장소 Secrets의 WATCH_KEY 하나뿐(감시 전용 열쇠: 알림 묶음 받기·다시 열렸어요 보내기만 됨).
상태·알림 묶음은 WATCH_KEY로 암호화해 Actions 캐시(state.enc)로 다음 실행에 넘긴다(로그·저장소에는 안 남김).

  python3 watch.py           감시(RUN_MINUTES 동안, 기본 345분)
  python3 watch.py test      시험 알림 한 번 보내고 끝
"""
import base64, json, os, subprocess, sys, time, urllib.error, urllib.request
from datetime import datetime, timedelta, timezone

SITE = os.environ.get("WATCH_SITE", "https://homeworkapp-web-beta.vercel.app")
EVERY_S = float(os.environ.get("WATCH_EVERY_S", "60"))   # 확인 간격
FAILS_TO_ALERT = 3    # 연속 몇 번 실패하면 알림(1분 간격 → 첫 실패 뒤 약 2분)
PACK_EVERY_S = 3600   # 알림 묶음 새로 받기
STATE = "state.enc"
KEY = os.environ.get("WATCH_KEY", "")
KST = timezone(timedelta(hours=9))


def log(*a):
    print(datetime.now(KST).strftime("%m-%d %H:%M:%S"), *a, flush=True)


def http(path, method="GET", body=None, auth=False, timeout=20):
    h = {"User-Agent": "olly-watch"}
    if auth:
        h["Authorization"] = "Bearer " + KEY
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        h["Content-Type"] = "application/json"
    req = urllib.request.Request(SITE + "/api/" + path, data=data, method=method, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read()


def check():
    """(ok, 종류, 짧은 이유). 종류: pay(402 결제 한도로 꺼짐) / err(서버 오류) / net(연결 안 됨)"""
    try:
        code, raw = http("watch/ping")
        if code == 200 and json.loads(raw or b"{}").get("ok"):
            return True, "", "ok"
        return False, "err", f"{code}"
    except urllib.error.HTTPError as e:
        try:
            txt = e.read(400).decode("utf-8", "replace")
        except Exception:
            txt = ""
        kind = "pay" if e.code == 402 or "DEPLOYMENT_DISABLED" in txt else "err"
        return False, kind, f"{e.code} {txt[:80]}".strip()
    except Exception as e:
        return False, "net", str(e)[:120]


# ── 상태(암호화해서 캐시로 넘김) ──
def load():
    if not KEY or not os.path.exists(STATE):
        return {}
    try:
        out = subprocess.run(["openssl", "enc", "-d", "-aes-256-cbc", "-pbkdf2", "-pass", "env:WATCH_KEY", "-in", STATE],
                             capture_output=True, check=True).stdout
        return json.loads(out)
    except Exception as e:
        log("이전 상태를 못 읽음(새로 시작):", str(e)[:80])
        return {}


def save(st):
    if not KEY:
        return
    subprocess.run(["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-pass", "env:WATCH_KEY", "-out", STATE],
                   input=json.dumps(st).encode(), check=True)


def refresh_pack(st, force=False):
    if not force and time.time() - st.get("pack_at", 0) < PACK_EVERY_S:
        return
    try:
        code, raw = http("watch/pack", "POST", {}, auth=True, timeout=60)
        st["pack"], st["pack_at"] = json.loads(raw), time.time()
        log(f"알림 묶음 새로 받음(기기 {len(st['pack'].get('items', []))}곳)")
    except Exception as e:
        st["pack_at"] = time.time() - PACK_EVERY_S + 600   # 10분 뒤 다시
        log("!! 알림 묶음 받기 실패(10분 뒤 다시):", str(e)[:150])


def push_direct(st, kind):
    """미리 만든 알림을 푸시 서버로 바로 보냄. 받은 기기 수"""
    pack = st.get("pack") or {}
    if not pack.get("items"):
        log("!! 미리 만든 알림이 없음(사이트가 살아 있을 때 받아 둬야 함)")
        return 0
    if time.time() * 1000 > pack.get("exp", 0):
        log("!! 미리 만든 알림의 서명 기한이 지남 — 그래도 보내 봄")
    sent = 0
    for it in pack["items"]:
        m = it.get("msgs", {}).get(kind) or it.get("msgs", {}).get("net")
        if not m:
            continue
        host = it.get("endpoint", "").split("/")[2] if "://" in it.get("endpoint", "") else "?"
        try:
            req = urllib.request.Request(it["endpoint"], data=base64.b64decode(m["body"]), method="POST", headers=m["headers"])
            with urllib.request.urlopen(req, timeout=30) as r:
                if r.status < 300:
                    sent += 1
            log(f"  알림 보냄 → {host}")
        except Exception as e:
            log(f"  알림 실패 → {host}: {str(e)[:100]}")
    return sent


def step(st):
    ok, kind, why = check()
    now = time.time()
    if ok:
        if st.get("sent"):
            since = datetime.fromtimestamp(st["since"], KST).strftime("%H:%M")
            mins = round((now - st["since"]) / 60)
            try:
                http("watch/back", "POST", {"since": since, "minutes": mins}, auth=True, timeout=60)
                log(f"사이트 다시 열림({since}부터 약 {mins}분) → 다시 열렸어요 알림 보냄")
            except Exception as e:
                log("!! 다시 열렸어요 알림 실패(1분 뒤 다시):", str(e)[:150])
                return
        elif st.get("fails"):
            log(f"사이트 다시 닿음(실패 {st['fails']}번 뒤, 알림 전)")
        for k in ("fails", "since", "kind", "sent"):
            st.pop(k, None)
        refresh_pack(st)
        return
    st["fails"] = st.get("fails", 0) + 1
    st.setdefault("since", now)
    st["kind"] = kind
    log(f"!! 사이트 확인 실패 {st['fails']}번째({kind}): {why}")
    if st["fails"] >= FAILS_TO_ALERT and not st.get("sent"):
        n = push_direct(st, kind)
        if n:
            st["sent"] = now
            log(f"!! 사이트 멈춤 알림 보냄({kind}, 기기 {n}곳) — 다시 열리면 한 번 더 알림")


def main():
    if not KEY:
        sys.exit("WATCH_KEY(저장소 Secrets)가 없어요")
    st = load()
    if len(sys.argv) > 1 and sys.argv[1] == "test":
        refresh_pack(st, force=True)
        n = push_direct(st, "test")
        save(st)
        log(f"시험 알림: 기기 {n}곳에 보냄")
        sys.exit(0 if n else 1)
    end = time.time() + float(os.environ.get("RUN_MINUTES", "345")) * 60
    log(f"감시 시작: 이전 상태 {'있음' if st else '없음'}, 실패 {st.get('fails', 0)}번, 알림 보냄 {'예' if st.get('sent') else '아니오'}")
    while True:
        t0 = time.time()
        try:
            step(st)
        except Exception as e:
            log("!! 감시 오류:", str(e)[:200])
        save(st)
        if time.time() + EVERY_S > end:
            break
        time.sleep(max(1, EVERY_S - (time.time() - t0)))
    log("이번 실행 끝 — 다음 실행이 이어받음")


if __name__ == "__main__":
    main()
