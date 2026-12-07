"""
Server MCP cờ vua — cung cấp cho Claude các công cụ phân tích thế cờ.
Chạy: python chess-server.py
"""
import atexit
import functools
import io
import logging
import math
import os
import re
import threading
from pathlib import Path

import chess
import chess.engine
import chess.pgn
from mcp.server.fastmcp import FastMCP

# Tạo server, đặt tên để nhận diện trong Claude
mcp = FastMCP("co-vua")

# python-chess tự ghi log lỗi khi đọc PGN sai; ta đã báo lỗi bằng câu tiếng Việt
logging.getLogger("chess.pgn").setLevel(logging.CRITICAL)

# Đường dẫn tới Stockfish. SỬA lại cho đúng máy bạn:
#   Windows: r"C:\stockfish\stockfish.exe"
#   Linux/Mac đã cài qua apt/brew: "/usr/games/stockfish" hoặc "stockfish"
#   Mặc định: tìm trong thư mục stockfish/ nằm cạnh file này, nên chuyển
#   cả thư mục chess-server sang chỗ khác vẫn chạy được.
#   Có thể ghi đè bằng biến môi trường STOCKFISH_PATH.
STOCKFISH_PATH = os.environ.get("STOCKFISH_PATH") or str(
    Path(__file__).parent / "stockfish" / "stockfish-windows-x86-64-avx2.exe"
)

# Ngưỡng phân loại nước đi theo độ tụt điểm (centipawn, 100 = 1 tốt)
NGUONG_THIEU_CHINH_XAC = 50
NGUONG_SAI_LAM = 100
NGUONG_SAI_LAM_NANG = 300
# Điểm bị kẹp trong [-GIOI_HAN_DIEM, +GIOI_HAN_DIEM] khi tính độ tụt, để một
# thế chiếu bí (quy đổi ±10000) không làm số liệu trung bình bị lệch quá mức.
GIOI_HAN_DIEM = 1000
DIEM_CHIEU_BI = 10000
# Giới hạn độ dài kết quả và độ dài ván phân tích
SO_DONG_LOI_TOI_DA = 12
SO_NUA_NUOC_TOI_DA = 300
DO_SAU_TOI_DA = 25


class LoiDauVao(ValueError):
    """Lỗi do người dùng đưa dữ liệu sai — trả về câu báo lỗi thay vì exception."""


def _bat_loi(ham):
    """Bọc tool: lỗi đầu vào / lỗi engine thành câu báo lỗi tiếng Việt."""

    @functools.wraps(ham)
    def boc(*args, **kwargs):
        try:
            return ham(*args, **kwargs)
        except LoiDauVao as e:
            return f"Lỗi: {e}"
        except FileNotFoundError:
            return (f"Lỗi: không tìm thấy Stockfish ở '{STOCKFISH_PATH}'. "
                    "Hãy tải Stockfish và sửa STOCKFISH_PATH.")
        except (chess.engine.EngineError, chess.engine.EngineTerminatedError) as e:
            return f"Lỗi: engine Stockfish gặp sự cố ({e}). Thử gọi lại."

    return boc


# ---------------------------------------------------------------------------
# Engine dùng chung: mở một lần, dùng lại cho mọi lần gọi
# ---------------------------------------------------------------------------
_engine = None
_khoa_engine = threading.Lock()


def _dong_engine() -> None:
    """Đóng engine (gọi khi server thoát hoặc khi engine bị lỗi)."""
    global _engine
    if _engine is not None:
        try:
            _engine.quit()
        except Exception:
            pass  # engine đã chết thì thôi
        _engine = None


# Luồng nền của SimpleEngine không phải daemon: Python chờ nó kết thúc TRƯỚC khi
# chạy atexit, nên phải đóng engine sớm hơn bằng threading._register_atexit
# (cách concurrent.futures cũng dùng). Thiếu hàm này thì lùi về atexit.
if hasattr(threading, "_register_atexit"):
    threading._register_atexit(_dong_engine)
else:
    atexit.register(_dong_engine)


def _phan_tich(board: chess.Board, do_sau: int) -> dict:
    """Gọi Stockfish phân tích một thế cờ. Mở engine lười; nếu engine đã chết
    thì mở lại và thử thêm một lần."""
    global _engine
    with _khoa_engine:
        for lan_thu in range(2):
            if _engine is None:
                _engine = chess.engine.SimpleEngine.popen_uci(STOCKFISH_PATH)
            try:
                return _engine.analyse(board, chess.engine.Limit(depth=do_sau))
            except chess.engine.EngineTerminatedError:
                _dong_engine()
                if lan_thu == 1:
                    raise
    raise AssertionError("không tới được đây")


# ---------------------------------------------------------------------------
# Hàm phụ đọc đầu vào
# ---------------------------------------------------------------------------
_MO_TA_TRANG_THAI = [
    (chess.STATUS_NO_WHITE_KING, "thiếu vua Trắng"),
    (chess.STATUS_NO_BLACK_KING, "thiếu vua Đen"),
    (chess.STATUS_TOO_MANY_KINGS, "thừa vua"),
    (chess.STATUS_TOO_MANY_WHITE_PIECES, "Trắng quá 16 quân"),
    (chess.STATUS_TOO_MANY_BLACK_PIECES, "Đen quá 16 quân"),
    (chess.STATUS_PAWNS_ON_BACKRANK, "có tốt ở hàng 1 hoặc hàng 8"),
    (chess.STATUS_OPPOSITE_CHECK, "bên không tới lượt lại đang bị chiếu"),
    (chess.STATUS_TOO_MANY_CHECKERS, "vua bị quá nhiều quân chiếu cùng lúc"),
]


def _doc_fen(fen: str, can_hop_le: bool = True) -> chess.Board:
    """Đọc FEN thành bàn cờ. Sai thì ném LoiDauVao với lời giải thích."""
    fen = (fen or "").strip()
    if not fen:
        raise LoiDauVao("chưa nhập FEN.")
    try:
        board = chess.Board(fen)
    except ValueError:
        raise LoiDauVao(
            f"FEN không đúng cú pháp: '{fen}'. FEN mẫu (thế khai cuộc): {chess.STARTING_FEN}"
        ) from None
    if can_hop_le and not board.is_valid():
        trang_thai = board.status()
        ly_do = [mo_ta for co, mo_ta in _MO_TA_TRANG_THAI if trang_thai & co]
        raise LoiDauVao(
            "FEN đúng cú pháp nhưng thế cờ không thể xảy ra"
            + (f" ({', '.join(ly_do)})." if ly_do else ".")
        )
    return board


def _kiem_tra_do_sau(do_sau: int) -> int:
    try:
        do_sau = int(do_sau)
    except (TypeError, ValueError):
        raise LoiDauVao(f"độ sâu phải là số nguyên, nhận được '{do_sau}'.") from None
    if not 1 <= do_sau <= DO_SAU_TOI_DA:
        raise LoiDauVao(f"độ sâu phải trong khoảng 1-{DO_SAU_TOI_DA}, nhận được {do_sau}.")
    return do_sau


def _doc_nuoc_di(board: chess.Board, nuoc_di: str) -> chess.Move:
    """Đọc nước đi dạng SAN (Nf3) hoặc UCI (g1f3). Sai thì ném LoiDauVao."""
    nuoc_di = (nuoc_di or "").strip()
    try:
        return board.parse_san(nuoc_di)
    except chess.AmbiguousMoveError:
        raise LoiDauVao(
            f"nước '{nuoc_di}' mơ hồ — có nhiều quân đi được, hãy ghi rõ (vd Nbd2, R1e2)."
        ) from None
    except ValueError:
        pass
    try:
        move = chess.Move.from_uci(nuoc_di)
        if move in board.legal_moves:
            return move
    except ValueError:
        pass
    raise LoiDauVao(f"'{nuoc_di}' không phải nước đi hợp lệ ở thế cờ này.")


def _doc_pgn(pgn: str) -> chess.pgn.Game:
    """Đọc PGN (ván đầu tiên). Sai thì ném LoiDauVao với lời giải thích."""
    if not (pgn or "").strip():
        raise LoiDauVao("chưa nhập PGN.")
    try:
        game = chess.pgn.read_game(io.StringIO(pgn))
    except Exception as e:  # python-chess hiếm khi ném, nhưng phòng hờ
        raise LoiDauVao(f"không đọc được PGN ({e}).") from None
    if game is None:
        raise LoiDauVao("không đọc được ván cờ nào trong PGN.")
    try:
        game.board()
    except ValueError:
        raise LoiDauVao(
            f"FEN trong tiêu đề PGN không hợp lệ: '{game.headers.get('FEN', '')}'."
        ) from None
    if game.errors:
        board = game.end().board()  # thế cờ ngay trước chỗ lỗi
        loi = str(game.errors[0])
        tim = re.search(r"san: '([^']*)'", loi)
        if tim:
            dau = (f"{board.fullmove_number}." if board.turn == chess.WHITE
                   else f"{board.fullmove_number}...")
            ben = "Trắng" if board.turn == chess.WHITE else "Đen"
            raise LoiDauVao(
                f"PGN có nước đi sai: {dau}{tim.group(1)} ({ben}) không hợp lệ hoặc sai ký hiệu "
                f"ở thế cờ đó. Kiểm tra lại ván từ nước này."
            )
        raise LoiDauVao(f"PGN có lỗi: {loi}.")
    if game.next() is None:
        raise LoiDauVao("PGN không có nước đi nào.")
    return game


# ---------------------------------------------------------------------------
# Hàm phụ tính điểm, phân loại — không cần engine
# ---------------------------------------------------------------------------
def _doc_diem(info) -> str:
    """Chuyển điểm số của engine thành lời giải thích dễ hiểu."""
    score = info["score"].white()
    if score.is_mate():
        n = score.mate()
        ai = "Trắng" if n > 0 else "Đen"
        return f"{ai} chiếu bí sau {abs(n)} nước"
    cp = score.score()  # centipawn: 100 = hơn 1 tốt
    loi = cp / 100
    if abs(loi) < 0.3:
        return f"Cân bằng ({loi:+.2f})"
    ai = "Trắng" if loi > 0 else "Đen"
    return f"{ai} lợi thế {abs(loi):.2f} tốt"


def _diem_so(score: chess.engine.Score) -> int:
    """Quy điểm (kể cả chiếu bí) ra centipawn: chiếu bí = ±10000, rồi kẹp ±1000."""
    cp = score.score(mate_score=DIEM_CHIEU_BI)
    return max(-GIOI_HAN_DIEM, min(GIOI_HAN_DIEM, cp))


def _ghi_diem(score: chess.engine.Score) -> str:
    """Ghi điểm theo góc nhìn một bên: +0.35, 'chiếu bí sau 2', 'bị chiếu bí'..."""
    if score.is_mate():
        m = score.mate()
        if m > 0:
            return f"chiếu bí sau {m}"
        if m < 0:
            return f"bị chiếu bí sau {-m}"
        return "đã chiếu bí" if score.score(mate_score=1) > 0 else "bị chiếu bí"
    return f"{score.score() / 100:+.2f}"


def _phan_loai(mat: int):
    """Phân loại theo độ tụt điểm (centipawn). Trả về (tên, ký hiệu) hoặc None."""
    if mat >= NGUONG_SAI_LAM_NANG:
        return ("Sai lầm nghiêm trọng", "??")
    if mat >= NGUONG_SAI_LAM:
        return ("Sai lầm", "?")
    if mat >= NGUONG_THIEU_CHINH_XAC:
        return ("Thiếu chính xác", "?!")
    return None


_GIA_TRI_QUAN = {chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9}


def _giai_doan(board: chess.Board) -> str:
    """Khai cuộc: tới nước 10. Tàn cuộc: tổng quân (trừ tốt, vua) cả hai bên ≤ 13
    (ví dụ mỗi bên còn xe + tượng). Còn lại là trung cuộc."""
    if board.fullmove_number <= 10:
        return "khai cuộc"
    vat_chat = sum(
        gia_tri * len(board.pieces(loai, mau))
        for loai, gia_tri in _GIA_TRI_QUAN.items()
        for mau in chess.COLORS
    )
    return "tàn cuộc" if vat_chat <= 13 else "trung cuộc"


def _ti_le_thang(cp: int) -> float:
    """Xác suất thắng (%) theo điểm, công thức Lichess."""
    return 50 + 50 * (2 / (1 + math.exp(-0.00368208 * cp)) - 1)


def _do_chinh_xac_nuoc(cp_truoc: int, cp_sau: int) -> float:
    """Độ chính xác (%) của một nước, công thức Lichess (giản lược)."""
    tut = max(0.0, _ti_le_thang(cp_truoc) - _ti_le_thang(cp_sau))
    return max(0.0, min(100.0, 103.1668 * math.exp(-0.04354 * tut) - 3.1669))


def _ky_hieu_nuoc(board: chess.Board, move: chess.Move) -> str:
    """Ghi nước kèm số thứ tự: '4.Qxf7#' hoặc '3...Nf6'."""
    so = board.fullmove_number
    dau = f"{so}." if board.turn == chess.WHITE else f"{so}..."
    return dau + board.san(move)


# ---------------------------------------------------------------------------
# Phân tích cả ván
# ---------------------------------------------------------------------------
def _cham_diem_the_co(board: chess.Board, do_sau: int):
    """Trả về (điểm PovScore, nước tốt nhất hoặc None) cho một thế cờ."""
    if board.is_checkmate():
        return chess.engine.PovScore(chess.engine.Mate(0), board.turn), None
    if board.is_game_over():
        return chess.engine.PovScore(chess.engine.Cp(0), board.turn), None
    info = _phan_tich(board, do_sau)
    pv = info.get("pv") or [None]
    return info["score"], pv[0]


def _danh_gia_tung_nuoc(game: chess.pgn.Game, do_sau: int) -> list:
    """Chấm từng nước trong ván. Mỗi phần tử là dict mô tả một nước."""
    board = game.board()
    cac_nuoc = list(game.mainline_moves())[:SO_NUA_NUOC_TOI_DA]

    # Chấm mỗi thế cờ đúng một lần: điểm "sau" nước i chính là điểm "trước" nước i+1
    the_co = [board.copy()]
    for move in cac_nuoc:
        board.push(move)
        the_co.append(board.copy())
    cham = [_cham_diem_the_co(b, do_sau) for b in the_co]

    ket_qua = []
    for i, move in enumerate(cac_nuoc):
        truoc_board = the_co[i]
        ben = truoc_board.turn
        diem_truoc = cham[i][0].pov(ben)
        diem_sau = cham[i + 1][0].pov(ben)
        nuoc_tot = cham[i][1]
        cp_truoc, cp_sau = _diem_so(diem_truoc), _diem_so(diem_sau)
        mat = 0 if move == nuoc_tot else max(0, cp_truoc - cp_sau)
        ket_qua.append({
            "ben": ben,
            "nuoc": _ky_hieu_nuoc(truoc_board, move),
            "nuoc_tot": _ky_hieu_nuoc(truoc_board, nuoc_tot) if nuoc_tot else None,
            "diem_truoc": diem_truoc,
            "diem_sau": diem_sau,
            "mat": mat,
            "chinh_xac": 100.0 if mat == 0 else _do_chinh_xac_nuoc(cp_truoc, cp_sau),
            "muc": _phan_loai(mat),
            "giai_doan": _giai_doan(truoc_board),
        })
    return ket_qua


def _ghi_chu_chieu_bi(n: dict) -> str:
    truoc, sau = n["diem_truoc"], n["diem_sau"]
    if sau.is_mate() and sau.score(mate_score=1) < 0 and not (
        truoc.is_mate() and truoc.score(mate_score=1) < 0
    ):
        return " — để đối thủ có đòn chiếu bí"
    if truoc.is_mate() and truoc.score(mate_score=1) > 0 and not (
        sau.is_mate() and sau.score(mate_score=1) > 0
    ):
        return " — bỏ lỡ đòn chiếu bí"
    return ""


def _dinh_dang_bao_cao(game: chess.pgn.Game, cac_nuoc: list, do_sau: int,
                       bi_cat: bool) -> str:
    h = game.headers
    ten = {chess.WHITE: h.get("White", "?"), chess.BLACK: h.get("Black", "?")}
    ten = {c: ("" if v in ("?", "") else f" ({v})") for c, v in ten.items()}
    ten_ben = {chess.WHITE: "Trắng", chess.BLACK: "Đen"}
    so_nuoc = (len(cac_nuoc) + 1) // 2
    ket_qua = h.get("Result", "*")
    cuoi = game.end().board()
    if ket_qua == "*" and cuoi.is_game_over():  # PGN không ghi kết quả nhưng ván đã xong
        ket_qua = cuoi.result()

    dong = [
        f"Ván: Trắng{ten[chess.WHITE]} – Đen{ten[chess.BLACK]} | kết quả {ket_qua}"
        f" | {so_nuoc} nước | độ sâu {do_sau}",
        "Điểm tính theo góc nhìn bên vừa đi (+ là có lợi, đơn vị: tốt).",
    ]
    if bi_cat:
        dong.append(f"(Ván dài, chỉ phân tích {SO_NUA_NUOC_TOI_DA} nửa nước đầu.)")

    bi_danh_dau = [n for n in cac_nuoc if n["muc"]]
    dong.append("")
    if not bi_danh_dau:
        dong.append("Không có nước nào tụt điểm đáng kể. Cả hai bên chơi chắc chắn.")
    else:
        hien = bi_danh_dau
        if len(hien) > SO_DONG_LOI_TOI_DA:  # giữ các lỗi nặng nhất, rồi xếp lại theo thứ tự ván
            nang_nhat = sorted(hien, key=lambda n: -n["mat"])[:SO_DONG_LOI_TOI_DA]
            giu = {id(n) for n in nang_nhat}
            hien = [n for n in bi_danh_dau if id(n) in giu]
        dong.append(f"Các nước đáng chú ý ({len(bi_danh_dau)}):")
        for n in hien:
            ten_muc, ky_hieu = n["muc"]
            nen_di = f" Nên đi: {n['nuoc_tot']}." if n["nuoc_tot"] else ""
            dong.append(
                f"- {n['nuoc']}{ky_hieu} ({ten_ben[n['ben']]}, {n['giai_doan']}) {ten_muc}: "
                f"{_ghi_diem(n['diem_truoc'])} → {_ghi_diem(n['diem_sau'])}"
                f"{_ghi_chu_chieu_bi(n)}.{nen_di}"
            )
        if len(bi_danh_dau) > len(hien):
            dong.append(f"  (lược bớt {len(bi_danh_dau) - len(hien)} nước nhẹ hơn)")

    dong.append("")
    dong.append("Tóm tắt:")
    for ben in (chess.WHITE, chess.BLACK):
        cua_ben = [n for n in cac_nuoc if n["ben"] == ben]
        if not cua_ben:
            continue
        loi = [n for n in cua_ben if n["muc"]]
        dem = {ten_muc: 0 for ten_muc in ("Sai lầm nghiêm trọng", "Sai lầm", "Thiếu chính xác")}
        for n in loi:
            dem[n["muc"][0]] += 1
        acpl = sum(n["mat"] for n in cua_ben) / len(cua_ben)
        chinh_xac = sum(n["chinh_xac"] for n in cua_ben) / len(cua_ben)
        if loi:
            theo_gd = {}
            for n in loi:
                theo_gd[n["giai_doan"]] = theo_gd.get(n["giai_doan"], 0) + 1
            gd, so = max(theo_gd.items(), key=lambda kv: kv[1])
            hay_sai = f"hay sai ở {gd} ({so}/{len(loi)} lỗi)"
        else:
            hay_sai = "không có lỗi đáng kể"
        dong.append(
            f"- {ten_ben[ben]}{ten[ben]}: {dem['Sai lầm nghiêm trọng']} sai lầm nghiêm trọng, "
            f"{dem['Sai lầm']} sai lầm, {dem['Thiếu chính xác']} thiếu chính xác | "
            f"mất trung bình {acpl:.0f} cp/nước, độ chính xác ~{chinh_xac:.0f}% | {hay_sai}."
        )
    return "\n".join(dong)


# ---------------------------------------------------------------------------
# Các tool
# ---------------------------------------------------------------------------
@mcp.tool()
@_bat_loi
def ve_ban_co(fen: str = chess.STARTING_FEN) -> str:
    """Vẽ bàn cờ ra dạng ký tự để xem trực quan.

    Args:
        fen: chuỗi FEN mô tả thế cờ. Bỏ trống = thế khai cuộc.
    """
    board = _doc_fen(fen or chess.STARTING_FEN, can_hop_le=False)
    luot = "Trắng đi" if board.turn == chess.WHITE else "Đen đi"
    return f"{board.unicode(empty_square='.')}\n\nLượt: {luot}"


@mcp.tool()
@_bat_loi
def nuoc_di_hop_le(fen: str) -> str:
    """Liệt kê tất cả nước đi hợp lệ trong một thế cờ.

    Args:
        fen: chuỗi FEN mô tả thế cờ hiện tại.
    """
    board = _doc_fen(fen)
    if board.is_game_over():
        return f"Ván đã kết thúc: {board.result()}"
    moves = [board.san(m) for m in board.legal_moves]
    return f"Có {len(moves)} nước hợp lệ: " + ", ".join(moves)


@mcp.tool()
@_bat_loi
def kiem_tra_nuoc_di(fen: str, nuoc_di: str) -> str:
    """Kiểm tra một nước đi và cho biết chuyện gì xảy ra sau đó.

    Args:
        fen: thế cờ hiện tại (FEN).
        nuoc_di: nước đi dạng SAN, ví dụ "Nf3", "exd5", "Qh4" (hoặc UCI "g1f3").
    """
    board = _doc_fen(fen)
    move = _doc_nuoc_di(board, nuoc_di)
    san = board.san(move)

    ket_qua = []
    if board.is_capture(move):
        ket_qua.append("ăn quân")
    board.push(move)
    if board.is_checkmate():
        ket_qua.append("CHIẾU BÍ — thắng luôn")
    elif board.is_check():
        ket_qua.append("chiếu tướng")
    if board.is_stalemate():
        ket_qua.append("hết nước đi — hòa")

    mo_ta = ", ".join(ket_qua) if ket_qua else "nước đi bình thường"
    return f"Nước {san} hợp lệ. Kết quả: {mo_ta}."


@mcp.tool()
@_bat_loi
def phan_tich_the_co(fen: str, do_sau: int = 15) -> str:
    """Dùng engine Stockfish phân tích thế cờ, trả về nước tốt nhất và đánh giá.

    Args:
        fen: thế cờ cần phân tích (FEN).
        do_sau: độ sâu tính toán (10-20). Càng cao càng chính xác nhưng chậm hơn.
    """
    board = _doc_fen(fen)
    do_sau = _kiem_tra_do_sau(do_sau)
    if board.is_game_over():
        return f"Ván đã kết thúc: {board.result()}"

    info = _phan_tich(board, do_sau)
    nuoc_tot = board.san(info["pv"][0])
    danh_gia = _doc_diem(info)
    return f"Nước tốt nhất: {nuoc_tot}. Đánh giá: {danh_gia}."


@mcp.tool()
@_bat_loi
def phan_tich_van_co(pgn: str, do_sau: int = 12) -> str:
    """Phân tích cả ván cờ từ PGN bằng Stockfish: tìm các nước thiếu chính xác,
    sai lầm, sai lầm nghiêm trọng của từng bên (kèm nước đúng lẽ ra nên đi) và
    tóm tắt độ chính xác, giai đoạn hay sai. Hợp để viết nhận xét học sinh.

    Args:
        pgn: ván cờ dạng PGN, có hoặc không có phần tiêu đề, ví dụ
            "1. e4 e5 2. Bc4 Nc6 3. Qh5 Nf6 4. Qxf7#".
        do_sau: độ sâu tính toán mỗi nước (8-16 là vừa). Ván 40 nước ở độ sâu 12
            mất khoảng vài chục giây.
    """
    do_sau = _kiem_tra_do_sau(do_sau)
    game = _doc_pgn(pgn)
    tong = len(list(game.mainline_moves()))
    cac_nuoc = _danh_gia_tung_nuoc(game, do_sau)
    return _dinh_dang_bao_cao(game, cac_nuoc, do_sau, bi_cat=tong > SO_NUA_NUOC_TOI_DA)


if __name__ == "__main__":
    mcp.run()
