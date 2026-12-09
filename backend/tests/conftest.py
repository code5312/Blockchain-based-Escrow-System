"""통합 테스트 환경: 실제 anvil 체인을 띄우고 forge script 로 컨트랙트를 배포한다.

anvil/forge 는 ~/.foundry/bin 또는 PATH 에서 찾는다. 없으면 통합 테스트는 skip 된다.
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import time
from pathlib import Path

import pytest
from eth_account import Account

ROOT = Path(__file__).resolve().parents[2]
ROLES = ["DEPLOYER", "ADMIN", "BANK", "HUG", "REGISTRY_ORACLE", "TAX_ORACLE", "CIVIL_ORACLE", "BROKER", "LANDLORD", "TENANT"]


def _bin(name: str) -> str | None:
    p = shutil.which(name)
    if p:
        return p
    cand = Path.home() / ".foundry" / "bin" / (name + (".exe" if os.name == "nt" else ""))
    return str(cand) if cand.exists() else None


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="session")
def anvil_env(tmp_path_factory):
    anvil, forge = _bin("anvil"), _bin("forge")
    if not anvil or not forge:
        pytest.skip("anvil/forge 가 없어 통합 테스트를 건너뜁니다")
    port = _free_port()
    proc = subprocess.Popen([anvil, "--port", str(port), "--silent"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    rpc = f"http://127.0.0.1:{port}"
    from web3 import Web3

    w3 = Web3(Web3.HTTPProvider(rpc))
    # 메모리 압박이 있는 환경에서는 anvil 기동이 느릴 수 있어 넉넉히(60초) 기다린다. 죽었는지 느린 것인지 구분해 알려 준다.
    for _ in range(600):
        if proc.poll() is not None:
            pytest.fail(f"anvil 이 즉시 종료되었습니다(종료 코드 {proc.returncode})")
        try:
            if w3.is_connected():
                break
        except Exception:  # noqa: BLE001
            pass
        time.sleep(0.1)
    else:
        proc.kill()
        pytest.fail("anvil 이 60초 안에 시작되지 않았습니다(시스템 메모리/CPU 부족 가능성)")

    keys = {}
    for r in ROLES:
        acct = Account.create()
        keys[r] = "0x" + acct.key.hex().removeprefix("0x")
        w3.provider.make_request("anvil_setBalance", [acct.address, hex(10_000 * 10**18)])

    name = f"pytest{port}"
    env = {**os.environ, "DEPLOYMENT_NAME": name, "RPC_URL": rpc}
    env.update({f"{r}_PRIVATE_KEY": k for r, k in keys.items()})
    res = subprocess.run(
        [forge, "script", "script/Deploy.s.sol", "--rpc-url", rpc, "--broadcast", "--slow"],
        cwd=ROOT / "contracts", env=env, capture_output=True, text=True, timeout=300,
    )
    if res.returncode != 0:
        proc.kill()
        pytest.fail("배포 실패:\n" + res.stdout[-1500:] + res.stderr[-1500:])

    dep_file = ROOT / "deployments" / f"{name}.json"
    yield {"rpc": rpc, "name": name, "keys": keys, "deployment": json.loads(dep_file.read_text(encoding="utf-8")), "w3": w3}
    proc.kill()
    dep_file.unlink(missing_ok=True)


@pytest.fixture(scope="session")
def app_env(anvil_env, tmp_path_factory):
    """앱 설정을 anvil 에 맞추고 SQLite DB 를 준비한다(세션당 1회). 어댑터 백그라운드 루프는 끄고 테스트가 직접 구동한다."""
    saved = dict(os.environ)
    for r, k in anvil_env["keys"].items():
        os.environ[f"{r}_PRIVATE_KEY"] = k
    os.environ.update({
        "RPC_URL": anvil_env["rpc"],
        "DEPLOYMENT_NAME": anvil_env["name"],
        "DATABASE_URL": f"sqlite:///{tmp_path_factory.mktemp('db') / 'test.db'}",
        "ADAPTER_ENABLED": "false",
        "INDEXER_ENABLED": "false",
        "ADMIN_API_TOKEN": "test-token",
        "OWNER_HMAC_SECRET": "test-secret",
        "OPPOSABILITY_MODE": "demo",
        "DEMO_OPPOSABILITY_DELAY_SECONDS": "1",
    })
    from app import chain as chain_mod
    from app import config, db

    config.get_settings.cache_clear()
    chain_mod.reset_chain()
    db.init_db()
    yield anvil_env
    config.get_settings.cache_clear()
    chain_mod.reset_chain()
    os.environ.clear()
    os.environ.update(saved)


@pytest.fixture(scope="session")
def http(app_env):
    """TestClient 는 열 때마다 asyncio 이벤트 루프를 만든다. Windows 에서 루프 생성(socketpair)이 간헐적으로 실패하므로
    세션당 하나만 열어 재사용한다."""
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:
        yield c
