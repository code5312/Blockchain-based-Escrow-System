<div align="center">

<img alt="network" src="https://img.shields.io/badge/Network-Sepolia%20testnet-2f6fd0?style=flat-square" />
<img alt="solidity" src="https://img.shields.io/badge/Solidity-0.8.28-1c2a3e?style=flat-square&logo=solidity&logoColor=white" />
<img alt="python" src="https://img.shields.io/badge/FastAPI-Python%203.12+-1c2a3e?style=flat-square&logo=python&logoColor=white" />
<img alt="react" src="https://img.shields.io/badge/React-19-1c2a3e?style=flat-square&logo=react&logoColor=white" />
<img alt="license" src="https://img.shields.io/badge/License-MIT-6b7280?style=flat-square" />

<h2>SafeJeonse: 블록체인 전세 보증금 에스크로</h2>
<p>전세 보증금을 스마트 컨트랙트에 예치하고, 등기·전입·체납·보증 조건이 모두 안전할 때만 임대인에게 지급합니다.</p>

<p><a href="#데모">데모</a> | <a href="#빠른-시작">빠른 시작</a> | <a href="#구조">구조</a> | <a href="#설계-판단">설계 판단</a> | <a href="#배포">배포</a> | <a href="#한계">한계</a></p>

</div>

> [!IMPORTANT]
> **데모, 실제 보증·금융 서비스 아님.** 포트폴리오용 프로젝트이며 테스트넷에서만 동작합니다. 등기소·국세청·주민센터·HUG·은행은 모두 가상(mock) 서비스입니다. 실제 개인정보, 실제 등기 데이터, 실제 자금을 사용하지 않습니다.

---

## 해결하려는 문제

전세사기의 상당수는 **확인한 시점과 돈이 넘어가는 시점이 다르기 때문에** 생깁니다. 임차인이 등기부를 확인한 뒤 잔금일에 임대인이 근저당을 설정하면, 그 근저당이 다음 날 생기는 임차인의 대항력보다 앞섭니다.

SafeJeonse는 `release()` 한 트랜잭션 안에서 아래 조건을 다시 확인한 뒤에만 보증금을 옮깁니다.

| 조건 | 실패 사유 |
|---|---|
| 오라클이 살아 있음 (Heartbeat가 만료되지 않음) | `oracle stale` |
| 권리관계 해시가 계약 시점과 같음 | `rights changed` |
| 임대인의 국세 체납이 없음 | `tax arrears` |
| 반환보증이 승인됨 | `no guarantee` |
| 대항력이 발생함 | `not opposable` |

---

## 데모

**https://blockchain-based-escrow-system-zn8y.vercel.app**

> [!NOTE]
> 비용 없이 운영하기 위해 백엔드를 개인 PC와 Cloudflare 임시 터널로 띄웁니다. 백엔드가 꺼져 있으면 화면은 열리지만 데이터가 보이지 않습니다. 시나리오 실행에는 운영자의 관리자 토큰이 필요합니다.

<img src="docs/assets/escrow-list.png" width="720" alt="Sepolia에서 실행한 에스크로가 종료 상태로 표시된 계약 목록 화면" />

### 시나리오

| 시나리오 | 흐름 | 최종 상태 | 확인한 환경 |
|---|---|---|---|
| A. 정상 거래 | 서명, 예치, 보증 승인, 대항력, 지급, 반환 | `Closed` | 로컬, Sepolia |
| B. 잔금일 근저당 설정 | 권리 변동 후 지급 시도가 차단되고 임차인에게 환불 | `Cancelled` | 로컬, Sepolia |
| C. 만기 미반환 | 유예 경과 후 HUG가 임차인에게 대위변제 | `Subrogated` | 로컬, Sepolia |

Sepolia에서 걸린 시간은 시나리오 A가 304초, B가 271초, C가 383초였습니다. 시나리오 C의 대위변제 유예는 데모용으로 60초입니다.

---

## 빠른 시작

내 PC의 로컬 체인에서 전체를 실행합니다. 테스트 ETH나 외부 계정이 필요 없습니다. Git, Python, Docker가 필요합니다.

```bash
# 1) 서브모듈까지 내려받기
git clone --recurse-submodules https://github.com/code5312/Blockchain-based-Escrow-System-for-Jeonse-Deposits.git
cd Blockchain-based-Escrow-System-for-Jeonse-Deposits

# 2) 파이썬 환경
python -m venv .venv
# Windows: .venv\Scripts\activate   /   macOS, Linux: source .venv/bin/activate
pip install -r backend/requirements-dev.txt

# 3) 로컬 전용 데모 키를 만들어 .env 생성
python backend/scripts/gen_demo_keys.py

# 4) 로컬 체인, 컨트랙트 배포, 백엔드, 프론트엔드 실행
docker compose up --build
```

| 주소 | 내용 |
|---|---|
| http://localhost:5173 | 웹 화면 |
| http://localhost:8000/docs | API 문서 |

화면에서 관리자 토큰을 물으면 `.env`의 `ADMIN_API_TOKEN` 값을 입력합니다. 종료는 `docker compose down`입니다.

<details>
<summary><strong>Docker 없이 실행 (Foundry, Node.js 필요)</strong></summary>

```bash
# 터미널 1: anvil 실행과 컨트랙트 배포
python backend/scripts/dev_local.py

# 터미널 2: 백엔드
cd backend
uvicorn app.main:app --port 8000

# 터미널 3: 프론트엔드
cd frontend
cp .env.example .env
npm ci
npm run dev
```

</details>

### 테스트

```bash
# 1) 컨트랙트 (104개)
cd contracts && forge test && cd ..
# 2) 백엔드 (106개, anvil과 forge 필요)
python -m pytest backend/tests
# 3) 프론트엔드 (14개)
cd frontend && npm test
```

---

## 구조

```mermaid
flowchart LR
  U[웹 화면<br/>React, wagmi] --> API[백엔드 API<br/>FastAPI]
  M[가상 기관 5곳] --> AD[오라클 어댑터<br/>EIP-712 서명]
  AD --> REG[PropertyRegistry]
  API --> M
  API --> FAC[EscrowFactory]
  FAC --> ESC[JeonseEscrow<br/>계약마다 1개]
  ESC --> REG
  ESC --> TOK[KRWDepositToken]
  IDX[이벤트 인덱서] --> API
```

| 컨트랙트 | 역할 |
|---|---|
| `PropertyRegistry` | 매물의 권리관계 해시, 체납 여부, 오라클 Heartbeat 기록 |
| `EscrowFactory` | 등록 중개사만 에스크로 생성. 앱은 Factory가 만든 에스크로만 신뢰 |
| `JeonseEscrow` | 계약 한 건의 상태 머신과 자금 이동 |
| `KRWDepositToken` | 원화 예금토큰 모사 (1토큰 = 1원, 발행과 소각은 은행만) |

### 상태 전이

```mermaid
stateDiagram-v2
  [*] --> Created
  Created --> Funded : 전액 예치
  Funded --> Active : release
  Active --> Closed : 반환과 퇴거 확인
  Active --> Subrogated : 만기 미반환
  Created --> Expired : 기한 내 미서명
  Created --> Cancelled : 환불 또는 해제
  Funded --> Cancelled : 환불
```

### 디렉터리

```text
.
├─ contracts/
│  ├─ src/                 # 컨트랙트 4개
│  ├─ script/Deploy.s.sol  # 배포 스크립트 (메인넷 거부)
│  └─ test/                # 시나리오, 권한, 재진입, 퍼즈, 불변식 테스트
├─ backend/
│  ├─ app/mock/            # 가상 기관: 등기소, 국세청, 주민센터, HUG, 은행
│  ├─ app/oracle/          # 오라클 어댑터와 Heartbeat
│  ├─ app/indexer/         # 이벤트 인덱서와 타임라인
│  ├─ app/demo/            # 시나리오 A, B, C 실행기
│  ├─ app/verify.py        # 공개 검증 API
│  └─ tests/
├─ frontend/src/           # 화면 (React, TypeScript)
├─ deploy/                 # 점검, 배포, 스모크 테스트 도구
├─ deployments/            # 배포된 컨트랙트 주소
└─ docs/                   # 설계서, 변경 기록, 보안 분석, 가스 보고서
```

---

## 설계 판단

### 블록체인이 필요한가 (Decision Tree 요약)

[설계서](docs/SafeJeonse_설계_제출본.md) 3장은 Wüst & Gervais(2017)의 질문 6개에 스마트 컨트랙트 필요 여부를 묻는 Q7을 더해 판단합니다.

| 질문 | 답 | 근거 |
|---|---|---|
| Q1. 상태를 저장해야 하는가 | 예 | 계약, 권리 변동, 보증금 상태를 계약 기간 내내 보관 |
| Q2. 쓰기 주체가 여럿인가 | 예 | 등기소, 주민센터, 국세청, 보증기관, 은행, 당사자 |
| Q3. 모두가 믿는 제3자가 있는가 | 아니오 | 모든 조건을 확인하고 자금까지 통제하는 단일 기관이 없음 |
| Q4. 쓰기 주체가 모두 알려져 있는가 | 예 | 기관, 등록 중개사, 본인 인증된 당사자 |
| Q5. 쓰기 주체가 서로 신뢰하는가 | 아니오 | 임대인과 임차인의 이해가 충돌 |
| Q6. 공개 검증이 필요한가 | 예 | 임차인과 다음 임차인이 직접 검증 |
| Q7. 조건부 자금 이전을 자동 집행해야 하는가 | 예 | 조건 충족 시 지급, 미반환 시 대위변제 |

설계서의 결론은 퍼블릭 허가형 블록체인과 스마트 컨트랙트입니다. 이 데모는 공개 접근을 위해 Sepolia 테스트넷을 쓰고, "허가"는 고정된 오라클 주소로 흉내 냅니다.

### 구현에서 중요한 선택

| 선택 | 이유 |
|---|---|
| 조건 확인과 지급을 한 트랜잭션에서 실행 | 확인한 뒤 돈이 나가기 전에 권리가 바뀌는 틈을 없앰 |
| 오라클이 멈추면 지급 중단 | 오래된 정보로 지급하지 않음 (fail-safe) |
| 상태 변경 후 마지막에 토큰 전송 | 재진입 공격 방지. 악성 토큰으로 테스트 |
| 오라클 기록에 EIP-712 서명 | 누가 기록했는지 체인에서 검증 가능 |
| 개인정보는 체인 밖에, 체인에는 해시만 | 공개 원장에 개인정보를 남기지 않음 |
| 브라우저에서 권리 해시를 직접 계산 | 서버를 믿지 않고 검증. Solidity, Python, TypeScript가 같은 값을 내는지 테스트 |
| 지급 전 단계에 시간 만료 환불 추가 | 원래 설계에서는 조건이 영영 충족되지 않으면 보증금이 묶임 |

설계서와 달라진 부분은 모두 이유와 함께 [docs/CHANGES.md](docs/CHANGES.md)에 기록했습니다.

---

## 배포

### Sepolia 컨트랙트 주소

세 컨트랙트 모두 Etherscan에서 소스가 검증되었습니다.

| 컨트랙트 | 주소 |
|---|---|
| `KRWDepositToken` | [`0x7Ac869e82a8CA8d5D4Aaa45d892B05FD60DD8741`](https://sepolia.etherscan.io/address/0x7Ac869e82a8CA8d5D4Aaa45d892B05FD60DD8741#code) |
| `PropertyRegistry` | [`0xedE952B967b91794AEb540ac449b8E9BB1B021de`](https://sepolia.etherscan.io/address/0xedE952B967b91794AEb540ac449b8E9BB1B021de#code) |
| `EscrowFactory` | [`0x053064D6fc439c704d795020d57E78eD44aD7734`](https://sepolia.etherscan.io/address/0x053064D6fc439c704d795020d57E78eD44aD7734#code) |

데모용 시간 설정은 설계서 기본값보다 짧습니다.

| 항목 | 설계서 | Sepolia 데모 |
|---|---|---|
| 서명 기한 | 7일 | 1시간 |
| 환불 유예 | 7일 | 1시간 |
| 대위변제 유예 | 30일 | 60초 |
| Heartbeat 만료 | 10분 | 10분 |

### 직접 배포하기

Alchemy 등의 Sepolia RPC URL, Etherscan API 키, 테스트 ETH(0.05 ETH로 충분했음)가 필요합니다.

```bash
# 1) 데모 전용 키 생성. 출력된 DEPLOYER 주소에 파우셋으로 테스트 ETH 받기
python backend/scripts/gen_demo_keys.py
# 2) .env 에 SEPOLIA_RPC_URL, ETHERSCAN_API_KEY 입력
#    deploy/sepolia.env.example 의 타이밍 4줄 복사
# 3) 역할 지갑에 가스 분배
python deploy/fund_roles.py --yes
# 4) 강한 비밀값을 가진 .env.production 생성
python deploy/make_prod_env.py
# 5) 점검 후 배포와 Etherscan 검증
python deploy/preflight.py --env-file .env.production --run-tests
python deploy/deploy_sepolia.py --env-file .env.production --yes
```

### 백엔드와 프론트엔드 연결

```bash
# 내 PC에서 백엔드를 Sepolia에 연결하고 임시 공개 주소까지 만든다 (종료: Ctrl+C)
python deploy/start_demo.py --cors https://<앱이름>.vercel.app
```

백엔드 시작 실패 시 재시도, 터널 발급 제한(429) 시 재시도, 새 주소의 접속 확인을 자동으로 처리합니다. 각각 따로 실행하려면 `deploy/run_hybrid.py`와 `cloudflared tunnel --url http://127.0.0.1:8000`을 씁니다.

Vercel에서 저장소를 가져온 뒤 Root Directory를 `frontend`로 지정하고 환경변수를 넣습니다.

| 환경변수 | 값 |
|---|---|
| `VITE_API_URL` | 터널이 출력한 주소 |
| `VITE_CHAIN_ID` | `11155111` |

> [!WARNING]
> `VITE_`로 시작하는 값은 브라우저에 공개됩니다. API 키가 든 RPC URL이나 개인키를 넣지 마세요. 개인키는 `.env`와 `.env.production`에만 두고 커밋하지 않습니다.

상시 호스팅(Fly.io) 방법과 비용 비교는 [deploy/README.md](deploy/README.md)에 있습니다.

### 도구 옵션

| 스크립트 | 옵션 | 설명 |
|---|---|---|
| `deploy/preflight.py` | `--offline`, `--run-tests`, `--env-file` | 배포 전 점검 |
| `deploy/fund_roles.py` | `--target`, `--yes` | 역할 지갑 충전. `--yes`가 없으면 계획만 출력 |
| `deploy/deploy_sepolia.py` | `--yes`, `--rehearsal`, `--no-verify`, `--env-file` | 배포와 소스 검증 |
| `deploy/make_prod_env.py` | `--cors`, `--force` | `.env.production` 생성 |
| `deploy/run_hybrid.py` | `--cors`, `--port` | 로컬 백엔드를 Sepolia에 연결 |
| `deploy/start_demo.py` | `--cors`, `--port` | 백엔드와 터널을 한 번에 실행 |
| `deploy/smoke_test.py` | `--api`, `--scenario`, `--timeout` | 배포된 API로 시나리오 실행. 토큰은 `SMOKE_ADMIN_TOKEN` 환경변수 |

---

## API

쓰기 요청은 `X-Admin-Token` 헤더가 필요하고 조회는 공개입니다. 전체 목록은 `/docs`에서 볼 수 있습니다.

| 메서드 | 경로 | 설명 |
|---|---|---|
| GET | `/api/escrows` | 에스크로 목록 |
| GET | `/api/escrows/{address}/timeline` | 계약의 이벤트 이력과 기록 주체 |
| GET | `/api/users/{address}/notifications` | 당사자 알림 |
| POST | `/api/verify/rights` | 열람본의 권리 해시를 체인 값과 대조 |
| GET | `/api/oracle/status` | 오라클 상태 |
| POST | `/api/demo/runs` | 시나리오 실행 (토큰 필요) |
| POST | `/mock/registry/properties/{registry_no}/encumbrances` | 가상 등기소에 근저당 등 설정 (토큰 필요) |

---

## 보안

외부 감사를 받지 않았습니다. 확인한 범위는 다음과 같으며 자세한 내용은 [docs/SECURITY_ANALYSIS.md](docs/SECURITY_ANALYSIS.md)에 있습니다.

- Slither 0.11.6 탐지 0건 (`timestamp`, `unused-return` 탐지기는 근거를 남기고 제외)
- 권한, 재진입, 퍼즈, 불변식 테스트
- 일부러 버그를 넣어 테스트가 실패하는지 확인하는 변이 검증
- RPC URL의 API 키는 예외 메시지와 로그에서 제거
- 배포 도구는 메인넷(chainId 1)을 거부

---

## 데모 영상 녹화 방법

임시 터널은 항상 켜져 있지 않으므로, 포트폴리오에는 녹화본을 함께 두는 것이 좋습니다.

1. `docker compose up`으로 로컬 데모를 실행합니다. 블록이 즉시 만들어져 Sepolia보다 녹화하기 쉽습니다.
2. 시나리오 데모 화면에서 시나리오 B를 단계 실행(step) 방식으로 준비합니다.
3. 화면 녹화 도구를 켭니다. Windows는 Xbox Game Bar(`Win + Alt + R`), GIF는 ScreenToGif를 쓸 수 있습니다.
4. 다음 장면이 보이도록 녹화합니다: 예치 완료, 잔금일 근저당 설정, 지급 시도 차단(`rights changed`), 임차인 환불.
5. 파일을 `docs/assets/`에 넣고 README의 데모 절에 연결합니다.

> [!TIP]
> 관리자 토큰 입력 장면은 녹화에서 빼세요.

---

## 한계

- **오라클을 신뢰해야 합니다.** 오라클이 멈추면 지급을 막지만, 잘못된 기록이나 키 탈취는 막지 못합니다.
- **임대인 지갑과 실제 소유자의 연결은 체인에서 확인하지 않습니다.** 본인 인증은 체인 밖의 절차에 맡깁니다.
- **좋은 권리 변동도 환불로 이어집니다.** 근저당 말소처럼 임차인에게 유리한 변경도 해시가 달라집니다.
- **거버넌스를 구현하지 않았습니다.** 설계서의 다중서명, 타임락, 긴급 정지가 없고 관리 권한은 단일 지갑입니다.
- **서버가 모든 역할의 데모 키를 보관합니다.** 실제 서비스에서는 각 당사자가 자기 키를 가져야 합니다.
- **브라우저 지갑 서명 버튼은 실제 지갑으로 확인하지 않았습니다.** 타입 검사만 통과한 상태입니다.
- **쓰기 API에 속도 제한이 없습니다.** 관리자 토큰 하나로만 보호합니다.
- **법적 효력은 다루지 않습니다.** 예금토큰의 법적 지위와 스마트 컨트랙트 집행의 효력은 제도가 필요합니다.

---

## 문제 해결

<details>
<summary><strong>자주 만나는 문제</strong></summary>

| 증상 | 원인과 해결 |
|---|---|
| 점검에서 `chainId=1` | RPC URL이 메인넷입니다. `eth-sepolia` 주소로 바꿉니다 |
| 배포 시 `invalid API key` | Etherscan API 키를 다시 확인합니다 |
| 백엔드가 `WinError 10014`로 시작하지 못함 | Windows 소켓의 간헐적 오류입니다. `start_demo.py`가 자동으로 재시도합니다 |
| 화면은 뜨는데 데이터가 없음 | 백엔드나 터널이 꺼졌거나, 터널 주소가 바뀌었습니다. `VITE_API_URL`을 갱신해 재배포하고 `--cors`에 Vercel 주소를 넣습니다 |
| `release()`가 `oracle stale`로 실패 | 백엔드가 꺼져 Heartbeat가 만료되었습니다. 백엔드를 켜고 첫 신호를 기다립니다 |
| 컨트랙트 의존성을 찾지 못함 | `git submodule update --init --recursive` |

</details>

---

## 라이선스

[MIT License](LICENSE)
