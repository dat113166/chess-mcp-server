"""Test có chạy Stockfish thật — tự bỏ qua nếu máy không có Stockfish."""
from pathlib import Path

import pytest


@pytest.fixture(scope="module")
def cs_engine(cs):
    if not Path(cs.STOCKFISH_PATH).exists():
        pytest.skip(f"không có Stockfish ở {cs.STOCKFISH_PATH}")
    return cs


SCHOLAR = '[White "An"]\n[Black "Binh"]\n[Result "1-0"]\n\n1. e4 e5 2. Bc4 Nc6 3. Qh5 Nf6 4. Qxf7# 1-0'


def test_scholar_mate_bat_duoc_sai_lam(cs_engine):
    kq = cs_engine.phan_tich_van_co(SCHOLAR, 10)
    assert "3...Nf6??" in kq
    assert "Sai lầm nghiêm trọng" in kq and "bị chiếu bí sau 1" in kq
    assert "Đen (Binh): 1 sai lầm nghiêm trọng" in kq
    assert "Nên đi: 3..." in kq
    assert "4.Qxf7#" not in kq  # nước chiếu bí là nước tốt nhất, không bị đánh dấu


def test_engine_duoc_dung_lai(cs_engine):
    cs_engine.phan_tich_the_co("rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1", 8)
    engine_1 = cs_engine._engine
    cs_engine.phan_tich_van_co("1. d4 d5 2. c4 e6", 8)
    assert cs_engine._engine is engine_1


def test_engine_chet_thi_tu_mo_lai(cs_engine):
    import os
    cs_engine.phan_tich_the_co("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1", 6)
    cu = cs_engine._engine
    os.kill(cu.protocol.transport.get_pid(), 9)
    kq = cs_engine.phan_tich_the_co("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1", 6)
    assert kq.startswith("Nước tốt nhất")
    assert cs_engine._engine is not cu


def test_van_dai_hop_le(cs_engine):
    opera = (
        "1. e4 e5 2. Nf3 d6 3. d4 Bg4 4. dxe5 Bxf3 5. Qxf3 dxe5 6. Bc4 Nf6 7. Qb3 Qe7 "
        "8. Nc3 c6 9. Bg5 b5 10. Nxb5 cxb5 11. Bxb5+ Nbd7 12. O-O-O Rd8 13. Rxd7 Rxd7 "
        "14. Rd1 Qe6 15. Bxd7+ Nxd7 16. Qb8+ Nxb8 17. Rd8#"
    )
    kq = cs_engine.phan_tich_van_co(opera, 10)
    assert "17 nước" in kq and "kết quả 1-0" in kq  # kết quả tự suy ra khi PGN không ghi tiêu đề
    assert kq.count("\n- Trắng") == 1 and kq.count("\n- Đen") == 1
    assert len(kq.splitlines()) <= 4 + 1 + cs_engine.SO_DONG_LOI_TOI_DA + 1 + 4
