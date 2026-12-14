# 설계서 대비 변경 기록 (CHANGES)

원본 설계서(`SafeJeonse_설계_제출본.md`)와 컨트랙트 초안(`SafeJeonse.sol`)은 수정하지 않고 그대로 보존한다.
구현이 원본과 달라진 부분은 모두 이 문서에 **이유와 함께** 기록한다. "결정"은 사용자가 구현 전에 선택한 항목이다.

## 1. 컨트랙트

| # | 원본(위치) | 구현 | 이유 | 결정 |
|---|---|---|---|---|
| C1 | `pragma ^0.8.20`, 단일 파일 | `^0.8.24`, 파일 4개로 분리(`PropertyRegistry`, `EscrowFactory`, `JeonseEscrow`, `KRWDepositToken`). 컴파일러는 0.8.28 고정 | OpenZeppelin 5.x의 `EIP712`가 0.8.24 이상 요구 | |
| C2 | 자체 최소 `IERC20` 인터페이스 | OpenZeppelin `IERC20` | 검증된 표준 인터페이스 사용 | |
| C3 | KRWDepositToken은 클래스 다이어그램에만 존재(8.6 코드에 없음) | OZ `ERC20` 기반, `decimals() = 0`(1토큰 = 1원), `mint`/`burn`은 은행만. `burn`은 자기 잔액이 아니면 보유자의 allowance 필요 | 은행이 임의 주소의 토큰을 몰수할 수 없도록 함. 설계서에 명시 없음 | |
| C4 | 8.5 "EIP-712 서명" — 코드에는 `msg.sender` 확인뿐 | `registerPropertyBySig`, `updateRightsBySig`, `setTaxArrearsBySig` 추가. 누구나 제출할 수 있고 서명자가 곧 기록 주체. 기존 직접 호출 함수도 유지 | 8.5의 서명·단조 증가 요구를 온체인에서 검증 가능하게 함 | 결정 |
| C5 | 8.5 "receiptNo(등기)·nonce(그 외)가 단조 증가" — 국세청 nonce 없음 | `setTaxArrearsBySig`에 전역 `lastTaxNonce`(엄격 증가) | 서명 메시지 재전송·순서 역전 방지 | 결정(C4와 함께) |
| C6 | `heartbeat()` 직접 호출 | 서명 대리 제출 **불허** | 오래된 서명 신호를 재생(replay)해 오라클 생존을 위장할 수 없어야 함 | |
| C7 | 시간 상수 하드코딩(서명 7일, 환불 유예 7일, 대위변제 30일, Heartbeat 10분) | 생성자 파라미터. Registry: `heartbeatTtl`. Factory/Escrow: `EscrowTiming{signWindow, refundGrace, subrogationGrace}`. **기본값은 설계서와 동일**, 테스트는 기본값으로 검증 | Sepolia에서는 시간을 돌릴 수 없어 시나리오 C(만기+30일)와 `expire()`를 라이브 시연할 수 없음 | 결정 |
| C8 | `createEscrow` 시그니처 | 동일(7개 인자). 타이밍은 Factory가 보관해 에스크로에 전달 | 시그니처 호환 유지 | |
| C9 | `isFresh()`는 `block.timestamp - lastBeat`만 비교 | 한 번도 신호가 없으면(0) 명시적으로 false | 센티널 의도를 코드에 드러냄(기능 동일) | |
| C10 | `setEligibility`는 매물 존재 검사 없음. `registerProperty`가 `eligible`을 false로 덮어씀 | `setEligibility`는 등록된 매물에만 가능, 이벤트 `EligibilitySet` 추가 | HUG가 먼저 설정하면 등록 시 지워지는 순서 의존 버그 | 결정(보완) |
| C11 | `Funded` 상태에는 시간 만료 환불이 없음(`NotFunded`는 `Created`만) → 보증 미승인·대항력 미기록·오라클 영구 정지 시 **임차인 자금이 영구 동결** | `balanceDate + refundGrace` 초과 시 Funded에서도 환불(`RefundReason.ReleaseTimeout`) | 설계서 6.3 "미예치/미충족 시 환불" 취지 확장. 동결 방지 | 결정(보완) |
| C12 | 체납은 `release` 차단 사유일 뿐 환불 사유가 아님 → 체납 발생 후 영구 동결 가능 | `RefundReason.TaxArrears` 추가. 사유 우선순위: 권리 변동 > 보증 거절 > 체납 > 시간 만료 | C11과 같은 동결 방지 | 결정(보완) |
| C13 | `approveGuarantee`/`rejectGuarantee`는 상태 제한이 없고 둘 다 true 가능 | `Created`/`Funded`에서만, 한 번 결정하면 번복 불가, 상호 배타(`"decided"`) | 종료 상태에서의 무의미한 기록과 모순 상태 방지 | 결정(보완) |
| C14 | `confirmOpposability`는 시각 검증 없음 | `effectiveAt != 0` 요구. 지급 전(Created/Funded)에는 정정(덮어쓰기) 가능 | 9장 "오라클 오기록은 지급 전이면 정정 트랜잭션" 반영 | 결정(보완) |
| C15 | 생성자 검증 없음 | 주소 비영, `landlord != tenant`, `deposit > 0`, `balanceDate < endDate`, 타이밍 > 0, 대상 매물이 등록·보증가능 | 잘못된 입력으로 만든 에스크로 방지 | 결정(보완) |
| C16 | `depositFunds(0)` 허용 | `"zero amount"` 거부 | 의미 없는 이벤트 방지 | 결정(보완) |
| C17 | `expire()`, `rejectGuarantee()`, `setEligibility()`에 이벤트 없음 → 인덱서가 전이를 볼 수 없음 | `Expired`, `GuaranteeRejected`, `EligibilitySet` 추가. `BrokerSet`(Factory)도 추가 | 8.4가 "상태가 바뀔 때마다 로그"를 요구 | 결정(보완) |
| C18 | `transferFrom(tenant/landlord/hug, …)` | `transferFrom(msg.sender, …)` | 동작 동일(`only(...)` modifier가 보장). slither `arbitrary-send-erc20` 해소 및 의도 명시 | |
| C19 | `refund()` 내부에서 사유를 지역 변수에 대입 | `_refundReason()` 내부 함수(모든 경로가 명시적 return/revert) | enum 기본값(0 = `RightsChanged`) 오용 방지 | |
| C20 | `refund()`는 금액이 0이어도 `transfer` 호출 | 금액이 0이면 전송 생략 | 0 전송을 거부하는 토큰과의 호환 | |
| C21 | `landlord`, `deposit`, `endDate`는 `immutable` | 확장 함수(승계·갱신·합의 해지)를 위해 일반 storage로 변경 | 9장 확장 구현에 필수 | 결정(확장) |

### 확장 함수 (설계서 9장 "확장") — 해석과 가정

설계서는 이름과 한 줄 설명만 있어 아래처럼 구체화했다. 모두 같은 패턴(상태 먼저 변경 → 이벤트 → 마지막에 전송)을 따른다.

| 함수 | 구현한 해석 | 가정·한계 |
|---|---|---|
| `cancelByTenant()` | 양측 서명 후, **잔금일 이전**(`Created`)에 임차인이 해제. 예치된 계약금이 임대인에게 간다 | "이행 착수 전" = 잔금일 이전으로 해석 |
| `cancelByLandlord()` | 같은 조건에서 임대인이 해제. 임대인이 **같은 금액을 추가로 내고**(allowance 필요) 임차인이 계약금의 2배를 받는다. 한 트랜잭션에서 원자적으로 처리 | 설계서의 "임대인이 같은 금액을 예치하면 배액 지급"을 두 단계가 아닌 원자 호출로 구현 |
| `assumeLease()` | 등기소 오라클이 `proposeLandlordChange(newLandlord)`로 소유권 이전을 확인·지정하고, 새 소유자가 `assumeLease()`로 서명해 임대인 지위 승계. `Active`, 대항력 확보, 반환금 미예치일 때만 | 오라클 신뢰에 의존. 새 소유자의 체납은 검사하지 않음 |
| `renew` (`proposeRenewal`/`acceptRenewal`/…) | 양측 합의. 증액이 없으면 만기만 즉시 연장. 증액이 있으면 합의 시점 권리를 새 스냅샷으로 잡고 **같은 release 조건**(권리 불변·체납 없음·증액분 보증·증액분 대항력·오라클 생존)을 거쳐 증액분이 임대인에게 지급된다. 임차인은 언제든, 임대인은 예치 전에만, 누구나 권리 변동·체납 시 취소 가능(환급은 임차인에게만) | 갱신 진행 중 종료(반환 완료·대위변제)되면 예치된 증액분은 임차인에게 함께 환급 |
| `mutualTerminate` (`proposeTermination`/`acceptTermination`) | 한쪽이 앞당길 만기를 제안하고 상대가 수락하면 `endDate`가 앞당겨져 만기 반환 흐름(대위변제 유예 포함)을 탄다 | 새 제안은 기존 동의를 무효화 |
| `confirmMoveOutByRecord` | 주민센터 오라클이 `recordMoveOut`로 전출을 기록하고 반환금이 예치되어 있으면 **누구나** 종료 처리. 돈은 임차인에게만 간다 | 전출 기록 없이는 불가 |

## 2. 환경·범위 차이

| # | 원본 | 구현 | 이유 |
|---|---|---|---|
| E1 | 컨소시엄 Besu QBFT 체인(퍼블릭 허가형) | **Sepolia 퍼블릭 테스트넷** | 포트폴리오 데모는 무료·공개 접근이 필요. "허가"는 immutable 오라클 주소로 모사 |
| E2 | 오라클 키는 기관 HSM, 기관 내부 2-of-3 서명 | 데모용 일반 키(.env). 서명 모델(EIP-712)은 그대로 | 데모 범위 |
| E3 | 컨소시엄 다중서명(3-of-5) + 48h 타임락으로 오라클 주소 교체, 다중서명으로 `release()` 긴급 정지(10장) | **미구현**. 오라클·admin 주소는 immutable 단일 EOA | 설계서도 8.6에서 단순화라고 명시. 한계로 문서화 |
| E4 | 기관(등기소·국세청·주민센터·HUG·은행) | 전부 **목(mock) 서비스** | 실제 데이터·기관 API 사용 금지 |
| E5 | 계약금(보증금의 10%) | 강제하지 않음. `depositFunds`는 임의 금액 분할 예치 허용 | 설계서 6.3의 안내로 해석 |
| E6 | "구상채권이 체인에 기록된다" | `Subrogated` 이벤트로 기록(별도 채권 레지스트리 없음) | 이벤트가 불변 기록 역할 |

## 3. 설계서 본문 정정이 필요한 항목 (원본은 수정하지 않음)

| 위치 | 내용 |
|---|---|
| 8.3 #1, #9 | `registerProperty`, `updateRights`는 실제로 `receiptNo` 인자가 하나 더 있다(8.6 코드와 일치시키려면 표를 정정) |
| 8.5 | "각 오라클이 Heartbeat" — 코드는 등기소·국세청만 `heartbeat()` 가능. 주민센터는 불가 |
| 6.3 단계 10 | "E-30일 ~ E" — 코드는 `Active`이면 언제든 `depositReturn()` 가능 |
| 7.2 vs 10장 | 임차인이 `rightsHash`를 직접 재계산할 수 있다는 설명과, `ownerIdHash`가 등기소 비밀키 HMAC이라는 설명이 충돌(임차인은 HMAC을 재계산할 수 없다). 구현은 **ownerIdHash를 입력값으로 받아** 나머지 필드로 재계산·대조한다. 소유자 식별 자체는 등기소 검증 API에 의존한다(결정) |
| 3·4장 | 컨소시엄 체인 가정은 Sepolia 데모에서 E1로 대체 |

## 4. 알려진 한계 (구현 범위 밖, README에도 명시)

- **임대인 주소와 실제 소유자의 온체인 연결 없음**: 중개사가 임대인 지갑 주소를 지정하고, 임대인의 `sign()`은 지갑 통제만 증명한다. 소유자 ↔ 지갑 매핑은 오프체인 KYC(설계서 7.3)에 위임된다.
- **오라클 신뢰**: 체인은 오라클이 기록한 것만 안다. 정지는 Heartbeat로 fail-safe 처리하지만 오기록·키 탈취는 막지 못한다.
- **정상적인 권리 변동도 환불로 이어짐**: 근저당 말소 같은 호의적 변동도 `rightsSnapshot` 불일치로 보이며, 스냅샷을 갱신하는 경로가 없다(설계서 동작).
- **환불 호출은 누구나 가능**: 유예 기간(`refundGrace`)이 지난 뒤에는 제3자가 환불을 호출해 준비된 계약을 취소할 수 있다(돈은 항상 임차인에게 감).
- **`createEscrow` 가스 약 3.6M**: 계약마다 17KB 컨트랙트를 배포한다. 최소 프록시(EIP-1167)로 줄일 수 있으나 `immutable` 구조를 바꿔야 해 채택하지 않았다.
- **EscrowFactory 런타임 22,064 B / 24,576 B**: 한도에 2.5KB 여유. JeonseEscrow 코드를 더 키우면 Factory가 먼저 한도에 닿는다.

## 5. 단계 2 (목 기관 · 오라클 어댑터 · 공개 검증) 결정 사항

| # | 항목 | 결정 | 이유 |
|---|---|---|---|
| B1 | rightsHash 인코딩(7.2에 미정) | `keccak256(abi.encode(string registryNo, bytes32 ownerIdHash, uint64 lastReceiptNo, (uint8 kind,uint256 maxAmount,uint64 receiptNo)[] encumbrances))`. 권리 목록은 접수번호 오름차순, 말소된 항목 제외. kind: MORTGAGE=1, SEIZURE=2, INJUNCTION=3, LEASE_REGISTRATION=4 | 임차인이 같은 값을 재현하려면 필드 타입·순서·정렬이 고정되어야 함. Python과 Solidity가 같은 값을 내는지 골든 벡터로 교차 검증(`RightsHash.t.sol`, `test_rights.py`) |
| B2 | propertyId | `keccak256(bytes(registryNo))` | 설계서가 "매물 ID 해시"라고만 함 |
| B3 | seniorDebt | MORTGAGE 항목의 채권최고액 합계 | 8.5 예시(근저당 1.5억 → seniorDebt 1.5억)와 일치. 가압류 등은 포함하지 않음 |
| B4 | ownerIdHash | HMAC-SHA256(등기소 비밀키, 소유자 식별자). 등기소가 열람본과 함께 값을 제공하고 **열람본 전체를 서명**(EIP-191, `rightsHash` 대상). 검증 API는 서명자가 체인의 `registryOracle`과 같은지 확인 | 7.2(재계산 가능)와 10장(HMAC) 충돌 해소(결정). 소유자 식별 자체는 등기소 신뢰에 의존함을 한계로 명시 |
| B5 | 오라클 제출 방식 | `ORACLE_SUBMIT_MODE=sig`(기본): 오라클 키가 EIP-712 서명, 릴레이어(deployer)가 제출. `direct`: 오라클 키가 직접 전송. 둘 다 통합 테스트 | 8.5의 "누가 무엇을 기록했는지 부인 불가"를 서명으로 구현. 하이브리드 지원 |
| B6 | 기관 변경 감지 | 목 기관이 DB 변경과 같은 트랜잭션에 outbox 행을 적고 어댑터가 id 순서로 처리(CDC 대역) | 8.5 "CDC 또는 내부 메시지 큐" |
| B7 | 실패 분류 | revert는 영구 실패(알림), 네트워크 오류는 재시도하며 **같은 기관의 뒤 메시지를 막아 순서 보존** | 등기 접수번호 순서가 뒤바뀌면 최신 상태가 구 상태에 덮이기 때문 |
| B8 | Heartbeat | 등기소·국세청 오라클 키가 각각 직접 전송(5분 주기, 시작 시 즉시). 실패하면 `alerts` 테이블과 로그에 기록 | C6: 서명 대리 제출 불허 |
| B9 | 대항력 시각 | `OPPOSABILITY_MODE=calendar`: 전입일 다음 날 00:00 KST(설계서 그대로). `demo`: 전입 후 N초 | 시연에서 하루를 기다릴 수 없음 |
| B10 | 목 기관의 쓰기 API | `X-Admin-Token` 필수(조회는 공개) | 공개 배포 시 아무나 가스를 소진하지 못하게 |
| B11 | 은행 `withdraw` | 보유자가 은행에 allowance를 줘야 소각됨(컨트랙트 규칙 C3). 원장은 먼저 차감하고 소각 실패 시 알림 | 은행의 임의 몰수 방지 |
| B12 | HUG 대위변제 | 어댑터가 필요 시 `approve` 후 `subrogate`. HUG 지갑에 잔액이 있어야 함(은행 목으로 mint) | `transferFrom(msg.sender…)` 구조 |

### 단계 2의 알려진 한계
- 갱신(renew)용 대항력·보증 입력(`confirmRenewalOpposability`, `approveRenewalGuarantee`)은 목 기관 API로 아직 노출하지 않았다(컨트랙트에는 있고 테스트됨).
- 서버가 모든 역할의 데모 키를 보관한다. Sepolia 전용 키만 쓰고 공개 배포 시 관리자 토큰으로 보호한다.
- Windows에서 `TestClient`를 테스트마다 열면 asyncio 이벤트 루프 생성이 간헐적으로 실패(`WinError 10014`)해, 세션당 하나로 재사용한다(환경 문제, 서비스 코드와 무관).

## 6. 단계 3 (이벤트 인덱서 · 타임라인 API) 결정 사항

| # | 항목 | 결정 | 이유 |
|---|---|---|---|
| I1 | 색인 대상 | Registry, Factory, **Factory 가 만든 에스크로**(`EscrowCreated`로 발견), Token(에스크로가 관여한 `Transfer`만) | 8.6 "앱은 Factory 가 만든 에스크로만 신뢰". 색인되지 않은 주소는 404 |
| I2 | 재시작 복구 | 마지막 처리 블록을 DB 커서로 저장. 이벤트는 `(tx_hash, log_index)` 유일 제약 + 충돌 무시 삽입 | 같은 구간을 다시 읽어도 중복되지 않는다(커서 초기화 후 전체 재색인 테스트) |
| I3 | reorg 대비 | (1) `CONFIRMATIONS`(기본 2) 블록 뒤까지만 처리, (2) 구간 끝 블록 해시를 체크포인트로 저장하고 체인과 다르면 공통 조상까지 이벤트·에스크로를 삭제하고 재색인(경고 알림) | 확정 블록 수가 reorg 깊이보다 작거나 0일 때도 안전하도록 이중화. anvil `evm_snapshot/evm_revert`로 실제 reorg 를 재현해 검증 |
| I4 | getLogs 범위 | `LOG_BLOCK_RANGE`(기본 500). 공급자가 거부하면 절반으로 줄여 재시도 | 공급자별 범위 제한은 **확인 필요**(무료 플랜은 매우 작을 수 있음) |
| I5 | 계약 조건 복원 | 에스크로 생성 트랜잭션의 calldata 에서 잔금일·만기·문서 해시를 디코딩(실패 시 체인에서 읽음) | `EscrowCreated` 이벤트에 없는 값을 상태 조회 없이 복원 |
| I6 | 상태 | 이벤트만으로 에스크로 상태를 복원(`derive_state`). `?verify_onchain=true`로 체인 `state()`와 교차 확인 | 색인 오류를 감지 |
| I7 | "누가 기록했는가" | 이벤트별로 트랜잭션 전송자와 **EIP-712 서명자**를 저장. `sig` 모드에서는 제출자가 릴레이어이므로 calldata 서명에서 서명자를 복원해 기록 주체로 표시하고 제출자는 따로 표기 | 설계서 4장의 책임 추적 주장을 `sig` 모드에서도 성립시키기 위함(이벤트 자체에는 서명자가 없음) |
| I8 | 알림 | `GET /api/users/{addr}/notifications?after_id=` 증분 조회. 계약 당사자의 에스크로 이벤트, **계약 생성 이후**의 권리 변동·체납, 본인(임대인)의 체납 변동 | 설계서 8.4 "임차인 앱 → 즉시 알림". 푸시 대신 폴링(데모) |
| I9 | 큰 정수 | JS 안전 정수(2^53) 이상은 문자열로 직렬화 | 프론트엔드에서 정밀도 손실 방지 |

### 단계 3의 알려진 한계
- 알림은 폴링 방식이다(SSE/웹소켓 미구현).
- 인덱서는 단일 프로세스를 가정한다(여러 인스턴스가 같은 DB 를 쓰는 구성은 미검증).
- SQLite 의 충돌 무시 삽입을 쓰며, 다른 DB 는 존재 확인 후 삽입하는 경로를 두었으나 **Postgres 로는 검증하지 않았다**.

## 7. 단계 4 (프론트엔드 · 시나리오 러너) 결정 사항

| # | 항목 | 결정 | 이유 |
|---|---|---|---|
| F1 | 스택 | Vite + React + TypeScript + wagmi 3 / viem 2. 해시 라우터(`#/`) | Vercel 정적 배포가 단순. 서버 렌더링 불필요 |
| F2 | 시연 방식 | **둘 다**: (a) 서버가 데모 키로 대신 실행(시나리오 A/B/C, 기관 시뮬레이터), (b) 브라우저 지갑으로 직접 서명(서명·예치·지급·환불·반환·퇴거 확인, 중개사 생성) | 발표용 재현성과 실제 지갑 흐름을 모두 보여 주기 위함 |
| F3 | 시나리오 실행 | 관리자 토큰 필수, `auto`/`step`(발표용 한 단계씩), DB에 저장, 동시에 1개만. B의 지급 차단은 **실제로 `release()`를 시도**해 revert 사유를 확인하고, 돈이 움직이면 실패 처리 | 가짜 연출이 아니라 컨트랙트가 실제로 막는 것을 보여 주기 위함 |
| F4 | 시각화 데이터 | 금액·상태·권리 해시는 모두 백엔드가 체인에서 읽은 스냅샷. 상태 모델은 순수 함수로 분리해 단위 테스트 | 화면이 실측값만 그리도록 |
| F5 | 공개 검증 | 브라우저가 `rightsHash`를 직접 계산하고(Solidity·Python과 같은 골든 벡터로 3개 언어 교차 검증), RPC로 체인 값을 직접 읽는다. RPC 접근이 안 되면 API 경유로 대체하고 화면에 출처를 표시 | "기관 서버를 믿지 않고 직접 검증"(Decision Tree Q6) |
| F6 | 관리자 토큰 | 빌드 결과물에 포함하지 않고, 사용자가 입력하면 탭의 sessionStorage에만 보관 | 공개 배포에서 비밀 노출 방지 |
| F7 | 대리 중개사 | `POST /api/demo/escrows`(관리자 토큰)로 데모 중개사 키가 에스크로를 생성 | 지갑이 등록 중개사가 아닐 때의 시연용 |

### 단계 4의 알려진 한계
- **브라우저 지갑(MetaMask 등) 흐름은 자동 검증하지 못했다.** 이 환경에는 지갑 확장이 없다. 읽기 전용 경로(사전 점검 `simulateContract`, 체인 직접 조회)와 서버 대리 실행 경로는 실제 브라우저로 확인했지만, `writeContract`로 서명하는 버튼들(서명·예치·지급·환불·반환·퇴거 확인·중개사 생성)은 타입체크만 통과한 상태다. 실제 지갑으로 한 번 눌러 확인이 필요하다.
- 화면 검증은 Edge 헤드리스 + `playwright-core`로 시나리오 B 전 구간과 검증·상세·알림·관리자·계약 생성 화면을 열어 콘솔 오류 0건을 확인한 것이며, 자동화된 E2E 테스트로 저장소에 포함하지는 않았다.
- 번들이 약 666KB(gzip 207KB)이다(wagmi/viem). 코드 분할은 하지 않았다.
- 모바일 레이아웃은 CSS 미디어 쿼리만 적용했고 실기기에서 확인하지 않았다.

## 8. 단계 5 (배포) 결정 사항

| # | 항목 | 결정 | 이유 |
|---|---|---|---|
| D1 | 배포 도구 | `deploy/`: preflight(점검) → fund_roles(충전) → deploy_sepolia(배포·검증) → smoke_test. 모두 `--yes` 없이는 전송하지 않음. 메인넷은 코드 수준에서 거부 | 실수로 잘못된 체인·잘못된 조건에서 전송하지 않기 위함 |
| D2 | RPC URL 전달 | `forge script --rpc-url sepolia`(foundry.toml 별칭)와 환경변수로만 전달. URL을 인자로 쓰지 않음 | RPC URL 에 API 키가 들어 있어 프로세스 목록에 노출될 수 있음 |
| D3 | 배포 결과 검증 | 결과 JSON 의 주소에 실제 코드가 있는지 `eth_getCode`로 확인 | 리허설에서 `forge script`가 RPC 를 못 받아 **시뮬레이션만 하고 가짜 주소를 기록**하는 것을 이 검사가 잡았다 |
| D4 | Sepolia 타이밍 | 서명 1시간 / 환불 유예 1시간 / 대위변제 유예 60초 / Heartbeat TTL 10분 | 수동 지갑 흐름에는 서명 시간이 필요하고, 시나리오 C 는 유예가 짧아야 라이브 시연이 된다 |
| D5 | 공개 배포 비밀값 | `.env.production`을 도구가 새로 생성(강한 ADMIN_API_TOKEN·OWNER_HMAC_SECRET). 약한 기본값이면 preflight 가 실패 | `.env`의 `change-me`류 기본값은 공개 배포에 부적합 |
| D6 | 호스팅 | 백엔드 Fly.io(추천), 프론트 Vercel. Railway 는 대안 | 상시 단일 인스턴스+볼륨 구성에서 비용·재현성 우위(런북의 비교표, 요금은 검색 기준이며 확인 필요) |
| D7 | 컨테이너 | 백엔드 이미지는 root 로 실행 | Fly 볼륨이 root 소유로 마운트되어 비root 는 SQLite 를 쓸 수 없음. 데모 규모의 트레이드오프 |
| D8 | 인덱서 | getLogs 범위 제한을 한 번 알아내면 프로세스 수명 동안 기억 | 틱마다 새 인스턴스라 무료 RPC 제한(예: 10블록)에서 매번 실패·재시도하던 문제 |
| D9 | 호스팅(변경) | 무료 하이브리드: 컨트랙트 Sepolia, 프론트 Vercel, 백엔드는 로컬 PC + Cloudflare Tunnel. D6 의 Fly.io 는 선택지로만 남김 | 사용자 선택(비용 0). 데모하는 동안에만 백엔드가 켜져 있다 |
| D10 | 로컬 Compose 배포 | `forge script --rpc-url` 명시, 배포 후 `cast code` 검사, forge 산출물은 컨테이너 `/tmp`, 대위변제 유예 60초 | `ETH_RPC_URL`은 무시되어 시뮬레이션만 했고(에스크로 생성에서야 실패), Windows 마운트에 기록하면 권한 오류가 났다 |
| D11 | Sepolia 가스 | 송금·배포 가스를 RPC 추정값으로 사용(`--skip-simulation`), 송금 영수증 status 확인 | 새 주소로의 송금에 약 207,000 가스가 필요해 21000 고정 송금이 전부 실패했는데 성공으로 표시됐다 |
| D12 | RPC 키 보호 | `SafeHTTPProvider`가 예외에서 URL 의 키를 제거하고 로그 출력에도 한 번 더 적용. 공급자 오류 본문은 보존, HTTP 429 는 범위 축소 대상에서 제외 | requests 예외가 키가 든 URL 을 그대로 로그에 남겼다. 같은 문자열이 DB 를 거쳐 API 로 나갈 수 있었고, 본문이 없어 Alchemy 무료 플랜의 10블록 제한을 인덱서가 알아보지 못했다 |

| D13 | 데모 실행 | `deploy/start_demo.py`: 백엔드 시작 재시도(WinError 10014), 터널은 백엔드 준비 후 발급·429 재시도·새 로그만 읽기·접속 확인, 종료 시 둘 다 정리 | 수동으로 따로 띄우면 백엔드 실패 시 터널만 남거나 이전 로그의 낡은 주소를 읽는 문제가 있었다 |
| D14 | 공개 화면 정리 | 타임라인 조사(이/가)를 받침으로 선택, 대항력 시각을 한국 시간으로 표시, 서버 제출 지갑에 라벨, RPC 네트워크 오류는 WARN 과 짧은 문구로 저장(원문은 서버 로그에만) | 배포 사이트를 직접 열어 보니 "임차인가", UTC/한국 시간 혼용, 정체불명 주소, 홈 화면의 빨간 오류 8줄과 내부 호스트 이름 노출이 있었다 |
| D15 | 저장된 비밀값 가리기 | 시작할 때 알림·outbox·데모 실행 기록에서 RPC 키 패턴(`/v2/`, `/v3/`)을 가림 | D12 는 새로 생기는 오류만 막았다. 수정 전에 DB 에 저장된 알림 65건에 키가 남아 공개 API 로 조회될 수 있었다(발견 후 키 교체) |

### 단계 5의 알려진 한계
- Docker Compose 전체 실행은 Windows Docker Desktop(29.9.2)에서 검증했다: 이미지 빌드, 시나리오 A(Closed)·B(Cancelled)·C(Subrogated) 스모크 통과. Linux 호스트와 Fly.io 에서는 확인하지 않았다.
- `fly.toml`의 `auto_stop_machines = "off"` 문자열 값과 `fly launch --copy-config` 동작은 flyctl 이 없어 **검증하지 못했다**(확인 필요).
- Sepolia 배포와 Etherscan 검증을 마쳤고(2026-12-11), 시나리오 A(`Closed`, 304초)·B(`Cancelled`, 271초)·C(`Subrogated`, 383초) 스모크 테스트가 모두 통과했다. C 를 처음 실행했을 때 PC 의 DNS 장애로 첫 단계 뒤에 실패 처리됐고(코드 문제 아님), 연결 복구 후 다시 실행해 통과했다.
- 호스팅 요금은 웹 검색 기준이며 Railway 수치는 제3자 자료다.
- 공개 배포의 쓰기 API 는 관리자 토큰 하나로만 보호되고 속도 제한은 없다.
