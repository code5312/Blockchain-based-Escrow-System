"""배포 도구(deploy/) 단위 테스트. 체인·네트워크가 필요 없다."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "deploy"))
import fund_roles  # noqa: E402
import make_prod_env  # noqa: E402
import preflight  # noqa: E402
import smoke_test  # noqa: E402
import start_demo  # noqa: E402
from _common import ROLES, is_placeholder  # noqa: E402

KEY = "0x" + "ab12" * 16  # 64 hex, 반복 패턴이 아닌 값
GOOD_ENV = {
    "SEPOLIA_RPC_URL": "https://rpc.example/v2/abc", "ETHERSCAN_API_KEY": "K" * 20,
    **{f"{r}_PRIVATE_KEY": "0x" + f"{i:02x}" * 31 + "7f" for i, r in enumerate(ROLES, start=1)},
    "ADMIN_API_TOKEN": "t" * 40, "OWNER_HMAC_SECRET": "s" * 40,
    "SIGN_WINDOW_SECONDS": "3600", "REFUND_GRACE_SECONDS": "3600", "SUBROGATION_GRACE_SECONDS": "60", "HEARTBEAT_TTL_SECONDS": "600",
}


def scan(files: dict[str, str]) -> list[str]:
    return preflight.scan_tracked_secrets(list(files), read=lambda p: files[p])


# ---------------------------------------------------------------- 비밀 스캐너
def test_scanner_catches_private_key_assignment_in_source():
    assert scan({"backend/app/x.py": f'PRIVATE_KEY = "{KEY}"'})
    assert scan({"frontend/src/a.ts": f"const privateKey: '{KEY}'"})
    assert scan({"scripts/run.sh": f"export DEPLOYER_PRIVATE_KEY={KEY}"})


def test_scanner_catches_tracked_secret_files():
    assert scan({".env": "A=1"})
    assert scan({".env.production": "A=1"})
    assert scan({"keys/deployer.pem": "x"})


def test_scanner_catches_key_like_hex_near_secret_words():
    assert scan({"notes.md": f"demo secret key is {KEY}"})


def test_scanner_allows_known_public_hashes_and_examples():
    golden = "0x97133e33f84b7c44a082b63de77119eaac62594e597b8c01258c4a9f02ec176b"
    assert scan({"contracts/test/RightsHash.t.sol": f"assertEq(h, {golden});"}) == []
    assert scan({".env.example": "DEPLOYER_PRIVATE_KEY="}) == []
    assert scan({"a.sol": "bytes32 x = 0x" + "11" * 32 + ";"}) == []  # 반복 패턴(테스트 상수)
    assert scan({"README.md": "PRIVATE_KEY 를 .env 에 넣는다"}) == []


# ---------------------------------------------------------------- 환경변수 점검
def status(rows, name):
    return next(ok for n, ok, _ in rows if n == name)


def test_env_check_passes_for_complete_strong_env():
    rows = preflight.check_env(GOOD_ENV, offline=True)
    assert all(ok for _, ok, _ in rows), [r for r in rows if not r[1]]


@pytest.mark.parametrize("name,value", [("SEPOLIA_RPC_URL", "https://eth-sepolia.g.alchemy.com/v2/<YOUR_KEY>"), ("ETHERSCAN_API_KEY", "<YOUR_ETHERSCAN_KEY>"), ("ETHERSCAN_API_KEY", "")])
def test_env_check_rejects_placeholders(name, value):
    rows = preflight.check_env({**GOOD_ENV, name: value}, offline=True)
    assert status(rows, f"환경변수 {name}") is False


def test_env_check_rejects_weak_secrets_and_bad_keys_and_reuse():
    rows = preflight.check_env({**GOOD_ENV, "ADMIN_API_TOKEN": "change-me", "OWNER_HMAC_SECRET": "short"}, offline=True)
    assert status(rows, "ADMIN_API_TOKEN 강도(공개 배포용)") is False and status(rows, "OWNER_HMAC_SECRET 강도(공개 배포용)") is False
    assert status(preflight.check_env({**GOOD_ENV, "BANK_PRIVATE_KEY": "0x1234"}, offline=True), "환경변수 BANK_PRIVATE_KEY") is False
    reused = {**GOOD_ENV, "HUG_PRIVATE_KEY": GOOD_ENV["BANK_PRIVATE_KEY"]}
    assert status(preflight.check_env(reused, offline=True), "역할 키가 서로 다름") is False


def test_env_check_flags_long_subrogation_grace():
    rows = preflight.check_env({**GOOD_ENV, "SUBROGATION_GRACE_SECONDS": "2592000"}, offline=True)
    assert status(rows, "시나리오 C 라이브 시연 가능(대위변제 유예 ≤ 900초)") is False


def test_placeholder_detection():
    assert all(is_placeholder(v) for v in (None, "", "<KEY>", "change-me", "YOUR_KEY"))
    assert not is_placeholder("sk_live_abcdef123456")


# ---------------------------------------------------------------- 충전 계획
def test_fund_plan_tops_up_only_what_is_needed_and_keeps_deploy_gas():
    bal = {"DEPLOYER": 0.5, "BANK": 0.0, "HUG": 0.03, "TENANT": 0.01}
    need = fund_roles.plan(bal, target=0.02, deployer_reserve=0.08)
    assert need == {"BANK": 0.02, "TENANT": 0.01}  # HUG 는 이미 충분, DEPLOYER 는 대상이 아님


def test_fund_plan_refuses_when_deployer_cannot_cover_and_keep_reserve():
    with pytest.raises(ValueError, match="deployer 잔액 부족"):
        fund_roles.plan({"DEPLOYER": 0.1, "BANK": 0.0, "HUG": 0.0}, target=0.02, deployer_reserve=0.08)


# ---------------------------------------------------------------- 스모크 결과 판정
def run_view(**kw):
    base = {"status": "done", "error": None, "steps": [{"key": "release", "status": "ok"}], "snapshot": {"state": "Closed", "balances": {"escrow": 0}}}
    base.update(kw)
    return base


def test_smoke_accepts_good_run_and_rejects_bad():
    assert smoke_test.check_result(run_view(), "A") == []
    assert smoke_test.check_result(run_view(status="failed", error="x"), "A")
    assert smoke_test.check_result(run_view(snapshot={"state": "Active", "balances": {"escrow": 0}}), "A")  # 잘못된 최종 상태
    assert smoke_test.check_result(run_view(snapshot={"state": "Closed", "balances": {"escrow": 5}}), "A")  # 토큰 잔존
    assert smoke_test.check_result(run_view(steps=[{"key": "x", "status": "failed"}]), "A")


def test_smoke_B_requires_a_blocked_release():
    ok = run_view(snapshot={"state": "Cancelled", "balances": {"escrow": 0}}, steps=[{"key": "release_blocked", "status": "blocked"}])
    assert smoke_test.check_result(ok, "B") == []
    no_block = run_view(snapshot={"state": "Cancelled", "balances": {"escrow": 0}}, steps=[{"key": "release_blocked", "status": "ok"}])
    assert any("차단" in p for p in smoke_test.check_result(no_block, "B"))


# ---------------------------------------------------------------- 프로덕션 env 생성
def test_prod_env_has_strong_fresh_secrets_and_sepolia_timings():
    timing = {"SUBROGATION_GRACE_SECONDS": "60", "SIGN_WINDOW_SECONDS": "3600"}
    a = make_prod_env.build(GOOD_ENV, timing, "https://app.example")
    b = make_prod_env.build(GOOD_ENV, timing, "https://app.example")
    get = lambda t, k: next(line.split("=", 1)[1] for line in t.splitlines() if line.startswith(k + "="))  # noqa: E731
    assert len(get(a, "ADMIN_API_TOKEN")) >= 32 and get(a, "ADMIN_API_TOKEN") != get(b, "ADMIN_API_TOKEN")  # 매번 새로 생성
    assert get(a, "ADMIN_API_TOKEN") != GOOD_ENV["ADMIN_API_TOKEN"]  # .env 의 약한 값을 재사용하지 않는다
    assert get(a, "CHAIN_ID") == "11155111" and get(a, "DEPLOYMENT_NAME") == "sepolia"
    assert get(a, "SUBROGATION_GRACE_SECONDS") == "60" and get(a, "CORS_ORIGINS") == "https://app.example"
    assert get(a, "DATABASE_URL") == "sqlite:////data/safejeonse.db"
    assert get(a, "DEPLOYER_PRIVATE_KEY") == GOOD_ENV["DEPLOYER_PRIVATE_KEY"]


def test_tunnel_url_is_parsed_from_cloudflared_log():
    log = (
        "INF Requesting new quick Tunnel on trycloudflare.com...\n"
        "INF +----------------------------+\n"
        "INF |  https://ordinance-submit-surfaces-slightly.trycloudflare.com  |\n"
    )
    assert start_demo.parse_tunnel_url(log) == "https://ordinance-submit-surfaces-slightly.trycloudflare.com"


def test_tunnel_url_ignores_api_host_and_failures():
    # 발급 실패(429) 로그에는 주소가 없고, 안내문의 api.trycloudflare.com 은 주소로 읽으면 안 된다
    assert start_demo.parse_tunnel_url("quick tunnel provisioning failed with status 429: [10000] Tunnelstore request failed") is None
    assert start_demo.parse_tunnel_url("INF requesting https://api.trycloudflare.com/tunnel") is None
    assert start_demo.parse_tunnel_url("") is None
