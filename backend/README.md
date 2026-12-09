# SafeJeonse 백엔드 (데모)

목(mock) 기관 서비스 5개(등기소·국세청·주민센터·HUG·은행), 오라클 어댑터, 공개 검증 API. **데모 전용이며 실제 보증·금융 서비스가 아니다.**

```bash
python -m venv .venv && .venv/Scripts/pip install -r backend/requirements-dev.txt   # Windows
python backend/scripts/dev_local.py        # anvil + 데모 키(.env) + 배포 (터미널 1)
cd backend && uvicorn app.main:app --port 8000   # (터미널 2)  http://localhost:8000/docs
python -m pytest backend/tests             # 통합 테스트(anvil/forge 필요)
```

ABI 갱신: `forge build` 후 `python backend/scripts/export_abi.py`.
