# Agent Task — Migrate Data Field Cache from NPZ to TXT + mmap

> Project: Brain-Alpha-API (or the current repository opened in Cursor)  
> Scope: cache chứa tên/ID các data field dạng string.  
> Mode: **Analyze → Propose → Wait for explicit approval → Implement → Verify.**

## 1. Vai trò và mục tiêu

Bạn là Python Software Engineer chuyên về data storage, memory management và refactoring. Hãy khảo sát kiến trúc thực tế của project, sau đó đề xuất chuyển **cache tên data field** từ `.npz` sang `.txt` UTF-8 kết hợp `mmap` của Python Standard Library.

Mục tiêu:

- Giảm overhead lưu trữ string cố định của NumPy nếu có; không giả định TXT luôn nhỏ hơn NPZ nén.
- Cho phép đọc theo nhu cầu, không bắt buộc nạp toàn bộ danh sách vào RAM.
- Không thêm dependency cho backend cache mới.
- Giữ nguyên nội dung, thứ tự, số lượng, duplicate và hành vi nghiệp vụ của hệ thống hiện tại.
- Không thay đổi logic lấy data field từ API, filtering, sampling, sinh Alpha, backtest hoặc các quy trình không liên quan.
- Đảm bảo cache có thể cập nhật, phục hồi và rollback an toàn.

**Quy tắc bắt buộc:** Giai đoạn đầu chỉ phân tích read-only và lập kế hoạch. Không sửa code, test, config, lockfile, cache, không tạo file mới trong repository, không chạy migration và không xóa NPZ trước khi người dùng phê duyệt rõ ràng. Không tự động mở rộng phạm vi. Không commit nếu chưa được yêu cầu.

## 2. Phạm vi thay đổi

Chỉ chuyển các NPZ thực sự dùng để lưu tên/ID data field dạng string. Không chuyển toàn bộ NPZ trong project.

Nếu NPZ chứa nhiều key, array số, shape nhiều chiều, metadata, object hoặc cấu trúc lồng nhau, phải xác định semantics và đề xuất cách giữ lại từng thành phần. Không flatten, merge hoặc chuyển toàn bộ archive sang TXT một cách máy móc.

Các cache NumPy phục vụ ma trận, returns, Alpha, model, kết quả tối ưu hóa hoặc backtest nằm ngoài phạm vi. Không gỡ NumPy khỏi project nếu phần khác vẫn phụ thuộc nó.

## 3. Phase 1 — Audit kiến trúc hiện tại (read-only)

Đọc các tài liệu trong `Docs/`, README và config liên quan nếu tồn tại. Ưu tiên code, test và dữ liệu thực tế hơn mô tả trong tài liệu. Xác định git status, không làm mất thay đổi chưa commit của người dùng. Loại trừ `.git`, `.venv`, dependency, thư mục project tham chiếu và file lớn không liên quan khi tìm kiếm.

Có thể dùng lệnh read-only sau, điều chỉnh theo hệ điều hành và cấu trúc repo:

```bash
git status --short
rg -n --glob '*.py' 'savez|savez_compressed|np\.load|numpy\.load|\.npz|NpzFile' .
rg -n --glob '*.py' 'data_fields|datafields|field_cache|cache_key|cache_dir|mmap' .
rg --files --hidden -g '!**/.git/**' -g '!**/.venv/**' -g '*.npz'
```

Không kết luận dựa riêng vào kết quả grep; lần theo import, wrapper, alias, config, caller và test. Kiểm tra archive đại diện nếu được phép đọc; không tải dữ liệu từ API chỉ để audit và không in toàn bộ field list hoặc secret.

### 3.1. Những điều phải xác định

| Nội dung | Cần ghi nhận |
|---|---|
| Writer | File, class/function, dòng code tạo NPZ; nén hay không |
| Reader | File, class/function, dòng code đọc NPZ; tất cả caller |
| Schema | Key, dtype, shape, số lượng, độ dài UTF-8, duplicate, metadata |
| Cache key | Dataset, region, universe, delay, instrument type, phiên bản hoặc các chiều thực tế đang dùng |
| Lifecycle | Cache hit, miss, refresh, TTL, invalidation, lỗi và fallback |
| API contract | Kiểu trả về hiện tại: list, ndarray, set, iterator; ordering/indexing/mutation |
| Access pattern | Full scan, membership, random sampling/indexing, batch, frequency |
| Concurrency | Threads, processes, async, writer/reader đồng thời, lock hiện có |
| Storage | File naming, thư mục, symlink nếu có, filesystem, OS hỗ trợ |
| Scale | Số cache, tổng byte, số field mỗi cache, peak RSS nếu đã có số liệu |
| Tests | Tests hiện có, gaps và cách chạy bằng uv/project runner |

Khi chưa có bằng chứng, ghi `UNKNOWN` và nêu cách kiểm tra; không bịa tên file hoặc hàm.

### 3.2. Kiểm tra NPZ an toàn

Đây là snippet audit minh họa, không phải lệnh áp dụng cho mọi NPZ:

```python
import numpy as np

with np.load(path, allow_pickle=False) as archive:
    for key in archive.files:
        arr = archive[key]
        print(key, arr.dtype, arr.shape, arr.nbytes)
```

Chỉ mở array mục tiêu khi cần; NPZ nén có thể phải giải nén toàn bộ array đó. Nếu gặp object dtype cần pickle, dừng và ghi nhận. Không tự động bật `allow_pickle=True`. Nếu cần xử lý archive legacy đáng tin cậy có pickle, yêu cầu phê duyệt riêng và xác thực nguồn.

## 4. Kiến trúc mục tiêu

Sơ đồ dưới đây là thiết kế tham chiếu, **không khẳng định** project hiện có đúng các module này. Agent phải thay bằng sơ đồ thực tế trong báo cáo audit.

### Before — NPZ

```mermaid
flowchart TD
    A[Data field provider] --> B[Cache writer]
    B --> C[NPZ archive]
    C --> D[NumPy load array]
    D --> E[Existing consumers]
```

### After — TXT + mmap

```mermaid
flowchart TD
    A[Existing data field provider] --> B[Existing cache manager]
    B --> C[TXT writer: UTF-8 and atomic replace]
    C --> D[TXT cache snapshot]
    D --> E[Read-only mmap]
    E --> F[Streaming iterator or exact lookup]
    F --> G[Compatibility adapter if needed]
    G --> H[Existing consumers]
    B --> I[Existing cache key and refresh policy]
```

Tái sử dụng cache manager hiện có nếu hợp lý. Tách serialization/storage khỏi business logic. Không tạo thêm nhiều layer, abstraction hoặc đổi tên hàng loạt chỉ vì migration.

## 5. Định dạng TXT (storage contract)

- Encoding: UTF-8 strict, không BOM.
- Mỗi record là một field name/ID; mỗi dòng kết thúc bằng đúng một byte LF (`\n`, kể cả dòng cuối).
- File 0 byte biểu diễn danh sách rỗng hợp lệ nếu cache hiện tại cho phép empty cache.
- Không dùng header, delimiter CSV, JSON hoặc pickle trong file TXT chứa tên field.
- Không tự strip khoảng trắng, sort, deduplicate, lower-case hoặc Unicode-normalize.
- Giữ nguyên thứ tự và duplicate; giữ nguyên cache identity, grouping và metadata.
- Với field name rỗng hoặc có CR/LF/NUL: xác minh contract hiện tại. Thiết kế TXT thuần này giả định chúng không hợp lệ; nếu dữ liệu thực có chúng, báo blocker và đề xuất định dạng/escaping thay thế trước khi migrate. Không tự bỏ dữ liệu.
- Nếu NPZ chứa byte strings, xác nhận encoding gốc; decode strict theo encoding đã được xác minh. Không dùng `str(bytes)` vì tạo chuỗi dạng `b'...'`.
- Không dùng `errors="ignore"`, `errors="replace"` hoặc ép kiểu số/object thành string để che lỗi.

Ví dụ `fields.txt`:

```text
close
volume
returns
abnormal_return_earnings_release
```

File naming minh họa: `fields.npz` → `fields.txt`. Nếu có nhiều cache partition, giữ key/path mapping tương ứng. Nếu mỗi NPZ có nhiều group, đề xuất TXT riêng theo group hoặc cách tương thích đã được kiểm chứng. Không ghép chung gây collision hoặc mất metadata.

## 6. Reference implementation (tham khảo, chưa được phép áp dụng)

Code sau mô tả cách lưu và đọc một snapshot TXT đơn giản. Tên module và API phải phù hợp code hiện có sau audit; không copy nguyên xi nếu contract khác.

```python
import mmap
import os
import tempfile
from pathlib import Path
from collections.abc import Iterable, Iterator


def encode_field(field: str) -> bytes:
    if not isinstance(field, str):
        raise TypeError("Expected a string field name")
    if not field or any(c in field for c in ("\r", "\n", "\x00")):
        raise ValueError("Invalid field name for TXT cache")
    return field.encode("utf-8", errors="strict")


def write_fields(path: Path, fields: Iterable[str]) -> None:
    """Write a complete snapshot; never truncate a live mapped file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb", dir=path.parent,
            prefix=f".{path.name}.", suffix=".tmp", delete=False,
        ) as f:
            tmp_path = Path(f.name)
            for field in fields:
                f.write(encode_field(field) + b"\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, path)
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)


def iter_fields(path: Path) -> Iterator[str]:
    """Stream decoded field names from a read-only mapping."""
    with Path(path).open("rb") as f:
        if os.fstat(f.fileno()).st_size == 0:
            return
        with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as mm:
            while line := mm.readline():
                if not line.endswith(b"\n"):
                    raise ValueError("Incomplete TXT cache record")
                field = line[:-1].decode("utf-8", errors="strict")
                encode_field(field)  # Validate the storage contract.
                yield field


def contains_field(path: Path, field: str) -> bool:
    """Exact membership for a validated LF-delimited snapshot."""
    token = encode_field(field) + b"\n"
    with Path(path).open("rb") as f:
        if os.fstat(f.fileno()).st_size == 0:
            return False
        with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as mm:
            return mm[:len(token)] == token or mm.find(b"\n" + token) >= 0
```

Ghi chú triển khai:

- Chỉ dùng `contains_field()` trên snapshot đã được kiểm tra hợp lệ. Kiểm tra cả boundary đầu và cuối dòng để `close` không khớp `adj_close` hoặc `close_price`.
- File không tồn tại (`FileNotFoundError`) khác với file rỗng. Cache manager phải xử lý đúng semantics hiện tại; không biến lỗi đọc thành danh sách rỗng.
- Generator giữ file/mapping mở trong thời gian duyệt. Nếu dừng sớm, đảm bảo caller đóng generator (ví dụ `contextlib.closing`) hoặc dùng API reader dạng context manager.
- `mmap` sử dụng virtual memory và OS page cache; không phải zero-RAM. `list(iter_fields(path))`, `set(...)`, `mm[:]` và `mm.read()` toàn file sẽ tạo bản sao hoặc nạp dữ liệu vào Python.
- `mmap.find()` tìm tuyến tính O(file bytes), không phải O(1). Mở mapping cho từng lookup cũng có overhead. Nếu nhiều lookup, xem mục 7.
- `os.replace()` trên cùng filesystem tránh để reader nhìn thấy file đang ghi dở khi publish thành công. Không truncate/overwrite file đang mapped tại chỗ. `fsync` file không đồng nghĩa đảm bảo durability của directory entry khi mất điện; nếu cần crash durability, đánh giá thêm directory fsync trên POSIX và chính sách hiện có.
- Đoạn writer trên không cung cấp mutual exclusion giữa nhiều writer; nếu project có nhiều writer thì dùng lock hiện có hoặc đề xuất lock/versioning. Nếu quyền file đặc biệt cần giữ, xử lý và test trước khi publish.
- Trên Linux/POSIX, reader đang giữ mapping có thể tiếp tục đọc snapshot cũ sau replace. Trên Windows, replace có thể thất bại khi file còn mở/mapped; phải kiểm tra platform và chọn lifecycle/locking hoặc generation files thích hợp. Không xóa file live để ép replace.
- Reference code không tự xử lý TTL, multi-file transaction, checksum, fallback, logging hoặc metadata. Tích hợp theo kiến trúc thực tế thay vì giả định chúng không cần thiết.

## 7. Chọn chiến lược đọc theo workload thực tế

| Nhu cầu | Đề xuất | Chi phí/giới hạn |
|---|---|---|
| Duyệt tuần tự | `iter_fields()` với mmap | RAM Python thấp nếu không materialize |
| Lookup thỉnh thoảng | `mmap.find()` với line boundaries | O(file bytes) mỗi lookup |
| Lookup liên tục | Mapping persistent hoặc set nếu RAM cho phép | Mapping không đổi độ phức tạp tìm kiếm; set tốn RAM |
| Lấy field ngẫu nhiên theo index | TXT + offset index, nếu benchmark cho thấy cần | Thêm index và quy trình đồng bộ |
| API hiện tại cần list/ndarray | Adapter giữ nguyên API | Caller vẫn có thể dùng nhiều RAM |

Không bắt buộc chuyển consumer sang generator nếu điều đó làm đổi contract, random sampling hoặc reproducibility. Đặc biệt kiểm tra `len()`, indexing, slicing, `random.choice`, `np.random.choice`, shuffling, vectorized operations và seed.

### Optional: Offset index (chỉ khi audit chứng minh cần)

Nếu chọn sampling/indexing nhiều lần, đề xuất sidecar chứa byte offsets dạng `uint64` little-endian: N+1 offsets (gồm EOF), truy cập record i bằng `[offset[i]:offset[i+1]]`. Offset tính theo byte UTF-8, không phải số ký tự. Với 100.000 field, phần offsets khoảng 800.008 byte, chưa gồm metadata.

Dùng index memory-mapped nếu cần tránh Python list số nguyên. Xác minh index và TXT cùng generation; publish qua manifest/snapshot nhất quán nếu có nhiều file. Không tự triển khai tính năng này ở phase đầu nếu không có nhu cầu đã chứng minh.

## 8. Phase 2 — Kế hoạch migration và approval gate

Sau audit, lập bảng các file cụ thể cần đổi và lý do. Đề xuất thay đổi ít nhất có thể. Trình bày before/after Mermaid đúng code thực tế, các vấn đề tương thích, benchmark plan, rollback plan.

Quy trình dự kiến sau khi được duyệt:

1. Giữ NPZ nguyên vẹn. Tạo backend TXT mới và test riêng.
2. Đọc đúng key NPZ cũ với `allow_pickle=False`; xác thực dtype, shape, schema, encoding và nội dung. Không mặc định key là `arr_0`.
3. Chuyển từng record hợp lệ theo thứ tự sang TXT staging. Không sửa/xóa NPZ nguồn. Nếu schema không phù hợp, dừng phần đó và báo người dùng.
4. Đọc lại TXT bằng mmap; đối chiếu sequence chính xác với nguồn: số lượng, từng giá trị, thứ tự, duplicates, Unicode. Nếu dùng hash, dùng canonical UTF-8/LF đã xác thực và so sánh count; hash không thay cho kiểm tra schema/metadata.
5. Chỉ publish TXT hợp lệ; migration chạy lại không được tạo duplicate hay overwrite cache mới hơn. Nếu có target khác nội dung, cần quy tắc version/refresh rõ ràng hoặc dừng để xử lý conflict.
6. Cutover theo cơ chế version/flag hoặc cache manager hiện có đã được phê duyệt. Không fallback sang NPZ stale sau refresh. Nếu TXT hỏng, xử lý theo policy hiện tại và log rõ ràng; không fallback âm thầm.
7. Giữ NPZ cho rollback. Chỉ đề xuất xóa legacy sau khi verification đạt và người dùng phê duyệt cleanup riêng.

Nếu cache thực tế có thể rebuild từ nguồn với chi phí thấp, agent có thể so sánh rebuild với convert, nhưng không tự gọi API hoặc tăng chi phí mạng. Giữ nguyên TTL và cache version semantics; không tự làm mới timestamp làm thay đổi freshness.

### Rollback

Quay về reader/writer NPZ theo cơ chế đã được duyệt. Giữ backup NPZ và config tương thích. Nếu TXT đã được refresh sau cutover, NPZ backup có thể cũ: phải kiểm tra freshness, rebuild hoặc back-convert theo kế hoạch được duyệt; không coi đổi extension/flag là rollback an toàn tuyệt đối.

**DỪNG TẠI ĐÂY:** chỉ bắt đầu sửa code hoặc tạo cache mới khi người dùng phê duyệt kế hoạch bằng thông điệp rõ ràng. Nếu phát hiện blocker cần đổi scope hoặc thiết kế, xin duyệt lại trước khi tiếp tục.

## 9. Phase 3 — Tests sau approval

Dùng framework test hiện tại (pytest nếu project đã dùng), chạy qua `uv run` hoặc runner đã cấu hình. Không thêm dependency test nếu không cần.

| Test case | Kết quả yêu cầu |
|---|---|
| Round-trip NPZ → TXT | Nội dung và thứ tự giống nguồn |
| Unicode và tên dài | Khôi phục chính xác UTF-8, không truncation |
| Duplicate | Không mất hoặc tự thêm record |
| Empty cache / missing file | Phân biệt đúng semantics; không mmap file 0 byte |
| Invalid string, encoding, missing LF | Báo lỗi rõ ràng, không publish cache hỏng |
| Exact lookup | `close` không khớp `close_price`, `adj_close`; test đầu/cuối file |
| Multi-key / partition | Không lẫn dataset, region hoặc key |
| Refresh / TTL / invalidation | Hành vi tương đương hệ thống cũ |
| Interrupt/exception khi ghi | Snapshot cũ còn nguyên; dọn temp file khi có thể |
| Concurrency nếu có | Không đọc file đang ghi dở; lock/refresh đúng |
| Mapping lifecycle | Đóng file, generator, mapping; kiểm tra khi dừng duyệt sớm |
| Idempotence/conflict | Chạy lại an toàn, không ghi đè cache mới hơn |
| Integration | Existing consumers hoạt động; sampling/seed tương đương nếu có |
| Rollback | Đọc lại NPZ hợp lệ, có quy trình xử lý stale backup |

Các test phải chạy trên temp directory hoặc fixture tách biệt, không ghi lên cache production. Không báo PASS nếu chưa thực sự chạy test. Nếu project có Windows support, không dùng kết quả Linux để khẳng định Windows đã được kiểm chứng.

## 10. Phase 4 — Benchmark công bằng

Benchmark bằng dữ liệu field thật đại diện (nếu được phép), kèm dữ liệu giả lập có seed cố định để test scale. Giữ cùng sequence, kiểu trả về và workload. So sánh backend NPZ hiện tại (nén hay không đúng thực tế), TXT + mmap, và TXT đọc thông thường bằng buffered I/O để xác minh mmap thực sự có ích. Có thể dùng `time.perf_counter_ns()`, `os.stat().st_size` và peak RSS theo process bằng công cụ OS; không cần thêm package nếu không cần.

Đo riêng:

- Kích thước file (bytes), tổng cache size và overhead sidecar nếu có.
- Thời gian write, open, first record, full scan và materialize cùng kiểu output.
- Exact lookup hit đầu/giữa/cuối, miss; lookup lặp lại nếu có.
- Random access/batch nếu caller hiện tại sử dụng.
- Peak RSS/delta RSS trên process riêng; page-cache/shared pages có thể làm RSS khó diễn giải, ghi rõ phương pháp. `tracemalloc` chỉ phản ánh Python allocations, không thay thế peak RSS của mmap.
- Warm-cache và cold-cache nếu đo được an toàn; không gọi thao tác xóa OS page cache toàn hệ thống chỉ để benchmark. Nếu không kiểm soát cold-cache, ghi `not measured`.

Chạy lặp ít nhất 5 lần nếu khả thi; báo median, số lần chạy và môi trường. Không trộn chi phí tạo index, parse, decode hoặc materialize giữa các phương án. Không tuyên bố mmap luôn nhanh hơn buffered I/O hoặc TXT luôn nhỏ hơn NPZ compressed.

Bảng báo cáo (điền số liệu thật):

| Metric | NPZ hiện tại | TXT buffered | TXT + mmap | Nhận xét |
|---|---:|---:|---:|---|
| Disk bytes | TBD | TBD | TBD | |
| Write time | TBD | TBD | TBD | |
| Open/first record | TBD | TBD | TBD | |
| Full scan | TBD | TBD | TBD | |
| Exact lookup | TBD | TBD | TBD | |
| Materialized output | TBD | TBD | TBD | |
| Peak RSS | TBD | TBD | TBD | |

Tiêu chí chấp nhận: correctness và compatibility là bắt buộc; không có lỗi/loss dữ liệu hoặc regression nghiệp vụ. Mức cải thiện hiệu năng/dung lượng phải dựa trên số liệu thực tế, không tự đặt cam kết phần trăm. Nếu TXT + mmap không cải thiện workload mục tiêu hoặc gây regression đáng kể, báo trade-off và đề xuất không cutover cho tới khi người dùng quyết định.

## 11. Deliverables của agent

### Trước approval — chỉ báo cáo, không sửa file

1. Current architecture: sơ đồ actual NPZ flow và bảng file/function/caller có evidence (`path:line`).
2. Cache schema và access pattern thực tế; các giả định chưa xác minh.
3. Proposed architecture: sơ đồ TXT + mmap và mapping old API → new backend.
4. Danh sách chính xác file cần tạo/sửa; file không được động tới.
5. Migration/compatibility, concurrency, test, benchmark và rollback plan.
6. Risks/blockers, trade-offs, câu hỏi cần thiết và yêu cầu người dùng phê duyệt.

### Sau approval — chỉ thực hiện phạm vi đã duyệt

1. Tóm tắt diff, file đã sửa và lý do.
2. Kết quả test/benchmark thực chạy, lệnh tái lập và các test chưa chạy được.
3. Đối chiếu cache source/target, tình trạng NPZ backup, cutover và rollback.
4. Các hạn chế còn lại và bước cleanup cần phê duyệt riêng.

## 12. Prompt thực thi dành cho Cursor Agent

> Read this document as the migration specification. Start in read-only audit mode. Inspect the existing repository and trace the actual NPZ data-field cache end to end. Use available project analysis tools where relevant, but do not modify any source, cache, configuration, test, dependency, or Git state. Distinguish field-name string caches from numerical NPZ caches. Provide an evidence-based migration proposal to UTF-8 TXT + Python standard-library read-only mmap, preserving cache identity, sequence, metadata, caller contracts and existing refresh behavior. Explain whether mmap is appropriate for the actual access pattern and include tests, benchmarks, concurrency handling and rollback. Do not implement anything until I explicitly approve the proposed changes. Never fabricate results or delete legacy NPZ files without separate approval.

## 13. Tài liệu kỹ thuật chính thức

- Python `mmap`: https://docs.python.org/3/library/mmap.html
- Python `os.replace`, `fsync`, `fstat`: https://docs.python.org/3/library/os.html
- Python `tempfile`: https://docs.python.org/3/library/tempfile.html
- NumPy `load` và `allow_pickle`: https://numpy.org/doc/stable/reference/generated/numpy.load.html
- NumPy NPZ compression: https://numpy.org/doc/stable/reference/generated/numpy.savez_compressed.html

