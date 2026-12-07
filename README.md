# Chess MCP Server

MCP server cung cấp cho Claude các công cụ phân tích cờ vua, dùng thư viện
`python-chess` và engine Stockfish. Viết như một bài thực hành để hiểu cách
Model Context Protocol hoạt động.

## Tính năng

Năm tool, chia hai nhóm:

**Không cần engine:**
- `ve_ban_co(fen)` — vẽ bàn cờ ra dạng ký tự
- `nuoc_di_hop_le(fen)` — liệt kê mọi nước đi hợp lệ
- `kiem_tra_nuoc_di(fen, nuoc_di)` — kiểm tra một nước có hợp lệ không, có ăn quân / chiếu / chiếu bí không

**Cần Stockfish:**
- `phan_tich_the_co(fen, do_sau)` — trả về nước tốt nhất và đánh giá thế cờ
- `phan_tich_van_co(pgn, do_sau=12)` — phân tích cả ván từ PGN: liệt kê các nước
  thiếu chính xác (?!, tụt ≥ 0.5 tốt), sai lầm (?, ≥ 1 tốt), sai lầm nghiêm trọng
  (??, ≥ 3 tốt) kèm điểm trước → sau và nước lẽ ra nên đi; cuối có tóm tắt mỗi bên
  (số lỗi, centipawn mất trung bình, độ chính xác kiểu Lichess, giai đoạn hay sai).
  Dùng để lấy số liệu viết nhận xét học sinh lớp cờ vua.

Engine Stockfish được mở một lần và dùng lại cho mọi lần gọi (tự mở lại nếu bị
tắt). Nhập sai FEN / PGN / nước đi thì tool trả về câu báo lỗi tiếng Việt.

Ví dụ `phan_tich_van_co` với ván Scholar's mate:

```
Ván: Trắng (An) – Đen (Binh) | kết quả 1-0 | 4 nước | độ sâu 12
Điểm tính theo góc nhìn bên vừa đi (+ là có lợi, đơn vị: tốt).

Các nước đáng chú ý (3):
- 2.Bc4?! (Trắng, khai cuộc) Thiếu chính xác: +0.50 → -0.13. Nên đi: 2.Nf3.
- 3.Qh5?! (Trắng, khai cuộc) Thiếu chính xác: +0.29 → -0.36. Nên đi: 3.Nf3.
- 3...Nf6?? (Đen, khai cuộc) Sai lầm nghiêm trọng: +0.36 → bị chiếu bí sau 1. Nên đi: 3...g6.

Tóm tắt:
- Trắng (An): 0 sai lầm nghiêm trọng, 0 sai lầm, 2 thiếu chính xác | mất trung bình 32 cp/nước, độ chính xác ~88% | hay sai ở khai cuộc (2/2 lỗi).
- Đen (Binh): 1 sai lầm nghiêm trọng, 0 sai lầm, 0 thiếu chính xác | mất trung bình 362 cp/nước, độ chính xác ~63% | hay sai ở khai cuộc (1/1 lỗi).
```

## Cài đặt

```bash
pip install "mcp[cli]" python-chess
```

Tải Stockfish ở [stockfishchess.org/download](https://stockfishchess.org/download/),
giải nén vào thư mục `stockfish/` cạnh file server. Nếu tên file `.exe` khác
hoặc để chỗ khác, sửa dòng `STOCKFISH_PATH` trong file server hoặc đặt biến môi
trường `STOCKFISH_PATH`.

## Chạy thử

```bash
mcp dev chess-server.py
```

Mở link Inspector hiện ra để test từng tool.

## Kiểm thử

```bash
pip install pytest
python -m pytest tests
```

Các test cần engine tự bỏ qua nếu không tìm thấy Stockfish.

## Cắm vào Claude Desktop

Sửa file config (Settings → Developer → Edit Config):

```json
{
  "mcpServers": {
    "co-vua": {
      "command": "python",
      "args": ["D:/projects/mcp-server/chess-server/chess-server.py"]
    }
  }
}
```

Sửa server xong (thêm tool mới) phải tắt hẳn rồi mở lại Claude Desktop để nạp lại.
