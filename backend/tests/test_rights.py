"""rightsHash 규격(설계서 7.2) 단위 테스트. 체인이 필요 없다."""
import pytest

from app.rights import Enc, compute_rights_hash, hx, owner_id_hash, property_id, senior_debt

OWNER = bytes.fromhex("11" * 32)
ENCS = [Enc("MORTGAGE", 150_000_000, 2), Enc("SEIZURE", 5_000, 3)]

# contracts/test/RightsHash.t.sol 과 같은 골든 벡터. 한쪽 인코딩이 바뀌면 둘 중 하나가 깨진다.
GOLDEN_HASH = "0x97133e33f84b7c44a082b63de77119eaac62594e597b8c01258c4a9f02ec176b"
GOLDEN_PID = "0x01fb69dd18128ac5e2c0f8993b60c207d1dfe3ab7f1b04b724a5b1cab67f9d26"


def test_golden_vector_matches_solidity():
    assert hx(compute_rights_hash("1101-2026-000001", OWNER, 3, ENCS)) == GOLDEN_HASH
    assert hx(property_id("1101-2026-000001")) == GOLDEN_PID


def test_encumbrance_order_does_not_matter():
    assert compute_rights_hash("X", OWNER, 3, ENCS) == compute_rights_hash("X", OWNER, 3, list(reversed(ENCS)))


@pytest.mark.parametrize(
    "change",
    [
        lambda: compute_rights_hash("Y", OWNER, 3, ENCS),  # 등기번호
        lambda: compute_rights_hash("X", bytes.fromhex("22" * 32), 3, ENCS),  # 소유자 이전
        lambda: compute_rights_hash("X", OWNER, 4, ENCS),  # 어떤 신규 접수든
        lambda: compute_rights_hash("X", OWNER, 3, ENCS[:1]),  # 권리 감소
        lambda: compute_rights_hash("X", OWNER, 3, ENCS + [Enc("MORTGAGE", 1, 4)]),  # 권리 증가
        lambda: compute_rights_hash("X", OWNER, 3, [Enc("MORTGAGE", 150_000_001, 2), ENCS[1]]),  # 금액 변경
    ],
)
def test_any_change_alters_hash(change):
    assert change() != compute_rights_hash("X", OWNER, 3, ENCS)


def test_hash_has_no_timestamp_dependence():
    assert compute_rights_hash("X", OWNER, 3, ENCS) == compute_rights_hash("X", OWNER, 3, ENCS)


def test_senior_debt_counts_mortgages_only():
    assert senior_debt(ENCS) == 150_000_000


def test_owner_hash_is_keyed_hmac():
    a = owner_id_hash("secret-a", "DEMO-OWNER-001")
    assert len(a) == 32
    assert a != owner_id_hash("secret-b", "DEMO-OWNER-001")  # 키가 없으면 재계산 불가
    assert a != owner_id_hash("secret-a", "DEMO-OWNER-002")


def test_unknown_kind_rejected():
    with pytest.raises(ValueError):
        compute_rights_hash("X", OWNER, 3, [Enc("UNKNOWN", 1, 1)])


def test_bad_owner_hash_length_rejected():
    with pytest.raises(ValueError):
        compute_rights_hash("X", b"\x01", 3, [])
