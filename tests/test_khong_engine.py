"""Các test không cần Stockfish."""
import chess
import chess.engine
import pytest

SCHOLAR = "1. e4 e5 2. Bc4 Nc6 3. Qh5 Nf6 4. Qxf7# 1-0"


# --- bắt lỗi đầu vào: trả về câu báo lỗi, không ném exception ---------------
@pytest.mark.parametrize("ten_tool", ["ve_ban_co", "nuoc_di_hop_le", "phan_tich_the_co"])
def test_fen_sai_cu_phap(cs, ten_tool):
    kq = getattr(cs, ten_tool)("khong phai fen")
    assert kq.startswith("Lỗi:") and "FEN" in kq


def test_fen_thieu_vua(cs):
    kq = cs.nuoc_di_hop_le("8/8/8/8/8/8/8/8 w - - 0 1")
    assert kq.startswith("Lỗi:") and "thiếu vua" in kq


def test_ve_ban_co_cho_phep_the_co_bai_tap(cs):
    # Vẽ được cả thế không có vua (giáo viên hay vẽ sơ đồ bài tập)
    assert "Lượt" in cs.ve_ban_co("8/8/8/8/8/8/8/8 w - - 0 1")
    assert "Lượt: Trắng đi" in cs.ve_ban_co()


def test_kiem_tra_nuoc_di(cs):
    assert cs.kiem_tra_nuoc_di(chess.STARTING_FEN, "Ke5").startswith("Lỗi:")
    assert cs.kiem_tra_nuoc_di("khong phai fen", "e4").startswith("Lỗi:")
    assert "hợp lệ" in cs.kiem_tra_nuoc_di(chess.STARTING_FEN, "e2e4")  # UCI cũng được
    fen = "r1bqkbnr/pppp1ppp/2n5/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR w KQkq - 4 4"
    assert "CHIẾU BÍ" in cs.kiem_tra_nuoc_di(fen, "Qxf7")


def test_nuoc_di_mo_ho(cs):
    fen = "4k3/8/8/8/8/8/4K3/R6R w - - 0 1"  # hai xe cùng tới d1
    assert "mơ hồ" in cs.kiem_tra_nuoc_di(fen, "Rd1")


@pytest.mark.parametrize("do_sau", [0, 99, "abc"])
def test_do_sau_sai(cs, do_sau):
    assert cs.phan_tich_van_co(SCHOLAR, do_sau).startswith("Lỗi: độ sâu")
    assert cs.phan_tich_the_co(chess.STARTING_FEN, do_sau).startswith("Lỗi: độ sâu")


@pytest.mark.parametrize("pgn, mau", [
    ("", "chưa nhập PGN"),
    ("1. e4 e5 2. Ke3 Qh4", "2.Ke3 (Trắng)"),
    ("1. e4 e5 2. Nf3 Ke5", "2...Ke5 (Đen)"),
    ('[FEN "sai"]\n\n1. e4', "FEN trong tiêu đề"),
    ('[Event "x"]\n\n', "không có nước đi"),
])
def test_pgn_sai(cs, pgn, mau):
    kq = cs.phan_tich_van_co(pgn)
    assert kq.startswith("Lỗi:") and mau in kq


def test_ket_thuc_van(cs):
    sau_scholar = "r1bqkb1r/pppp1Qpp/2n2n2/4p3/2B1P3/8/PPPP1PPP/RNB1K1NR b KQkq - 0 4"
    assert "Ván đã kết thúc: 1-0" in cs.nuoc_di_hop_le(sau_scholar)


# --- hàm tính điểm / phân loại ----------------------------------------------
@pytest.mark.parametrize("mat, ky_hieu", [
    (0, None), (49, None), (50, "?!"), (99, "?!"), (100, "?"), (299, "?"), (300, "??"), (5000, "??"),
])
def test_phan_loai(cs, mat, ky_hieu):
    kq = cs._phan_loai(mat)
    assert (kq[1] if kq else None) == ky_hieu


def test_diem_so_quy_doi_chieu_bi(cs):
    assert cs._diem_so(chess.engine.Cp(35)) == 35
    assert cs._diem_so(chess.engine.Cp(5000)) == 1000
    assert cs._diem_so(chess.engine.Mate(3)) == 1000
    assert cs._diem_so(chess.engine.Mate(-2)) == -1000
    assert cs._diem_so(chess.engine.Mate(0)) == -1000      # bên tới lượt đã bị chiếu bí
    assert cs._diem_so(chess.engine.MateGiven) == 1000    # bên vừa đi đã chiếu bí


def test_ghi_diem(cs):
    assert cs._ghi_diem(chess.engine.Cp(-148)) == "-1.48"
    assert cs._ghi_diem(chess.engine.Mate(2)) == "chiếu bí sau 2"
    assert cs._ghi_diem(chess.engine.Mate(-1)) == "bị chiếu bí sau 1"
    assert cs._ghi_diem(chess.engine.MateGiven) == "đã chiếu bí"


def test_giai_doan(cs):
    assert cs._giai_doan(chess.Board()) == "khai cuộc"
    trung = chess.Board()
    trung.fullmove_number = 20
    assert cs._giai_doan(trung) == "trung cuộc"
    tan = chess.Board("4k3/pp3ppp/8/8/8/8/PPP2PPP/3RK3 w - - 0 30")
    assert cs._giai_doan(tan) == "tàn cuộc"


def test_do_chinh_xac(cs):
    assert cs._do_chinh_xac_nuoc(30, 30) == pytest.approx(100, abs=0.01)
    assert cs._do_chinh_xac_nuoc(0, -1000) < 20
    assert cs._do_chinh_xac_nuoc(0, 50) == pytest.approx(100, abs=0.01)  # tăng điểm không bị trừ
