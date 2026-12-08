# tools/

Các script đo lường, không thuộc vào đường chạy của một run. Tất cả chạy qua `uv run`.

## Vẽ expression (không mạng, không platform)

| Script | Đo gì |
|---|---|
| `perf_workload.py` | Profile của `ExpressionBuilder` trên catalog **giả** — nhanh, không đọc đĩa, không mạng |
| `perf_real.py` | Cùng workload nhưng trên catalog **thật** trong `cache/` |
| `draw_fingerprint.py` | Hash của mọi câu trả lời của tầng catalog dưới seed cố định. Chạy trước và sau một thay đổi: hai output phải **giống hệt**, nghĩa là thay đổi đó không dịch chuyển một field id nào |
| `bench_pool.py` | Throughput của builder theo số worker |
| `bench_pool_cached.py` | Worker scaling khi giữ archive của scope mở trong mỗi worker (prototype) |
| `bench_pool_lean.py` | Worker scaling và bộ nhớ với lean cache |
| `bench_worker_pool.py` | Throughput của worker pool thật (`AlphaWorker` thật, model thật) |
| `bench_regions.py` | Chi phí draw theo từng scope, để kiểm một region có đại diện cho các region còn lại không |
| `bench_scope_mem.py` | Bộ nhớ decode của một scope, mỗi scope một tiến trình sạch |
| `bench_worker_mem.py` | Bộ nhớ của worker khi giữ archive cache mở |
| `bench_lean_mem.py` | Handle mở + cột draw-id đã decode của lean cache, trên toàn bộ scope |

## Mô hình ngôn ngữ

Các script này gọi Ollama hoặc một API tương thích. Chúng **tiêu token thật** — chạy khi cần trả lời một câu hỏi cụ thể, đừng chạy hàng loạt.

| Script | Đo gì |
|---|---|
| `bench_llm_tokens.py` | Prompt eval vs token generation, qua HTTP API trực tiếp |
| `bench_llm_think.py` | Chi phí LLM tách theo cái thực sự được sinh: thinking trace, `think=False`, trần `num_predict` |
| `bench_llm_equiv.py` | Tham số request nào giữ được văn bản tương đương, và nhanh hơn bao nhiêu |
| `bench_llm_equiv2.py` | Cùng câu hỏi, nhưng gate kiểm trên **artifact cuối** (sau trim và fallback) |
| `bench_llm_quality.py` | Chất lượng: in ra text thật của từng cấu hình để đọc, không phải đoán |
| `bench_llm_waste.py` | Model mô tả có thực sự được dùng, hay câu trả lời bị vứt đi |
| `bench_llm_pool.py` | Throughput của hai call mỗi alpha dưới worker pool thật |

## Quy ước

- Mọi script đặt `sys.path` để import được `Functions` từ repo root.
- Script đo bộ nhớ dùng `ru_maxrss`: nó là đỉnh lịch sử và không bao giờ giảm, nên một tiến trình sạch cho mỗi scope.
- Script gọi mạng cần `.env` (email, password) trừ khi nó chạy hoàn toàn offline.
