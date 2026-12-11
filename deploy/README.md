# 배포 런북 (Sepolia 테스트넷 데모)

> 데모 전용입니다. **메인넷 배포 명령은 없습니다.** `Deploy.s.sol`과 모든 배포 도구는 chainId 1을 거부합니다.
> 실제 트랜잭션을 보내는 도구는 모두 `--yes` 없이는 점검/드라이런만 합니다.

## 0. 준비물 (사람이 해야 하는 것)

| 항목 | 방법 | 비고 |
|---|---|---|
| Sepolia ETH | `python backend/scripts/gen_demo_keys.py`가 출력한 **DEPLOYER 주소 한 곳**에 파우셋으로 받는다 | 메인넷 자금·개인 지갑 키 금지. 0.05 ETH면 충분(아래 표) |
| RPC URL | Alchemy 또는 Infura 무료 키 → `.env`의 `SEPOLIA_RPC_URL`, `RPC_URL` | 키가 들어 있으므로 인자·로그에 노출하지 않는다 |
| Etherscan API 키 | Etherscan 무료 계정 → `.env`의 `ETHERSCAN_API_KEY` | 소스 검증용 |
| 타이밍 | `deploy/sepolia.env.example`의 4줄을 `.env`에 복사 | 설계서 기본값과 다름(CHANGES C7) |

필요 ETH 추정: 배포 가스 약 6.9M(리허설 실측 6,896,168) × Sepolia 가스 가격(preflight가 조회). 시나리오 1회는 트랜잭션 약 20개. 정확한 가스 가격은 실행 시점에 달라지므로 `preflight.py`가 지갑별 잔액을 점검한다.

## 1. 배포 전 체크리스트

```bash
python deploy/preflight.py --run-tests        # 저장소·환경변수·slither·테스트·네트워크(Sepolia 잔액) 점검
```
통과 기준: 모든 항목 PASS. 값(키·토큰)은 출력하지 않는다.

## 2. 지갑 충전 (선택, 드라이런 → 실행)

```bash
python deploy/fund_roles.py                   # 드라이런: 누구에게 얼마를 보낼지만 출력
python deploy/fund_roles.py --yes             # DEPLOYER → 각 역할(기본 0.003 ETH). 배포 가스는 DEPLOYER 에 남겨 둔다
```

## 3. 컨트랙트 배포 + Etherscan 검증

```bash
# 먼저 .env.production 을 만든다: python deploy/make_prod_env.py
python deploy/deploy_sepolia.py --env-file .env.production               # 점검만
python deploy/deploy_sepolia.py --env-file .env.production --yes         # 배포 + 검증 + deployments/sepolia.json 기록(주소에 코드가 있는지 확인)
git add deployments/sepolia.json && git commit -m "feat: add Sepolia deployment addresses"
```
`--rehearsal http://127.0.0.1:8545`로 로컬 anvil 에 같은 파이프라인을 미리 돌려 볼 수 있다.

## 4. 백엔드 (Fly.io 추천) 

```bash
python deploy/make_prod_env.py --cors https://<your-app>.vercel.app   # .env.production 생성(강한 토큰 새로 발급, 값 출력 안 함)
fly launch --no-deploy --copy-config          # fly.toml 의 app 이름은 전역에서 유일해야 한다
fly volumes create safejeonse_data --size 1 --region nrt
fly secrets import < .env.production          # 개인키·RPC·토큰은 시크릿 저장소에만
fly deploy                                    # 반드시 deployments/sepolia.json 을 커밋한 뒤(이미지에 포함됨)
```

### 호스팅 비교 (2026-12 웹 검색 기준 — 요금은 바뀌므로 결제 전에 공식 페이지 확인)

| | Fly.io | Railway |
|---|---|---|
| 요금 | shared-cpu-1x 256MB 약 $2.19/월, 512MB 약 $3.69/월(상시 가동) + 볼륨 약 $0.15/GB/월. 신규 무료 티어 없음 | Hobby $5/월(사용량 $5 포함, 초과분 과금), 사용량 요율 vCPU 약 $20, RAM 약 $10/GB·월 |
| 설정 | CLI 중심, 설정 파일(`fly.toml`)과 `secrets import`로 재현 가능 | GitHub 연결·대시보드 중심(쉬움), 시크릿은 대시보드/CLI |
| 이 프로젝트 적합도 | 상시 단일 머신 + 볼륨(SQLite) 구성이 단순. 카드 등록 필요 | 설정이 가장 쉬움. 상시 서비스는 월 최소 $5 |
| 주의 | 볼륨은 한 머신에만 붙음 → 머신 1대 고정 | 볼륨 용량·요율 확인 필요 |

**추천: Fly.io** — 상시 가동 단일 인스턴스에 가장 저렴하고 설정을 코드로 남길 수 있다. 대시보드로 빠르게 끝내고 싶다면 Railway.
**공통 제약**: 어댑터가 5분마다 Heartbeat를 보내므로 서비스가 멈추면 오라클이 정지로 판단되어 `release()`가 막힌다(fail-safe). 절전/자동 정지를 켜지 말 것.

## 5. 프론트엔드 (Vercel)

1. Vercel 에 저장소를 연결하고 Root Directory 를 `frontend`로 지정한다.
2. 환경변수(전부 공개되는 빌드 변수, **비밀 금지**): `VITE_API_URL=https://<backend>.fly.dev`, `VITE_CHAIN_ID=11155111`, `VITE_RPC_URL`은 비워 둔다(키가 든 RPC URL을 넣으면 번들에 노출된다).
3. Hobby 플랜은 비상업·개인용이다.

## 6. 배포 후 스모크 테스트

```bash
SMOKE_ADMIN_TOKEN=<.env.production 의 ADMIN_API_TOKEN> python deploy/smoke_test.py --api https://<backend>.fly.dev --scenario A
```
시나리오 A를 실제 Sepolia 에서 끝까지 실행하고 최종 상태 `Closed`, 에스크로 잔액 0 을 검증한다. 트랜잭션 약 20개, Sepolia 블록 시간 때문에 수 분 걸린다.

## 시크릿·환경변수 목록 (이름만)

| 위치 | 변수 |
|---|---|
| 백엔드 시크릿 | `SEPOLIA_RPC_URL`, `RPC_URL`, `DEPLOYER/ADMIN/BANK/HUG/REGISTRY_ORACLE/TAX_ORACLE/CIVIL_ORACLE/BROKER/LANDLORD/TENANT_PRIVATE_KEY`, `ADMIN_API_TOKEN`, `OWNER_HMAC_SECRET` |
| 백엔드 일반 | `DEPLOYMENT_NAME=sepolia`, `DATABASE_URL`, `CONFIRMATIONS=2`, `LOG_BLOCK_RANGE`, `ADAPTER_ENABLED`, `INDEXER_ENABLED`, `HEARTBEAT_INTERVAL_SECONDS`, `ORACLE_SUBMIT_MODE`, `OPPOSABILITY_MODE`, `DEMO_OPPOSABILITY_DELAY_SECONDS`, `CORS_ORIGINS` |
| 배포 도구만(로컬) | `ETHERSCAN_API_KEY`, 컨트랙트 타이밍 4개 |
| 프론트엔드(공개) | `VITE_API_URL`, `VITE_CHAIN_ID`, `VITE_RPC_URL` |

## 철거

`fly apps destroy <app>`, Vercel 프로젝트 삭제, 서버가 보관하던 Sepolia 전용 키는 폐기(테스트넷 자금만 있었는지 확인). 컨트랙트는 업그레이드·삭제가 없으므로 체인에 남는다.
