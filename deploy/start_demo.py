"""하이브리드 데모를 한 번에 켠다: 백엔드(Sepolia 연결) + Cloudflare 임시 터널. Ctrl+C 로 둘 다 끈다.

겪었던 문제를 처리한다.
- 백엔드가 Windows 소켓 오류(WinError 10014)로 가끔 시작에 실패한다 → 정상 응답할 때까지 재시도한다.
- 터널은 백엔드가 준비된 뒤에 띄우고, 이전 로그의 낡은 주소를 읽지 않도록 로그를 비우고 시작한다.
- 터널 발급이 429(요청 제한)로 거절되면 간격을 두고 다시 시도한다.
- 주소를 받은 뒤 실제로 접속되는지 확인하고 나서 알려 준다.

사용: python deploy/start_demo.py --cors https://<앱>.vercel.app
"""
from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _common import ROOT

TUNNEL_URL = re.compile(r"https://(?!api\.)[a-z0-9-]+\.trycloudflare\.com")


def parse_tunnel_url(text: str) -> str | None:
    """cloudflared 로그에서 임시 공개 주소를 찾는다."""
    m = TUNNEL_URL.search(text)
    return m.group(0) if m else None


def healthy(url: str, timeout: float = 5) -> bool:
    try:
        req = urllib.request.Request(url + "/api/health", headers={"User-Agent": "demo-check"})
        return urllib.request.urlopen(req, timeout=timeout).status == 200
    except Exception:  # noqa: BLE001
        return False


def find_cloudflared() -> str:
    p = shutil.which("cloudflared") or r"C:\Program Files (x86)\cloudflared\cloudflared.exe"
    if not Path(p).exists():
        sys.exit("cloudflared 를 찾을 수 없습니다")
    return p


def start_backend(cors: str, port: int, log: Path, tries: int = 5) -> subprocess.Popen:
    base = f"http://127.0.0.1:{port}"
    cmd = [sys.executable, str(ROOT / "deploy" / "run_hybrid.py"), "--port", str(port)] + (["--cors", cors] if cors else [])
    for n in range(1, tries + 1):
        out = log.open("w", encoding="utf-8")
        proc = subprocess.Popen(cmd, cwd=ROOT, stdout=out, stderr=subprocess.STDOUT)
        for _ in range(40):
            time.sleep(1.5)
            if proc.poll() is not None:
                break
            if healthy(base):
                print(f"백엔드 준비 완료 (시도 {n})")
                return proc
        if proc.poll() is None:
            proc.terminate()
        print(f"백엔드 시작 실패 (시도 {n}/{tries}) — 로그: {log}")
        time.sleep(3)
    sys.exit("백엔드를 시작하지 못했습니다")


def start_tunnel(port: int, log: Path, tries: int = 6) -> tuple[subprocess.Popen, str]:
    exe = find_cloudflared()
    for n in range(1, tries + 1):
        log.write_text("", encoding="utf-8")  # 이전 실행의 낡은 주소를 읽지 않도록 비운다
        out = log.open("w", encoding="utf-8")
        proc = subprocess.Popen([exe, "tunnel", "--url", f"http://127.0.0.1:{port}", "--no-autoupdate"], stdout=out, stderr=subprocess.STDOUT)
        url = None
        for _ in range(40):
            time.sleep(2)
            if proc.poll() is not None:
                break
            url = parse_tunnel_url(log.read_text(encoding="utf-8", errors="replace"))
            if url:
                break
        if url:
            for _ in range(30):  # 새 주소가 DNS 에 퍼질 때까지
                if healthy(url, timeout=10):
                    return proc, url
                time.sleep(4)
        if proc.poll() is None:
            proc.terminate()
        print(f"터널 발급 실패 (시도 {n}/{tries}) — 60초 뒤 다시 시도합니다(429 요청 제한일 수 있음)")
        time.sleep(60)
    sys.exit("터널을 열지 못했습니다")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cors", default="", help="허용할 프론트엔드 도메인(쉼표로 여러 개)")
    ap.add_argument("--port", type=int, default=8000)
    a = ap.parse_args()
    data = ROOT / "data"
    data.mkdir(exist_ok=True)
    procs: list[subprocess.Popen] = []
    try:
        backend = start_backend(a.cors, a.port, data / "backend.log")
        procs.append(backend)
        tunnel, url = start_tunnel(a.port, data / "tunnel.log")
        procs.append(tunnel)
        print(f"\n터널 주소: {url}\n"
              "Vercel 의 VITE_API_URL 을 이 주소로 바꾸고 Redeploy 하세요. 끄려면 Ctrl+C.\n"
              "(켜져 있는 동안 5분마다 Heartbeat 트랜잭션이 나갑니다)", flush=True)
        while all(p.poll() is None for p in procs):
            time.sleep(3)
        print("프로세스가 종료되었습니다. 백엔드·터널 상태를 확인하세요.", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 0
    finally:
        for p in procs:
            if p.poll() is None:
                p.terminate()
        for p in procs:
            try:
                p.wait(timeout=10)
            except subprocess.TimeoutExpired:
                p.kill()


if __name__ == "__main__":
    raise SystemExit(main())
