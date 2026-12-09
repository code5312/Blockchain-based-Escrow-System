# 보안 분석 요약 (단계 1)

> 데모 프로젝트이며 외부 감사를 받지 않았다. 아래는 자동 도구와 테스트로 확인한 범위다.

## 1. 정적 분석 (slither 0.11.6)

설정: `slither.config.json` (`lib`, `test`, `script` 경로 제외, `timestamp`·`unused-return` 탐지기 제외). 재현: `cd contracts && ../.venv/Scripts/slither.exe . --config-file ../slither.config.json`

| 결과 | 수 | 판정 | 조치 |
|---|---|---|---|
| `arbitrary-send-erc20` (High) | 3 | 오탐. `from`은 항상 `only(...)`로 보장된 `msg.sender` | **코드 수정**: `transferFrom(msg.sender, …)`로 의도 명시 (CHANGES C18) |
| `uninitialized-local` (`refund().reason`) | 1 | 모든 분기가 대입 또는 revert하는 오탐이나, enum 기본값 0 = `RightsChanged`라 수정 시 위험 | **코드 수정**: `_refundReason()` 리팩터링 (C19) |
| `incorrect-equality` (`isFresh`) | 1 | 의도된 센티널(`lastBeat == 0`) | 소스에 억제 주석과 근거 |
| `unused-return` | 7 | 튜플에서 `rightsHash` 등 필요한 필드만 쓰는 의도된 사용 | 탐지기 제외 |
| `timestamp` | 10 | 모든 시간 창이 분~일 단위(Heartbeat TTL 10분이 가장 짧다). 채굴자·검증자의 수 초 조작은 결과를 바꾸지 못한다 | 탐지기 제외 |

**최종: 탐지 0건** (제외한 두 탐지기의 근거는 위 표).

## 2. 테스트로 확인한 속성

| 속성 | 방법 |
|---|---|
| 설계서 11장 시나리오 A(정상), B(잔금일 근저당 → release 실패 → refund), C(만기 미반환 → 대위변제) | `Scenarios.t.sol` |
| 8.1 상태 전이 전부와 8.3 트랜잭션 표의 조건 | `Scenarios`, `Fixes`, `Access` |
| Heartbeat 만료 시 release 실패, 복구 후 성공, 경계값 | `Oracle`, `Fuzz` |
| updateRights 순서 역전·재전송 거부, EIP-712 서명 위변조·재전송·타입 혼동 거부 | `Oracle`, `Fuzz` |
| 권한 없는 주소의 모든 제한 함수 호출 거부, 종료 상태에서 모든 함수 거부 | `Access` |
| 재진입(ERC-777식 훅을 가진 악성 토큰 + 악성 임차인/임대인 컨트랙트) | `Reentrancy` |
| 불변식: 컨트랙트 토큰 잔액 == 상태가 가리키는 금액, 종료 상태 흡수성, 토큰 보존, 예치 한도 | `Invariants` (256 runs × depth 96) |
| 확장 6종과 갱신 중 종료 시 증액 예치분 환급 | `Extensions` |

### 테스트가 실제로 결함을 잡는지 (변이 검증)

테스트가 통과하는 것만으로는 충분하지 않아, 소스에 의도적으로 버그를 넣고 테스트가 실패하는지 확인했다(확인 후 원복).

| 주입한 버그 | 잡은 테스트 |
|---|---|
| `refund()`에서 상태 변경을 전송 뒤로 이동(CEI 위반) | `Reentrancy` — 처음에는 **통과해 버렸다**. 에스크로에 잉여 토큰이 없으면 이중 지급이 잔액 부족으로 실패해 버그가 가려졌기 때문. 잉여 토큰을 미리 넣도록 테스트를 강화한 뒤 실패로 바뀜 |
| 종료 시 갱신 예치분 환급 누락 | 불변식, `Extensions` |
| `refund()`가 `funded`를 0으로 만들지 않음 | 불변식 |
| `subrogate()`가 상태를 갱신하지 않음 | 시나리오 C, `Extensions`, 불변식 |
| `release()`가 권리 변동을 무시 | 시나리오 B |
| `release()`가 오라클 stale을 무시 | `Oracle`, `Fixes` |

불변식 테스트도 처음에는 **Cancelled에만 도달**해 사실상 공허했다(Active 한 번도 미도달). 다단계 경로를 유도하는 핸들러로 바꿔 Active, Closed, Subrogated, 갱신 완료, 임대인 승계 모두 도달함을 확인했다(`cache/invariant_reach.log`로 집계).

## 3. 남은 위험

CHANGES.md 4절 "알려진 한계" 참조. 핵심은 (1) 오라클 신뢰, (2) 임대인 주소와 소유자의 온체인 미연결, (3) 다중서명·타임락·긴급 정지 미구현, (4) 외부 감사·형식 검증 미실시이다.
