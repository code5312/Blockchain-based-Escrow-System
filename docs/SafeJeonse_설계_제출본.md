# 블록체인 기반 전세 보증금 에스크로 시스템 설계

2026-12-01 · 민규

## 0. Contents

1. Overview
2. Problem Assessment
3. Blockchain Decision Tree
4. Involved Entities
5. Involved Systems
6. Model the Business Process
7. Data Model
8. Interaction
9. Edge Case
10. Security & Governance
11. Fictional Example
12. Expectation & Limitation

## 1. Overview

제안 시스템 **SafeJeonse**는 전세 보증금을 스마트 컨트랙트 에스크로에 예치합니다. 등기·전입·체납·보증보험 상태가 모두 안전할 때만 임대인에게 지급하고, 만기에 반환되지 않으면 보증기관이 자동으로 대신 지급하게 하는 허가형 블록체인 서비스입니다.

전세사기의 핵심 원인은 서로 다른 기관에 흩어진 권리 정보와, 계약에서 잔금까지 생기는 시점 공백입니다. 이해관계가 다른 여러 주체가 같은 기록을 써야 하고, 그 기록을 임차인이 직접 검증해야 하므로 블록체인의 적용 조건을 충족합니다(3장).

문서 구성은 강의자료 07_Ethereum_Smart_Contracts의 설계 절차를 따릅니다. Problem Assessment → Decision Tree → Entities & Systems → Model the Business Process → Data Model & Interaction → 예외 처리 & 거버넌스 → Fictional Example 순서입니다.

## 2. Problem Assessment

현재 전세 거래의 문제는 정보가 없어서가 아닙니다. 정보가 여러 기관에 흩어져 있고, 확인한 시점과 돈이 넘어가는 시점이 어긋나서 생깁니다.

### 2.1 현재 절차(단순화)

1. 임차인이 공인중개사를 통해 매물을 찾고 등기부등본을 열람한다.
2. 계약을 체결하고 계약금(보통 보증금의 10%)을 임대인 계좌로 송금한다.
3. 잔금일에 잔금을 임대인 계좌로 송금하고 입주한다.
4. 주민센터에 전입신고와 확정일자를 받는다. 대항력은 다음 날 0시에 생긴다.
5. (선택) HUG 등에 전세보증금 반환보증을 신청한다.
6. 만기에 임대인이 보증금을 반환한다. 반환하지 않으면 임차인이 보증기관 청구나 소송을 진행한다.

### 2.2 문제점

| 문제 | 발생 원인 | 피해 |
| --- | --- | --- |
| 권리관계 시점 공백 | 등기부 열람 후 잔금 전, 또는 잔금 당일에 근저당·소유권 이전이 가능하다 | 임차인 보증금이 후순위로 밀림 |
| 대항력 익일 발생 | 전입신고 효력이 다음 날 0시에 생긴다 | 같은 날 설정된 근저당이 앞섬 |
| 정보 비대칭 | 국세 체납, 선순위 임차인, 다른 매물의 보증금 규모는 임차인이 직접 보기 어렵다 | 깡통전세 계약 |
| 직접 송금 | 보증금이 임대인 개인 계좌로 바로 들어간다 | 조건 불충족이어도 회수 불가 |
| 반환 지연 | 만기 미반환 시 보증기관 청구·소송에 수개월이 걸린다 | 임차인 주거 불안 |
| 중개 신뢰 | 중개사가 임대인과 공모한 사례가 있다 | 확인 절차 자체를 믿기 어려움 |

### 2.3 블록체인 적용 기준(강의자료)

강의자료는 다음 네 조건을 모두 만족할 때 블록체인을 후보로 봅니다. SafeJeonse는 네 가지 모두 해당합니다.

- **Multiple parties**: 임대인, 임차인, 중개사, 은행, 보증기관, 등기소, 주민센터, 국세청 등 8개 주체가 관여한다.
- **Different interests / no trust**: 임대인과 임차인은 이해가 정면으로 충돌하고, 은행과 보증기관도 손실 부담 주체가 다르다.
- **Shared write access**: 등기 변동은 등기소, 전입·확정일자는 주민센터, 보증 승인은 보증기관, 자금 이동은 은행이 각각 기록한다.
- **Publicly verifiable writes**: 임차인과 다음 임차인이 권리 변동 이력을 기관에 의존하지 않고 직접 검증할 수 있어야 한다.

강의자료가 요구하는 대안 검토도 했습니다. 정부 통합 조회 서비스(예: 안심전세 앱)는 **조회**만 제공합니다. 잔금 순간에 "조건이 맞을 때만 돈이 이동"하도록 **강제**하지는 못합니다. 그래서 단순 통합 DB가 아닌 조건부 자금 이동, 즉 스마트 컨트랙트가 필요합니다.

## 3. Blockchain Decision Tree

SafeJeonse에는 **퍼블릭 허가형(Public Permissioned) 블록체인 위의 스마트 컨트랙트**가 필요합니다. 흐름도는 Wüst & Gervais(2017) "Do you need a Blockchain?"의 Q1–Q6을 그대로 쓰고, 스마트 컨트랙트 필요성을 묻는 Q7을 직접 추가했습니다. Q7은 강의자료의 "If an entity needs to be interactive and provide some on-chain functionality it is a candidate for a contract" 기준을 질문으로 옮긴 것입니다.

```mermaid
flowchart TD
    Q1{"Q1. 상태(데이터)를 저장해야 하는가?"}
    Q2{"Q2. 쓰기 주체(writer)가 여럿인가?"}
    Q3{"Q3. 모두가 믿는 상시 온라인 TTP가 있는가?"}
    Q4{"Q4. 쓰기 주체가 모두 알려져 있는가?"}
    Q5{"Q5. 쓰기 주체들이 서로 신뢰하는가?"}
    Q6{"Q6. 공개적으로 검증 가능해야 하는가?"}
    Q7{"Q7. 조건부 자금 이전을 자동 집행해야 하는가? (추가)"}
    X1["블록체인 불필요"]
    X2["단일 DB로 충분"]
    X3["TTP가 운영하는 중앙 DB"]
    X4["퍼블릭 비허가형 블록체인"]
    X5["공유 DB로 충분"]
    X6["프라이빗 허가형 블록체인"]
    X7["원장에 해시만 기록"]
    F["퍼블릭 허가형 블록체인 + 스마트 컨트랙트<br/>(SafeJeonse 채택)"]
    Q1 -- 아니오 --> X1
    Q1 == 예 ==> Q2
    Q2 -- 아니오 --> X2
    Q2 == 예 ==> Q3
    Q3 -- 예 --> X3
    Q3 == 아니오 ==> Q4
    Q4 -- 아니오 --> X4
    Q4 == 예 ==> Q5
    Q5 -- 예 --> X5
    Q5 == 아니오 ==> Q6
    Q6 -- 아니오 --> X6
    Q6 == 예 ==> Q7
    Q7 -- 아니오 --> X7
    Q7 == 예 ==> F
    style F fill:#e7f1fb,stroke:#2f6fd0,stroke-width:2px
```

굵은 화살표가 SafeJeonse가 지나간 경로입니다.

파란 글씨가 SafeJeonse가 지나간 경로이고, 회색 상자는 각 질문에서 반대 답이 나왔을 때의 결론입니다.

| 질문 | SafeJeonse의 답 | 근거 |
| --- | --- | --- |
| Q1. 상태를 저장해야 하는가? | 예 | 계약 내용, 권리관계 변동, 보증금 예치·지급·반환 상태를 계약 기간(보통 2년) 내내 보관해야 한다 |
| Q2. 쓰기 주체가 여럿인가? | 예 | 등기소(권리 변동), 주민센터(전입·확정일자), 국세청(체납), 보증기관(보증 승인), 은행(자금), 임대인·임차인(서명)이 각각 기록한다 |
| Q3. 모두가 믿는 TTP가 있는가? | 아니오 | 각 기관은 자기 데이터에만 권한이 있다. 모든 조건을 한 번에 확인하고 자금 이동까지 강제하는 단일 기관이 없고, 이를 새로 만들려면 법·조직 개편이 필요하다. 중개사는 공모 사례가 있어 TTP가 될 수 없다 |
| Q4. 쓰기 주체가 모두 알려져 있는가? | 예 | 기록 주체는 공공기관과 인가받은 금융기관, 등록 중개사, 본인 인증된 계약 당사자뿐이다 → 비허가형 불필요 |
| Q5. 쓰기 주체들이 서로 신뢰하는가? | 아니오 | 임대인과 임차인은 이해가 충돌한다. 은행과 보증기관은 손실 부담 주체가 달라 상대 기록을 그대로 믿기 어렵다 |
| Q6. 공개 검증이 필요한가? | 예 | 노드가 아닌 임차인과 다음 임차인이 권리 변동 이력과 보증금 상태를 직접 검증해야 한다 → 프라이빗이 아닌 퍼블릭 허가형 |
| Q7. 조건부 자금 이전을 자동 집행해야 하는가? (추가) | 예 | "권리 변동 없음 + 대항력 확보 + 보증 승인일 때만 지급", "만기 미반환 시 보증기관 대위변제"를 사람의 판단 없이 집행해야 한다 → 스마트 컨트랙트 |

**결론**: 기관들이 검증 노드(validator)를 운영하고, 계약 당사자는 지갑으로 트랜잭션을 서명하는 컨소시엄형 EVM 체인(예: Hyperledger Besu, QBFT 합의)을 택합니다. 개인정보는 오프체인에 두고 체인에는 해시와 가명 주소만 기록합니다.

## 4. Involved Entities

SafeJeonse의 엔티티는 EOA 8개와 컨트랙트 4개입니다. 강의자료의 기준을 따랐습니다. 트랜잭션을 발행하는 개인·기관은 EOA로, 온체인에서 상태를 갖고 동작해야 하는 것은 컨트랙트로 모델링했습니다.

### 4.1 EOAs (Externally Owned Accounts)

| 엔티티 | 역할 | 체인 권한 |
| --- | --- | --- |
| 임차인(Tenant) | 보증금을 내고 주택을 빌리는 사람 | 계약 서명, 보증금 예치, 퇴거 확인 |
| 임대인(Landlord) | 주택 소유자, 보증금을 받고 만기에 반환 | 계약 서명, 반환금 예치 |
| 공인중개사(Broker) | 매물 등록, 계약 중개 | 매물 등록 요청, 에스크로 배포 |
| 에스크로 은행(Bank) | 원화 예금토큰 발행·상환, 검증 노드 운영 | 토큰 발행(mint)·소각(burn) |
| 보증기관(HUG) | 보증금 반환보증, 미반환 시 대위변제 | 보증 승인 기록, 대위변제 실행 |
| 등기소 오라클(Registry) | 법원 등기 데이터를 체인에 전달 | 권리 스냅샷·변동 기록 |
| 주민센터 오라클(Civil) | 전입신고·확정일자 데이터 전달 | 대항력 발생 기록 |
| 국세청 오라클(Tax) | 임대인 체납 여부 전달 | 체납 플래그 기록 |

기관 오라클은 각 기관이 직접 서명하는 EOA입니다. 그래서 "누가 이 사실을 기록했는가"가 주소로 남고, 잘못된 기록의 책임 소재가 분명해집니다. 강의자료 예제의 "In case of an accident, … identify the root cause and the responsible party"에 해당하는 부분입니다.

### 4.2 Contracts

| 컨트랙트 | 소유자 | 역할 |
| --- | --- | --- |
| PropertyRegistry | 컨소시엄(기관 다중서명) | 매물별 권리 스냅샷 해시, 선순위 채권액, 체납 플래그를 보관한다. 오라클 EOA만 갱신할 수 있다 |
| JeonseEscrow | 계약별 1개(EscrowFactory가 생성) | 보증금을 보관하고, 조건을 확인해 지급·환불·반환·대위변제를 집행한다 |
| KRWDepositToken | 에스크로 은행 | 1토큰 = 1원인 ERC-20 예금토큰. 은행 계좌 예금을 담보로 발행된다(가정) |
| EscrowFactory | 컨소시엄(기관 다중서명) | 등록 중개사만 JeonseEscrow를 생성할 수 있게 하고, 생성 전 체납·보증 가능 여부를 검사한다. 매물당 진행 중인 계약은 하나만 허용하고, 생성된 에스크로 주소를 기록한다 |

**EscrowFactory**는 중개사의 에스크로 생성을 통제하며, 자세한 구조는 7.1에 있습니다.

## 5. Involved Systems

시스템은 3계층으로 나뉩니다. 사용자 채널, 컨소시엄 체인, 기관 레거시 시스템입니다. 강의자료 예제의 LMS·HIS처럼 기관마다 자기 시스템을 그대로 쓰고, 체인은 그 사이의 공유 상태만 담당합니다.

```mermaid
flowchart TB
    subgraph USER["사용자 채널"]
        APP["임차인·임대인 앱(지갑)<br/>계약 서명, 보증금 예치, 상태 조회, 알림 수신"]
        PORTAL["중개사 포털<br/>매물 등록, 에스크로 컨트랙트 배포"]
    end
    subgraph CHAIN["컨소시엄 EVM 체인 (퍼블릭 허가형, QBFT)<br/>검증 노드: 은행 · HUG · 등기소 · 주민센터 · 국세청"]
        REG["PropertyRegistry<br/>권리 스냅샷 해시 · 선순위 채권액 · 체납 플래그"]
        ESC["JeonseEscrow<br/>보증금 보관 · 지급·환불·반환 · 대위변제"]
        TOK["KRWDepositToken<br/>ERC-20 원화 예금토큰"]
        FAC["EscrowFactory<br/>중개사 검증 · 에스크로 생성 · 이중 계약 방지"]
        FAC -- 생성 --> ESC
        ESC -- 조회 --> REG
        ESC -- 이동 --> TOK
    end
    subgraph LEGACY["오프체인 기관 시스템 (오라클 어댑터가 기관 EOA로 서명해 기록)"]
        L1["인터넷등기소"]
        L2["주민센터 시스템"]
        L3["국세청 시스템"]
        L4["은행 코어뱅킹"]
        L5["HUG 보증시스템"]
    end
    APP <-->|서명 트랜잭션 · 이벤트| CHAIN
    PORTAL <-->|서명 트랜잭션 · 이벤트| CHAIN
    L1 --> CHAIN
    L2 --> CHAIN
    L3 --> CHAIN
    L4 --> CHAIN
    L5 --> CHAIN
```

| 시스템 | 위치 | 역할 |
| --- | --- | --- |
| 임차인·임대인 앱 | 사용자 단말 | 지갑 키 보관, 트랜잭션 서명, 컨트랙트 이벤트 구독·알림 |
| 중개사 포털 | 웹 | 매물 등록 요청, 계약 조건 입력, JeonseEscrow 배포 |
| 컨소시엄 EVM 체인 | 기관 검증 노드 | 컨트랙트 4종 실행, 블록 합의(QBFT). 쓰기는 허가된 EOA만, 읽기는 당사자에게 공개 |
| 오라클 어댑터 | 각 기관 내부 | 레거시 시스템의 변경을 감지하고, 기관 키로 서명해 체인에 기록 |
| 인터넷등기소 | 법원 | 소유권·근저당 등 권리관계 원본 |
| 주민센터 시스템 | 행정기관 | 전입신고·확정일자 원본 |
| 국세청 시스템 | 국세청 | 임대인 국세 체납 원본 |
| 은행 코어뱅킹 | 에스크로 은행 | 예금 ↔ 토큰 전환(mint/burn)의 원장 |
| HUG 보증시스템 | HUG | 보증 심사·발급, 대위변제 자금 집행 |

개인정보는 체인에 올리지 않습니다. 주소·성명은 매물 ID 해시와 지갑 주소로 대체하고, 원본 열람은 기존 기관 시스템의 권한 체계를 따릅니다.

## 6. Model the Business Process

SafeJeonse에서는 보증금이 임대인 계좌가 아닌 에스크로 컨트랙트로 들어갑니다. 권리·전입·체납·보증 조건이 모두 충족된 뒤에야 임대인에게 지급됩니다. 강의자료의 Identification 단계에 따라 정리하면 다음과 같습니다.

### 6.1 Identification

| 식별 항목 | 내용 |
| --- | --- |
| 참여 주체 | 임대인, 임차인, 공인중개사, 에스크로 은행, 보증기관(HUG), 등기소, 주민센터, 국세청 (4장) |
| 시스템 | 컨소시엄 체인, 스마트 컨트랙트 4종, 기관별 레거시 시스템과 오라클, 임차인 앱 (5장) |
| 교환 정보 | 매물 ID, 권리관계 스냅샷 해시, 선순위 채권액, 체납 여부, 보증 승인 여부, 대항력 발생 시각, 보증금 예치·지급·반환 내역 |
| 시스템 경계 | 원본 서류와 개인정보는 각 기관 시스템(오프체인)에 둔다. 체인에는 해시, 상태 플래그, 토큰 이동만 기록한다 |

### 6.2 제안 프로세스

1. **매물 등록**: 중개사가 매물을 등록한다. 등기소 오라클이 현재 권리관계 스냅샷 해시와 선순위 채권 합계를 기록한다.
2. **사전 심사**: 국세청 오라클이 임대인 체납 여부를, HUG가 보증 가입 가능 여부를 기록한다.
3. **계약 생성**: 중개사가 계약별 에스크로 컨트랙트를 배포한다. 보증금, 잔금일, 만기일이 들어간다. 임대인과 임차인이 각자 지갑으로 서명한다.
4. **계약금 예치**: 임차인이 원화 예금토큰으로 계약금을 에스크로에 예치한다.
5. **잔금 예치와 전입**: 잔금일에 나머지를 예치하고 입주한다. 주민센터 오라클이 전입신고·확정일자를 기록하고, 다음 날 0시에 대항력 발생을 기록한다.
6. **지급 또는 환불**: 권리 스냅샷이 계약 시점과 같고, 체납이 없고, 보증이 승인되고, 대항력이 생기면 보증금이 임대인에게 지급된다. 그 전에 근저당 설정 등 권리 변동이 기록되면 예치금은 임차인에게 환불된다.
7. **계약 기간 모니터링**: 계약 기간 중 등기 변동이 생기면 이벤트가 발생하고 임차인 앱에 알림이 간다.
8. **만기 반환**: 임대인이 반환금을 에스크로에 예치하면 퇴거 확인 후 임차인에게 반환된다. 만기 후 유예기간(30일, 가정) 안에 예치되지 않으면 HUG가 대위변제하고, HUG의 구상채권이 체인에 기록된다.

현재 절차(2.1)와 비교하면 두 곳이 바뀝니다. 돈이 임대인에게 가는 시점이 "송금 즉시"에서 "대항력 확보 후"로 바뀝니다. 그리고 만기 미반환 처리가 청구·소송에서 자동 대위변제로 바뀝니다.

### 6.3 단계별 상세

아래 표는 6.2의 각 단계를 "언제, 누가, 무엇을 넣고, 체인에 무엇이 남고, 실패하면 어떻게 되는지"로 풀어 쓴 것입니다. D는 계약일, B는 잔금일, E는 만기일입니다.

| 단계 | 시점 | 호출 주체 → 함수 | 입력·검증 데이터 | 체인 기록 | 실패 시 처리 |
| --- | --- | --- | --- | --- | --- |
| 1. 매물 등록 | D 이전 | 등기소 오라클 → `registerProperty` | 등기 고유번호, 갑구·을구 권리 목록, 채권최고액 합계 | propertyId, rightsHash, seniorDebt, 기준 시각 | 등기 조회 실패 시 등록 불가 |
| 2. 사전 심사 | D 이전 | 국세청 → `setTaxArrears`, HUG → `setEligibility` | 임대인 체납 여부, 주택가격, 부채비율 = (선순위 채권 + 보증금) ÷ 주택가격 | 체납 플래그, 보증 가능 플래그 | 체납 또는 보증 불가면 계약 생성이 revert된다 |
| 3. 계약 생성·서명 | D | 중개사 → `Factory.createEscrow`, 양 당사자 → `sign` | 계약서 PDF 해시, 보증금, 계약금, B, E | 에스크로 주소, contractDocHash, rightsSnapshot | 7일 안에 양측 서명이 없으면 `Expired` |
| 4. 계약금 예치 | D | 임차인 → `depositFunds` | 계약금(보증금의 10%) | 예치액 | 해제 시 처리는 9장 |
| 5. 잔금 예치 | B | 임차인 → `depositFunds` | 잔금 | 전액 예치 시 `Funded` | B+7일까지 미예치면 환불 후 `Cancelled` |
| 6. 전입·확정일자 | B | 주민센터 오라클 → `confirmOpposability` | 전입신고 일시, 확정일자 번호 해시 | opposableAt = B+1일 00:00 | 미신고면 지급 보류 |
| 7. 보증 발급 | B ~ B+1 | HUG → `approveGuarantee` | 보증서 번호 해시 | guaranteed | 거절 시 환불 후 `Cancelled` |
| 8. 지급 | B+1 00:00 이후 | 누구나 → `release` | 현재 rightsHash, 체납, 보증, 대항력 | `Active`, `Released` 이벤트 | 조건 미충족이면 revert. 권리가 변동되면 `refund` 가능 |
| 9. 기간 중 감시 | B+1 ~ E | 등기소 → `updateRights`, 국세청 → `setTaxArrears` | 권리 변동 내역, 신규 체납 | `RightsChanged`, `TaxArrearsSet` 이벤트 | 임차인 앱 알림, HUG 위험 등급 갱신 |
| 10. 만기 반환 | E-30일 ~ E | 임대인 → `depositReturn`, 임차인 → `confirmMoveOut` | 반환금, 퇴거 확인 | `Closed` | 미예치면 11단계 |
| 11. 대위변제 | E+30일 이후 | HUG → `subrogate` | 미반환 확인 | `Subrogated`, 구상채권 기록 | — |

지급(8단계)을 잔금일 당일이 아닌 **B+1일 00:00 이후**로 둔 것이 핵심입니다. 대항력이 생기는 순간까지 돈을 묶어두고, 그 사이에 생긴 권리 변동을 지급 직전에 다시 확인합니다. 그래서 "잔금일 당일 근저당" 수법이 통하지 않습니다.

## 7. Data Model

체인에는 "조건 판단에 꼭 필요한 값"과 "나중에 검증할 해시"만 저장합니다. 강의자료의 Modelling 단계("Define a concrete data model", "class diagrams")에 맞춰 컨트랙트 구조, 핵심 해시의 구성, 데이터 저장 위치를 정했습니다.

### 7.1 컨트랙트 클래스 다이어그램

**EscrowFactory**가 필요한 이유는 다음과 같습니다. 중개사가 에스크로를 직접 배포하면, 임의로 만든 "가짜 에스크로"와 구별할 수 없습니다. 팩토리는 등록 중개사만 호출할 수 있고, 생성 전에 체납과 보증 가능 여부를 검사합니다. 생성된 주소는 매물별로 기록되어, 앱은 팩토리가 만든 에스크로만 신뢰합니다. 한 매물에 진행 중인 에스크로는 하나만 허용해 이중 계약도 막습니다.

```mermaid
classDiagram
    class EscrowFactory {
        +address registry
        +address krw
        +mapping brokers
        +mapping activeEscrow
        +mapping isEscrow
        +createEscrow(...) onlyBroker
        +setBroker(b, ok) onlyAdmin
    }
    class PropertyRegistry {
        +mapping props : id => Property
        +mapping taxArrears : addr => bool
        +mapping lastBeat : addr => uint64
        +registerProperty() onlyRegistry
        +updateRights() onlyRegistry
        +setTaxArrears() onlyTax
        +setEligibility() onlyHUG
        +heartbeat() onlyOracle
        +isFresh() view
    }
    class JeonseEscrow {
        +address landlord
        +address tenant
        +uint256 deposit
        +uint256 funded
        +uint64 balanceDate
        +uint64 endDate
        +bytes32 rightsSnapshot
        +bytes32 docHash
        +bool guaranteed
        +uint64 opposableAt
        +State state
        +sign() onlyParty
        +depositFunds() onlyTenant
        +release() public
        +refund() public
        +depositReturn() onlyLandlord
        +confirmMoveOut() onlyTenant
        +approveGuarantee() onlyHUG
        +subrogate() onlyHUG
    }
    class KRWDepositToken {
        +mapping balanceOf
        +mapping allowance
        +address bank
        +mint() onlyBank
        +burn() onlyBank
        +transfer()
        +transferFrom()
        +approve()
    }
    EscrowFactory --> PropertyRegistry : 자격 조회
    EscrowFactory "1" --> "N" JeonseEscrow : 생성
    JeonseEscrow --> PropertyRegistry : 조회
    JeonseEscrow --> KRWDepositToken : 이동
```

파란 테두리의 JeonseEscrow가 실제 보증금을 담고 있는 컨트랙트입니다.

### 7.2 rightsHash 구성

권리관계 변동 감지는 해시 하나를 비교하는 것으로 끝납니다. 등기부에 새 항목이 하나라도 접수되면 값이 달라지도록 구성했습니다.

```latex
\mathrm{rightsHash} = \mathrm{keccak256}(\mathrm{abi.encode}(\mathrm{registryNo},\ \mathrm{ownerIdHash},\ \mathrm{lastReceiptNo},\ \mathrm{encumbrances}[\,]))
```

| 필드 | 내용 | 포함 이유 |
| --- | --- | --- |
| registryNo | 부동산 등기 고유번호 | 매물 식별 |
| ownerIdHash | 소유자 식별자의 해시(원문 비공개) | 소유권 이전 감지 |
| lastReceiptNo | 등기부 마지막 접수번호 | 어떤 신규 등기든 감지 |
| encumbrances[] | (권리 종류, 채권최고액, 접수번호) 목록. 근저당, 가압류, 가처분, 임차권등기 등 | 부담 증감 감지 |

조회 시각은 해시에 넣지 않습니다. 넣으면 등기 변동이 없어도 값이 매번 바뀌기 때문입니다. 임차인은 인터넷등기소에서 받은 등기부로 같은 해시를 직접 계산해 체인 값과 대조할 수 있습니다. 이것이 Decision Tree Q6의 "공개 검증"을 실제로 구현하는 방식입니다.

### 7.3 온체인 / 오프체인 데이터 분리

| 데이터 | 위치 | 이유 |
| --- | --- | --- |
| 보증금 잔액, 상태(State), 날짜 | 온체인 | 지급 조건 판단에 직접 쓰인다 |
| rightsHash, seniorDebt, 체납·보증 플래그 | 온체인 | 조건 판단 + 공개 검증 |
| 계약서 원본(PDF) | 오프체인(중개사 포털), 해시만 온체인 | 개인정보 포함, 위변조는 해시로 검증 |
| 등기부 원본 | 오프체인(인터넷등기소) | 이미 공식 원본이 있다 |
| 주민등록번호, 성명, 주소 | 오프체인만 | 체인은 삭제가 불가능해 개인정보보호법상 파기 의무를 지킬 수 없다 |
| 지갑 주소 ↔ 실명 매핑 | 오프체인(은행 KYC) | 분쟁 시에만 수사·사법기관이 조회 |

## 8. Interaction

강의자료대로 엔티티 간 상호작용은 모두 EOA가 발행하는 트랜잭션입니다. 각 함수는 modifier로 호출자를 제한하고, JeonseEscrow는 `Created → Funded → Active → Closed` 상태를 따라 진행합니다. 예외 경로는 `Cancelled`(환불)와 `Subrogated`(대위변제)입니다.

### 8.1 상태 전이

에스크로는 7개 상태 중 하나에 있고, 모든 함수는 `inState` modifier로 허용된 상태에서만 실행됩니다. 종료 상태(Closed, Expired, Cancelled, Subrogated)에서는 어떤 함수도 토큰을 옮기지 못합니다.

```mermaid
stateDiagram-v2
    [*] --> Created : createEscrow()
    Created --> Funded : 잔금 예치 (전액)
    Funded --> Active : release()
    Active --> Closed : 반환·퇴거 확인
    Created --> Expired : 7일 내 미서명
    Created --> Cancelled : refund() (권리 변동·미예치·보증 거절)
    Funded --> Cancelled : refund() (권리 변동·보증 거절)
    Active --> Subrogated : subrogate() (E+30일까지 미반환)
    Closed --> [*]
    Expired --> [*]
    Cancelled --> [*]
    Subrogated --> [*]
```

`refund()`는 Funded뿐 아니라 Created에서도 호출됩니다. 계약금만 낸 상태에서 권리가 변동되거나 B+7일이 지나면 예치금이 돌아갑니다.

### 8.2 잔금일 시퀀스

가장 중요한 구간은 잔금일(B)부터 다음 날 지급까지입니다. Escrow는 `release()`가 호출되는 순간 Registry를 다시 읽고, 계약 시점 스냅샷과 비교한 뒤에만 토큰을 옮깁니다.

```mermaid
sequenceDiagram
    participant T as 임차인
    participant E as Escrow
    participant R as Registry
    participant G as 등기소
    participant C as 주민센터
    participant H as HUG
    participant L as 임대인
    T->>E: 1. depositFunds(잔금) → Funded
    C->>E: 2. confirmOpposability(B+1 00:00)
    H->>E: 3. approveGuarantee()
    T->>E: 4. release() [B+1 00:00 이후]
    E->>R: 5. rightsHash(id), taxArrears(임대인)
    R-->>E: 6. 현재 값 반환 → 스냅샷과 일치
    E->>L: 7. transfer(보증금) → Active
    alt 잔금일에 근저당이 설정된 경우
        G->>R: 4'. updateRights(newHash) → RightsChanged
        T->>E: 5'. release()
        E-->>T: 6'. revert("rights changed")
        T->>E: 7'. refund()
        E->>T: 예치금 전액 환불, Cancelled
    end
```

조건 확인(5–6)과 지급(7)이 한 트랜잭션 안에서 원자적으로 실행됩니다. 그래서 "확인한 뒤 돈이 나가기 전에 권리가 바뀌는" 틈이 생기지 않습니다. 기존 절차의 시점 공백을 구조적으로 없앤 부분입니다.

### 8.3 트랜잭션 목록

| # | 호출자 → 호출 | 조건(modifier/require) | 상태 변화 |
| --- | --- | --- | --- |
| 1 | 등기소 → `Registry.registerProperty(id, rightsHash, seniorDebt)` | onlyRegistryOracle | 매물 권리 스냅샷 저장 |
| 2 | 국세청 → `Registry.setTaxArrears(landlord, flag)` | onlyTaxOracle | 체납 플래그 저장 |
| 3 | 중개사 → `Factory.createEscrow(...)` | 등록 중개사 | 임대인·임차인·보증금·날짜 고정. 생성 시점의 rightsHash를 스냅샷으로 저장, `Created` |
| 4 | 임대인·임차인 → `Escrow.sign()` | onlyParty | 서명 플래그 |
| 5 | HUG → `Escrow.approveGuarantee()` | onlyHUG | guaranteed = true |
| 6 | 임차인 → `Escrow.depositFunds(amount)` | onlyTenant, 양측 서명 완료 | 토큰 예치, 전액이면 `Funded` |
| 7 | 주민센터 → `Escrow.confirmOpposability(time)` | onlyCivilOracle | 대항력 발생 시각 기록 |
| 8 | 누구나 → `Escrow.release()` | `Funded`, 권리 불변, 체납 없음, 보증 승인, 대항력 확보, 오라클 생존 신호 10분 이내 | 임대인에게 지급, `Active` |
| 9 | 등기소 → `Registry.updateRights(id, newHash, debt)` | onlyRegistryOracle | `RightsChanged` 이벤트 |
| 10 | 누구나 → `Escrow.refund()` | `Funded` 또는 Created에서 권리 변동, 보증 거절, 또는 B+7일까지 미예치 | 임차인에게 환불, `Cancelled` |
| 11 | 임대인 → `Escrow.depositReturn()` | `Active`, 만기 전후 | 반환금 예치 |
| 12 | 임차인 → `Escrow.confirmMoveOut()` | 반환금 예치 완료 | 임차인에게 반환, `Closed` |
| 13 | HUG → `Escrow.subrogate()` | `Active`, 만기+30일 초과, 미예치 | HUG 자금으로 임차인에게 지급, 구상채권 기록, `Subrogated` |

8번과 10번은 누구나 호출할 수 있습니다. 돈이 가는 곳은 컨트랙트가 조건으로 정하므로, 호출자가 누구인지는 결과에 영향을 주지 않기 때문입니다.

### 8.4 이벤트 정의

앱과 기관 시스템은 체인을 폴링하지 않고 이벤트를 구독합니다. 강의자료의 Events처럼 상태가 바뀔 때마다 로그를 남겨, 오프체인 시스템이 즉시 반응하게 합니다.

| 이벤트 | 발생 컨트랙트 | 주요 파라미터(indexed 포함) | 구독자 → 동작 |
| --- | --- | --- | --- |
| `PropertyRegistered` | Registry | id, rightsHash, seniorDebt | 중개사 포털 → 매물 노출 |
| `RightsChanged` | Registry | id, oldHash, newHash, receiptNo | 임차인 앱 → 즉시 알림, HUG → 위험 등급 갱신 |
| `TaxArrearsSet` | Registry | landlord, flag | HUG → 보증 심사 반영 |
| `Heartbeat` | Registry | oracle, timestamp | 모니터링 → 오라클 정지 감지 |
| `EscrowCreated` | Factory | id, escrow, landlord, tenant, deposit | 앱 → 계약 화면 생성, 은행 → 예치 안내 |
| `Deposited` | Escrow | from, amount, total | 임대인 앱 → 예치 현황 표시 |
| `OpposabilityConfirmed` | Escrow | effectiveAt | 앱 → 지급 가능 시각 표시 |
| `GuaranteeApproved` | Escrow | certHash | 임차인 앱 → 보증서 표시 |
| `Released` | Escrow | landlord, amount | 은행 → 임대인 토큰 상환(원화 입금) 안내 |
| `Refunded` | Escrow | tenant, amount, reason | 임차인 앱 → 환불 사유 표시 |
| `Closed` / `Subrogated` | Escrow | amount, (hug) | HUG → 보증 종료 또는 구상 절차 개시 |

### 8.5 오라클 인터페이스

오라클은 시스템의 신뢰가 실제로 매달리는 지점입니다. 그래서 "늦게 오거나 멈추면 지급하지 않는" 쪽(fail-safe)으로 설계했습니다.

| 항목 | 설계 |
| --- | --- |
| 감지 방식 | 기관 시스템의 변경 데이터(CDC) 또는 내부 메시지 큐를 어댑터가 구독한다. 등기는 **등기 완료가 아닌 접수 시점**에 반영한다. 권리의 순위가 접수 순서로 정해지기 때문이다 |
| 메시지 서명 | 기관 HSM에 보관된 키로 EIP-712 형식 서명. 어떤 기관이 언제 무엇을 기록했는지 부인할 수 없다 |
| 멱등성 | receiptNo(등기)·nonce(그 외)가 단조 증가해야만 반영된다. 재전송은 무시되고, 순서가 뒤바뀐 메시지는 거부된다 |
| 지연 목표 | 접수 후 5분 이내 체인 반영(설계 목표) |
| 생존 신호 | 각 오라클은 5분마다 `Heartbeat`를 보낸다. `release()`는 등기소·국세청의 마지막 생존 신호가 10분을 넘으면 revert된다. 오라클이 멈춘 동안 생긴 변동을 놓치지 않기 위해서다 |
| 검증 경로 | 임차인은 등기부를 받아 rightsHash를 직접 계산하고 체인 값과 대조할 수 있다(7.2) |

등기소 오라클이 체인에 보내는 메시지 예시입니다. 원문은 어댑터 내부에서만 쓰고, 체인에는 해시와 수치만 올라갑니다.

```json
{
  "type": "RightsUpdate",
  "propertyId": "0x5f1c...e9a2",
  "receiptNo": 48211,
  "receivedAt": "2027-03-02T14:12:09+09:00",
  "encumbrances": [
    { "kind": "MORTGAGE", "maxAmount": 150000000, "receiptNo": 48211 }
  ],
  "seniorDebt": 150000000,
  "rightsHash": "0xa7d4...03bc",
  "signature": "EIP-712 signature by registry oracle key"
}
```

### 8.6 컨트랙트 코드

강의자료 BloodDonation 예제와 같은 방식으로, 세 컨트랙트(Registry, Factory, Escrow)를 모두 적었습니다. 토큰 전송 전에 상태를 먼저 바꾸는 Checks-Effects-Interactions 순서를 지켜 Re-entrancy 공격을 막습니다.

```solidity
// SPDX-License-Identifier: MIT
// File: SafeJeonse.sol (설계 검증용 발췌, 미감사)
pragma solidity ^0.8.20;

interface IERC20 {
    function transfer(address to, uint256 v) external returns (bool);
    function transferFrom(address from, address to, uint256 v) external returns (bool);
}

/// 기관 오라클이 갱신하는 매물별 권리 상태
contract PropertyRegistry {
    struct Property {
        bytes32 rightsHash;
        uint256 seniorDebt;
        uint64  lastReceiptNo;
        bool    eligible;          // HUG 보증 가능 여부
        bool    exists;
    }

    address public immutable registryOracle;   // 등기소
    address public immutable taxOracle;        // 국세청
    address public immutable hug;              // 보증기관
    mapping(bytes32 => Property) public props;
    mapping(address => bool) public taxArrears;
    mapping(address => uint64) public lastBeat;   // 오라클별 마지막 생존 신호

    event PropertyRegistered(bytes32 indexed id, bytes32 rightsHash, uint256 seniorDebt);
    event RightsChanged(bytes32 indexed id, bytes32 oldHash, bytes32 newHash, uint64 receiptNo);
    event TaxArrearsSet(address indexed landlord, bool flag);
    event Heartbeat(address indexed oracle, uint64 at);

    modifier only(address who) { require(msg.sender == who, "unauthorized"); _; }

    constructor(address _registry, address _tax, address _hug) {
        registryOracle = _registry; taxOracle = _tax; hug = _hug;
    }

    function registerProperty(bytes32 id, bytes32 h, uint256 debt, uint64 receiptNo)
        external only(registryOracle)
    {
        require(!props[id].exists, "exists");
        props[id] = Property(h, debt, receiptNo, false, true);
        emit PropertyRegistered(id, h, debt);
    }

    function updateRights(bytes32 id, bytes32 h, uint256 debt, uint64 receiptNo)
        external only(registryOracle)
    {
        Property storage p = props[id];
        require(p.exists && receiptNo > p.lastReceiptNo, "stale");   // 순서·멱등성 보장
        emit RightsChanged(id, p.rightsHash, h, receiptNo);
        p.rightsHash = h; p.seniorDebt = debt; p.lastReceiptNo = receiptNo;
    }

    function setTaxArrears(address landlord, bool flag) external only(taxOracle) {
        taxArrears[landlord] = flag;
        emit TaxArrearsSet(landlord, flag);
    }

    function setEligibility(bytes32 id, bool ok) external only(hug) {
        props[id].eligible = ok;
    }

    function heartbeat() external {
        require(msg.sender == registryOracle || msg.sender == taxOracle, "unauthorized");
        lastBeat[msg.sender] = uint64(block.timestamp);
        emit Heartbeat(msg.sender, uint64(block.timestamp));
    }

    /// 등기소·국세청 오라클이 모두 10분 안에 생존 신호를 보냈는가
    function isFresh() external view returns (bool) {
        return block.timestamp - lastBeat[registryOracle] <= 10 minutes
            && block.timestamp - lastBeat[taxOracle] <= 10 minutes;
    }
}

/// 등록 중개사만 에스크로를 만들 수 있고, 매물당 진행 중 계약은 하나
contract EscrowFactory {
    PropertyRegistry public immutable registry;
    IERC20 public immutable krw;
    address public immutable hug;
    address public immutable civilOracle;
    address public immutable admin;              // 컨소시엄 다중서명 지갑
    mapping(address => bool) public brokers;
    mapping(bytes32 => address) public activeEscrow;
    mapping(address => bool) public isEscrow;     // 앱은 여기 등록된 에스크로만 신뢰

    event EscrowCreated(bytes32 indexed id, address escrow, address landlord,
                        address tenant, uint256 deposit);

    constructor(PropertyRegistry _r, IERC20 _krw, address _hug, address _civil, address _admin) {
        registry = _r; krw = _krw; hug = _hug; civilOracle = _civil; admin = _admin;
    }

    function setBroker(address b, bool ok) external {
        require(msg.sender == admin, "unauthorized");
        brokers[b] = ok;
    }

    function createEscrow(bytes32 id, address landlord, address tenant, uint256 deposit,
                          uint64 balanceDate, uint64 endDate, bytes32 docHash)
        external returns (address)
    {
        require(brokers[msg.sender], "not broker");
        (, , , bool eligible, bool exists) = registry.props(id);
        require(exists && eligible, "not eligible");
        require(!registry.taxArrears(landlord), "tax arrears");
        address cur = activeEscrow[id];
        require(cur == address(0) || JeonseEscrow(cur).isFinished(), "active contract exists");

        JeonseEscrow e = new JeonseEscrow(registry, krw, hug, civilOracle, id,
                                          landlord, tenant, deposit, balanceDate, endDate, docHash);
        activeEscrow[id] = address(e);
        isEscrow[address(e)] = true;
        emit EscrowCreated(id, address(e), landlord, tenant, deposit);
        return address(e);
    }
}

/// 계약 1건의 보증금을 보관하고 조건부로 집행
contract JeonseEscrow {
    enum State { Created, Funded, Active, Closed, Expired, Cancelled, Subrogated }
    enum RefundReason { RightsChanged, NotFunded, GuaranteeRejected }

    PropertyRegistry public immutable registry;
    IERC20  public immutable krw;
    address public immutable hug;
    address public immutable civilOracle;
    bytes32 public immutable propertyId;
    address public immutable landlord;
    address public immutable tenant;
    uint256 public immutable deposit;
    uint64  public immutable createdAt;
    uint64  public immutable balanceDate;
    uint64  public immutable endDate;
    bytes32 public immutable docHash;          // 계약서 PDF 해시
    bytes32 public immutable rightsSnapshot;   // 계약 시점 권리관계

    uint256 public funded;
    uint64  public opposableAt;                // 대항력 발생 시각(0 = 미발생)
    bool public landlordSigned;
    bool public tenantSigned;
    bool public guaranteed;
    bool public guaranteeRejected;
    bool public returnDeposited;
    State public state;

    event Signed(address indexed party);
    event Deposited(address indexed from, uint256 amount, uint256 total);
    event OpposabilityConfirmed(uint64 effectiveAt);
    event GuaranteeApproved(bytes32 certHash);
    event Released(address indexed landlord, uint256 amount);
    event Refunded(address indexed tenant, uint256 amount, RefundReason reason);
    event ReturnDeposited(uint256 amount);
    event Closed(uint256 amount);
    event Subrogated(address indexed hug, uint256 amount);

    modifier only(address who) { require(msg.sender == who, "unauthorized"); _; }
    modifier inState(State s) { require(state == s, "bad state"); _; }

    constructor(PropertyRegistry _r, IERC20 _krw, address _hug, address _civil, bytes32 _id,
                address _landlord, address _tenant, uint256 _deposit,
                uint64 _balanceDate, uint64 _endDate, bytes32 _docHash) {
        registry = _r; krw = _krw; hug = _hug; civilOracle = _civil; propertyId = _id;
        landlord = _landlord; tenant = _tenant; deposit = _deposit;
        balanceDate = _balanceDate; endDate = _endDate; docHash = _docHash;
        createdAt = uint64(block.timestamp);
        (bytes32 h, , , , ) = _r.props(_id);
        rightsSnapshot = h;
        state = State.Created;
    }

    // ---------- 계약 체결 ----------
    function sign() external inState(State.Created) {
        if (msg.sender == landlord) landlordSigned = true;
        else if (msg.sender == tenant) tenantSigned = true;
        else revert("unauthorized");
        emit Signed(msg.sender);
    }

    function expire() external inState(State.Created) {
        require(!(landlordSigned && tenantSigned), "signed");
        require(block.timestamp > createdAt + 7 days, "too early");
        state = State.Expired;                       // 서명 전에는 예치금이 없다
    }

    function depositFunds(uint256 v) external only(tenant) inState(State.Created) {
        require(landlordSigned && tenantSigned, "not signed");
        require(funded + v <= deposit, "over deposit");
        funded += v;                                 // Effects
        if (funded == deposit) state = State.Funded;
        emit Deposited(msg.sender, v, funded);
        require(krw.transferFrom(tenant, address(this), v), "transfer failed");   // Interaction
    }

    // ---------- 기관 입력 ----------
    function confirmOpposability(uint64 effectiveAt) external only(civilOracle) {
        require(state == State.Created || state == State.Funded, "bad state");
        opposableAt = effectiveAt;
        emit OpposabilityConfirmed(effectiveAt);
    }

    function approveGuarantee(bytes32 certHash) external only(hug) {
        guaranteed = true;
        emit GuaranteeApproved(certHash);
    }

    function rejectGuarantee() external only(hug) { guaranteeRejected = true; }

    // ---------- 지급 / 환불 ----------
    function release() external inState(State.Funded) {
        require(registry.isFresh(), "oracle stale");
        (bytes32 h, , , , ) = registry.props(propertyId);
        require(h == rightsSnapshot, "rights changed");
        require(!registry.taxArrears(landlord), "tax arrears");
        require(guaranteed, "no guarantee");
        require(opposableAt != 0 && block.timestamp >= opposableAt, "not opposable");
        state = State.Active;
        emit Released(landlord, deposit);
        require(krw.transfer(landlord, deposit), "transfer failed");
    }

    function refund() external {
        require(state == State.Created || state == State.Funded, "bad state");
        (bytes32 h, , , , ) = registry.props(propertyId);
        RefundReason reason;
        if (h != rightsSnapshot) reason = RefundReason.RightsChanged;
        else if (guaranteeRejected) reason = RefundReason.GuaranteeRejected;
        else if (state == State.Created && block.timestamp > balanceDate + 7 days)
            reason = RefundReason.NotFunded;
        else revert("no refund condition");

        uint256 amt = funded;
        funded = 0;
        state = State.Cancelled;
        emit Refunded(tenant, amt, reason);
        require(krw.transfer(tenant, amt), "transfer failed");
    }

    // ---------- 만기 ----------
    function depositReturn() external only(landlord) inState(State.Active) {
        require(!returnDeposited, "already");
        returnDeposited = true;
        emit ReturnDeposited(deposit);
        require(krw.transferFrom(landlord, address(this), deposit), "transfer failed");
    }

    function confirmMoveOut() external only(tenant) inState(State.Active) {
        require(returnDeposited, "not deposited");
        state = State.Closed;
        emit Closed(deposit);
        require(krw.transfer(tenant, deposit), "transfer failed");
    }

    function subrogate() external only(hug) inState(State.Active) {
        require(!returnDeposited && block.timestamp > endDate + 30 days, "not due");
        state = State.Subrogated;                    // HUG는 임대인에 대한 구상채권 취득
        emit Subrogated(hug, deposit);
        require(krw.transferFrom(hug, tenant, deposit), "transfer failed");
    }

    function isFinished() external view returns (bool) {
        return state == State.Closed || state == State.Expired
            || state == State.Cancelled || state == State.Subrogated;
    }
}
```

코드에서 확인할 설계 포인트는 다섯 가지입니다.

- **등록된 에스크로만 신뢰**: `isEscrow`에 없는 주소는 앱이 보여주지 않는다. 가짜 에스크로를 이용한 사기를 막는다.
- **이중 계약 방지**: `activeEscrow`로 한 매물에 진행 중인 계약을 하나만 허용한다. 한 집을 여러 임차인에게 동시에 전세 놓는 수법을 막는다(단일 세대 기준).
- **Checks-Effects-Interactions**: 모든 토큰 전송은 상태 변경과 이벤트 뒤에 실행된다. 강의자료의 Re-entrancy 공격을 막는다.
- **오라클 fail-safe**: `release()`는 `isFresh()`가 거짓이면 실패한다. 오라클이 멈춰도 돈이 잘못 나가지 않는다.
- **순서 보장**: `updateRights()`는 접수번호가 커질 때만 반영된다. 재전송이나 순서가 뒤바뀐 메시지는 무시된다.

## 9. Edge Case

실제 전세 계약은 정상 경로대로만 흘러가지 않습니다. 아래 표는 주요 예외 상황과 처리 방식입니다. "구현됨"은 8.6 코드에 들어 있는 것이고, "확장"은 같은 패턴으로 추가할 함수입니다.

| 상황 | 위험 | 처리 방식 | 구현 |
| --- | --- | --- | --- |
| 잔금일까지 미예치 | 예치금이 묶임 | B+7일 이후 `refund()` (NotFunded) | 구현됨 |
| 보증 거절 | 보증 없는 계약 진행 | HUG `rejectGuarantee()` 후 `refund()` | 구현됨 |
| 오라클 중단 | 변동을 놓친 채 지급 | `isFresh()`가 거짓이면 `release()` 실패. 복구 후 재시도 | 구현됨 |
| 계약금만 낸 뒤 한쪽이 해제 | 민법상 계약금 규칙 미반영 | 임차인 해제: 계약금을 임대인에게 지급. 임대인 해제: 임대인이 같은 금액을 예치하면 임차인에게 배액 지급 | 확장 `cancelByTenant()`, `cancelByLandlord()` |
| 기간 중 주택 매매(임대인 변경) | 반환 의무자가 바뀜 | 대항력 있는 임차인이면 새 소유자가 임대인 지위를 승계한다. 등기소의 소유권 이전 확인 + 새 소유자 서명으로 landlord 주소 교체 | 확장 `assumeLease()` (landlord를 가변 변수로) |
| 기간 중 근저당 추가 | 임차인 불안 | 이미 대항력·확정일자로 선순위이므로 돈은 움직이지 않는다. `RightsChanged` 알림과 HUG 위험 등급만 갱신 | 이벤트로 처리 |
| 계약 갱신·보증금 증액 | 증액분은 새 확정일자 기준 순위 | 만기를 연장하고, 증액분은 새 스냅샷으로 같은 `release` 조건을 다시 거친다 | 확장 `renew(newEnd, extra)` |
| 합의 후 중도 해지 | 만기 전 반환 절차 없음 | 양측 서명으로 endDate를 당기고 만기 반환 흐름을 탄다 | 확장 `mutualTerminate()` |
| 반환금 예치 후 임차인이 퇴거 확인을 안 함 | 임대인 돈이 묶임 | 주민센터 오라클의 전출 기록이 있으면 확인 없이 반환한다 | 확장 `confirmMoveOutByRecord()` |
| 오라클 오기록 | 잘못된 지급·환불 | 지급 전이면 정정 트랜잭션으로 바로잡는다. 지급 후에는 되돌릴 수 없으므로, 서명 기록으로 책임 기관을 특정해 컨소시엄 규약에 따라 배상한다 | 거버넌스(10장) |

확장 함수들도 원칙은 같습니다. 상태를 먼저 바꾸고, 기관 기록 또는 양측 서명을 조건으로 걸고, 돈은 정해진 주소로만 보냅니다.

## 10. Security & Governance

블록체인은 "기록된 뒤의 위변조"를 막을 뿐입니다. 키, 오라클, 코드, 운영 규칙은 따로 지켜야 합니다.

| 영역 | 위협 | 대책 |
| --- | --- | --- |
| 합의·노드 | 일부 기관 노드 장애·답합 | QBFT 검증 노드 5개(은행, HUG, 등기 운영기관, 주민센터 운영기관, 국세청). n ≥ 3f+1 조건에 따라 1개 노드 장애·악의적 행동까지 견딘다 |
| 접근 제어 | 권한 없는 주소의 기록 | 함수별 `only(...)` modifier. 오라클 주소 교체는 컨소시엄 다중서명(3-of-5)과 48시간 타임락을 거친다. 8.6 코드는 단순화를 위해 immutable로 두었다 |
| 기관 키 | 오라클 키 탈취 후 "변동 없음" 위장 | 키는 HSM에 보관한다. 기관 내부에서도 2-of-3 서명을 거친 메시지만 제출한다. 임차인이 등기부로 해시를 직접 대조하는 경로(7.2)가 마지막 방어선이다 |
| 사용자 지갑 | 키 분실·피싱 | 은행 KYC와 연동된 앱 내 지갑을 쓴다. 분실 시 본인 인증으로 복구한다. 앱은 `isEscrow`에 등록된 컨트랙트에만 서명을 허용한다 |
| 컨트랙트 버그 | 보증금 동결·탈취 | 외부 감사와 형식 검증을 거친다. 프록시 업그레이드는 쓰지 않는다. 새 버전은 새 Factory로 배포하고, 진행 중인 계약은 기존 코드로 끝까지 간다. 관리자 키 하나로 돈을 옮길 수 있는 경로를 없애기 위해서다 |
| 긴급 정지 | 사고 대응 중 추가 피해 | 다중서명으로 `release()`만 멈출 수 있다. `refund()`·반환·대위변제는 멈추지 않는다. 정지해도 임차인 돈이 나가는 길은 막히지 않는다 |
| 개인정보 | 해시 역추적 | ownerIdHash는 단순 해시가 아닌, 등기소 비밀키로 만든 HMAC으로 만든다. 주민번호처럼 경우의 수가 작은 값은 단순 해시로는 전수 대입으로 복원되기 때문이다 |
| 운영 규약 | 책임 공백 | 컨소시엄 협약으로 노드 운영 비용 분담, 오라클 오기록 배상 책임, 신규 참여 기관 승인 절차를 정한다. 운영 주체 불분명으로 실패한 TradeLens의 교훈을 반영한 항목이다 |

## 11. Fictional Example

가상의 전세 계약 한 건으로, 정상 거래, 잔금일 근저당 설정 시도, 만기 미반환 세 가지가 각각 어떻게 처리되는지 보여줍니다. 모든 주소와 인물은 가상입니다.

### 11.1 설정

임차인 김민수는 서울의 한 빌라를 보증금 2억 원, 계약 기간 2년으로 계약하려 합니다. 계약금은 2,000만 원, 잔금일은 2027-03-02입니다.

| 엔티티 | 가상 주소 |
| --- | --- |
| 임차인 김민수 | 0x7A1c…3f02 |
| 임대인 박정호 | 0x4B9e…11d7 |
| 공인중개사 | 0x2C40…a8e1 |
| HUG | 0x9D03…c65b |
| 등기소 오라클 | 0x15Fa…0b9c |
| 주민센터 오라클 | 0x6E21…d4a0 |
| JeonseEscrow(이 계약) | 0x83Bd…27e4 |

### 11.2 시나리오 A: 정상 거래

1. 등기소가 매물을 등록한다. 선순위 채권은 0원이다. 국세청은 박정호의 체납 없음을 기록한다.
2. 중개사가 JeonseEscrow를 배포한다. 두 당사자가 서명하고, HUG가 보증을 승인한다.
3. 김민수가 계약금 2,000만 원, 잔금일에 1억 8,000만 원을 예치한다. 상태는 `Funded`가 된다.
4. 김민수가 3월 2일 전입신고를 하고, 주민센터 오라클이 대항력 발생 시각 3월 3일 0시를 기록한다.
5. 3월 3일 `release()`가 모든 조건을 통과한다. 2억 원이 박정호에게 지급되고 상태는 `Active`가 된다.
6. 2029년 만기에 박정호가 반환금을 예치하고, 김민수가 퇴거를 확인하면 2억 원이 돌아온다. 상태는 `Closed`가 된다.

### 11.3 시나리오 B: 잔금일 근저당 설정 시도

1. 1–3단계는 A와 같다.
2. 박정호가 잔금일 당일 저축은행에서 1억 5,000만 원 대출을 받고 근저당을 설정한다. 기존 절차라면 이 근저당이 다음 날 생기는 김민수의 대항력보다 앞선다.
3. 등기소 오라클이 `updateRights()`를 호출해 rightsHash가 바뀌고 `RightsChanged` 이벤트가 발생한다. 김민수 앱에 알림이 간다.
4. 다음 날 `release()`는 `rights changed`로 revert된다. 박정호는 보증금을 받을 수 없다.
5. 김민수가 `refund()`를 호출해 예치한 2억 원을 돌려받는다. 상태는 `Cancelled`가 된다.

강의자료 예제의 "사고 시 원인과 책임 주체 식별"도 여기서 드러납니다. 근저당 설정 시각과 기록 주체(등기소 오라클 주소)가 체인에 남아, 누가 언제 권리관계를 바꿨는지 제3자도 검증할 수 있습니다.

### 11.4 시나리오 C: 만기 미반환

A의 5단계 이후 박정호가 만기일까지 반환금을 예치하지 않았다고 가정합니다. 만기 30일 후 HUG가 `subrogate()`를 호출해 김민수에게 2억 원을 지급하고, 박정호에 대한 구상채권이 체인에 기록됩니다. 김민수는 청구서를 내거나 소송을 할 필요가 없습니다.

## 12. Expectation & Limitation

SafeJeonse는 보증금이 임대인에게 넘어가는 조건을 코드로 강제해 시점 공백형 사기를 막습니다. 다만 오라클과 거버넌스라는 블록체인 밖의 문제는 남습니다.

**기대효과**

- 권리 변동·체납·대항력을 잔금 시점에 한 번에, 자동으로 확인한다.
- 조건이 깨지면 예치금이 임차인에게 돌아간다. 돈을 돌려받기 위한 소송이 필요 없다.
- 만기 미반환 시 대위변제가 정해진 날짜에 실행된다.
- 모든 기록에 기록 주체의 서명이 남아, 사고 시 책임 소재가 분명해진다.

**한계**

- **오라클 문제**: 체인은 오라클이 기록한 것만 알고, 현실의 등기 자체를 막지는 못한다. 기관 시스템과 체인 사이의 지연이 짧아야 한다.
- **거버넌스**: 컨소시엄 운영 주체가 불분명하면 참여가 저조할 수 있다. TradeLens(2022년 종료)가 대표적인 사례다.
- **법적 효력**: 예금토큰의 법적 지위와 스마트 컨트랙트 집행을 계약상 의무 이행으로 인정하는 제도가 필요하다.
- **채택 현실**: 강의자료가 지적한 대로 스마트 컨트랙트의 실제 채택은 아직 미미하다. 임대인이 에스크로 방식을 받아들일 유인(예: 보증료 할인)이 필요하다.
