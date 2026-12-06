# Hướng dẫn cài đặt Cursor — Python Audit, Knowledge Graph và AI Research (V3)

**Môi trường:** Ubuntu/Linux, Cursor, Python, Astral UV.  
**Mục tiêu:** Phân tích toàn bộ dự án Python, tìm lỗi tiềm tàng, kiểm tra logic, bảo mật, chất lượng kiểm thử và thiết lập bộ nhớ Knowledge Graph riêng cho từng dự án; bổ sung nghiên cứu Computer Science, AI, toán học và Agent Skills.  
**Cập nhật:** 06/12/2026.

> Fast-anything, Shrink-anything và rust-anything là công cụ tối ưu hiệu năng, rút gọn codebase và chuyển đổi ngôn ngữ, không thuộc quy trình điều tra lỗi bên dưới. Hướng dẫn cài đặt của chúng được giữ ở phụ lục (Fast-anything), Bước 18 (Shrink-anything) và Bước 19 (rust-anything) để tham khảo. Không cần tạo các project demo hoặc thư mục thử nghiệm trong quá trình cài đặt.

## Bước 1. Hiểu cách tổ chức công cụ

| Công cụ | Chức năng | Vị trí cài đặt |
|---|---|---|
| Analyzer | Static analysis, type checking, dead code | Global MCP |
| Python-checkup | Đánh giá chất lượng toàn dự án | Global MCP |
| Semgrep | Phát hiện lỗi và mẫu code nguy hiểm | Global MCP |
| MemoryGraph | Bộ nhớ Knowledge Graph lâu dài | Project MCP + database riêng |
| Origin | Quản lý và đọc thông tin repository | Tích hợp Cursor (nếu có) |
| CrossHair | Tìm phản ví dụ vi phạm điều kiện logic | UV project |
| Hypothesis | Tự sinh dữ liệu kiểm thử | UV project |
| Pytest | Chạy test | UV project |
| Pytest-cov | Đo coverage | UV project |
| Mutmut | Mutation testing | UV project |
| BugHunt | Điều phối các phương pháp tìm lỗi | UV project |
| deptry | Kiểm tra dependencies | UV project (tùy chọn) |
| Fast-anything | Tối ưu hiệu năng | Global MCP (ngoài phạm vi audit) |
| Shrink-anything | Rút gọn codebase, kiểm chứng bằng test | Global MCP (ngoài phạm vi audit) |
| rust-anything | Viết lại app bằng Rust, chứng minh hành vi giống nhau | Global MCP (ngoài phạm vi audit) |
| Google Stitch | Thiết kế UI bằng AI | Global Remote MCP |
| alphaXiv | Tìm và đọc paper AI | Global Remote MCP |
| Scholar MCP | Literature review, citation graph | Global MCP |
| ArxSource | Paper-to-code, PDF, semantic search | Global MCP |
| SymPy MCP | Symbolic Mathematics | Global MCP (chạy module) |
| Scientific Agent Skills | Phương pháp nghiên cứu | Project Skills |

Global MCP chỉ cần cài một lần. Riêng MemoryGraph cài executable một lần nhưng chỉ đăng ký MCP và tạo database tại từng project (Bước 11). Các thư viện kiểm thử nên được cài trong môi trường của từng dự án để truy cập đúng dependencies. Không cần mua thêm gói AI để chạy các công cụ cục bộ; một số tính năng dịch vụ nâng cao có thể yêu cầu tài khoản riêng.

## Bước 2. Chuẩn bị UV

Mở Terminal:

```bash
uv --version
uvx --version
```

Nếu chưa có UV:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Nếu Terminal chưa nhận lệnh, chạy:

```bash
export PATH="$HOME/.local/bin:$PATH"
```

Chỉ dùng `source ~/.local/bin/env` nếu file đó tồn tại. Nếu UV đã hoạt động, bỏ qua bước này.

Chuẩn bị Python 3.12 cho các MCP Python (không thay đổi phiên bản Python của project):

```bash
uv python install 3.12
```

## Bước 3. Cài Python-checkup (Global MCP)

Repository: <https://github.com/nabroleonx/python-checkup>  
PyPI: <https://pypi.org/project/python-checkup/>

### Bước 3.1. Cài đặt

```bash
uv tool install --python 3.12 --with 'mcp<2' 'python-checkup[mcp]'
```

Ràng buộc `mcp<2` xử lý lỗi tương thích đã gặp với Python-checkup v0.4.2, vốn import `mcp.server.fastmcp.FastMCP`. Nếu một phiên bản tương lai đã chuyển sang MCP 2.x, hãy kiểm tra yêu cầu dependency của phiên bản đó thay vì ép phiên bản không tương thích.

Nếu đã cài nhưng gặp lỗi FastMCP, dùng:

```bash
uv tool uninstall python-checkup
uv tool install --python 3.12 --with 'mcp<2' 'python-checkup[mcp]'
```

### Bước 3.2. Kiểm tra

```bash
python-checkup --help
command -v python-checkup
python-checkup --mcp
```

Nếu server chạy và chờ dữ liệu mà không có traceback, nhấn Ctrl+C. Đây mới là kiểm tra khởi động; cần xác nhận kết nối trong Cursor ở Bước 6.

Không dùng lại lệnh `mcp install --editor cursor` nếu CLI báo không nhận `--editor`. Cấu hình thủ công bằng `--mcp` đã hoạt động trong phiên bản người dùng thử nghiệm.

## Bước 4. Cài Analyzer (Global MCP)

Repository: <https://github.com/Anselmoo/mcp-server-analyzer>

### Bước 4.1. Cài các engine trước

```bash
uv tool install ruff
uv tool install ty
uv tool install vulture
```

```bash
ruff --version
ty --version
vulture --version
```

### Bước 4.2. Cài MCP Server

```bash
uv tool install --python 3.12 mcp-server-analyzer
```

### Bước 4.3. Kiểm tra

```bash
command -v mcp-server-analyzer
mcp-server-analyzer
```

Nếu không có traceback, nhấn Ctrl+C. Nếu báo `RUFF is not available`, kiểm tra `command -v ruff` và PATH. Tương tự cho ty và vulture. Không cần cài lại Analyzer chỉ vì thiếu executable của engine.

## Bước 5. Cài Semgrep (Global MCP)

Repository: <https://github.com/semgrep/semgrep>

```bash
uv tool install --python 3.12 semgrep
semgrep --version
semgrep mcp --help
semgrep mcp -t stdio
```

Nếu server tiếp tục chờ, nhấn Ctrl+C. Cảnh báo `IncompleteFieldDefinitionWarning` hoặc thông báo chưa có Pro Engine không tự nó chứng minh server bị lỗi. Bản miễn phí có thể dùng cho phân tích cơ bản; kiểm tra kết nối và scan thật để xác nhận.

MCP hiện nằm trong Semgrep CLI; không cần cài package `semgrep-mcp` cũ.

## Bước 6. Tích hợp các MCP vào Cursor

### Bước 6.1. Kiểm tra đường dẫn

```bash
command -v python-checkup
command -v mcp-server-analyzer
command -v semgrep
```

### Bước 6.2. Sao lưu và mở cấu hình

```bash
mkdir -p ~/.cursor
if [ -f ~/.cursor/mcp.json ]; then
  cp ~/.cursor/mcp.json ~/.cursor/mcp.json.bak
fi
nano ~/.cursor/mcp.json
```

Nếu file đã có MCP khác, chỉ thêm các mục mới vào `mcpServers`, không ghi đè các cấu hình đang dùng.

### Bước 6.3. Cấu hình JSON

Ví dụ sau sử dụng đường dẫn thông thường trên Ubuntu. **Thay `/home/YOUR_USER` bằng kết quả `echo "$HOME"` của máy bạn**, và kiểm tra các executable bằng `command -v`.

```json
{
  "mcpServers": {
    "python-checkup": {
      "command": "/home/YOUR_USER/.local/bin/python-checkup",
      "args": ["--mcp"]
    },
    "analyzer": {
      "command": "/home/YOUR_USER/.local/bin/mcp-server-analyzer",
      "args": [],
      "env": {
        "PATH": "/home/YOUR_USER/.local/bin:/usr/local/bin:/usr/bin:/bin"
      }
    },
    "semgrep": {
      "command": "/home/YOUR_USER/.local/bin/semgrep",
      "args": ["mcp", "-t", "stdio"]
    }
  }
}
```

PATH của Analyzer giúp Cursor tìm Ruff, ty và Vulture khi mở từ giao diện Ubuntu. Dùng executable đã cài thay vì `uvx` để giữ nguyên môi trường dependency đã kiểm tra.

Lưu Nano: Ctrl+O, Enter, Ctrl+X.

### Bước 6.4. Kiểm tra cú pháp và cấu trúc

```bash
python3 -m json.tool ~/.cursor/mcp.json
python3 -c 'import json,pathlib; print(list(json.loads((pathlib.Path.home()/".cursor/mcp.json").read_text())["mcpServers"]))'
```

Danh sách phải chứa `python-checkup`, `analyzer`, `semgrep` và những MCP cũ nếu có. Kiểm tra này quan trọng vì JSON có thể hợp lệ nhưng một server bị lồng sai vào server khác.

### Bước 6.5. Kiểm tra trên Cursor

Đóng hoàn toàn Cursor và mở lại. Vào Cursor Settings → Tools & MCP (tên mục có thể khác theo phiên bản).

Trong phiên cài đặt đã thực hiện, số tools hiển thị là Analyzer: 5; Python-checkup: 5; Semgrep: 7 và 2 resources. Số lượng có thể thay đổi theo phiên bản.

Nếu thiếu server, kiểm tra cấu trúc JSON, đường dẫn executable và log MCP trong Output (Ctrl+Shift+U). Chấm xanh xác nhận kết nối, không phải mọi thao tác đều chạy thành công.

### Bước 6.6. Origin

Nếu Origin đã xuất hiện trong Cursor, không cần cài bằng UV hoặc thêm một cấu hình JSON giả định. Sử dụng các tool đọc repository, commit, branch và diff nếu được cung cấp và nếu repository hiện tại được hỗ trợ. Không tạo commit, branch hoặc pull request trong audit. Nếu không có Origin, dùng các thao tác Git chỉ đọc phù hợp.

## Bước 7. Cài công cụ kiểm thử trong UV của project

Mở Terminal tại thư mục dự án chính, nơi có `pyproject.toml` và `uv.lock` (nếu dự án đã lock). Không chạy `uv init` và không tạo project mới.

> Các lệnh `uv add --dev` ở giai đoạn cài đặt sẽ thay đổi `pyproject.toml`, `uv.lock` và môi trường dự án. Đây là thay đổi có chủ đích khi thiết lập công cụ, khác với giai đoạn audit chỉ đọc sau này. Nếu project đã cài đủ, không cần chạy lại.

### Bước 7.1. CrossHair

Repository: <https://github.com/pschanely/CrossHair>

```bash
uv add --dev crosshair-tool
uv run --locked --no-sync crosshair --help
```

Không dùng `crosshair --version`: phiên bản 0.0.114 đã thử nghiệm không hỗ trợ tham số này.

```bash
uv run --locked --no-sync python -c 'from importlib.metadata import version; print(version("crosshair-tool"))'
```

CrossHair tìm phản ví dụ với các contract hiện có. Khả năng phân tích NumPy, Numba và thư viện native có giới hạn. Không có MCP chính thức được sử dụng trong hướng dẫn này; `crosshair server` là LSP.

### Bước 7.2. Hypothesis, Pytest và Pytest-cov

Repositories: <https://github.com/HypothesisWorks/hypothesis>, <https://github.com/pytest-dev/pytest>, <https://github.com/pytest-dev/pytest-cov>

```bash
uv add --dev hypothesis pytest pytest-cov
uv run --locked --no-sync pytest --version
uv run --locked --no-sync python -c 'import hypothesis, pytest_cov; print(hypothesis.__version__)'
```

Hypothesis cần property-based tests; chỉ cài thư viện chưa có nghĩa là các test đã được tạo. Pytest-cov cung cấp tùy chọn `--cov` cho Pytest.

### Bước 7.3. Mutmut

Repository: <https://github.com/boxed/mutmut>

```bash
uv add --dev mutmut
uv run --locked --no-sync mutmut --help
```

Mutmut thay đổi code trên bản sao/mutants để đánh giá sức mạnh bộ test. Cần cấu hình phạm vi source và có test phù hợp; tuyệt đối không chạy trực tiếp trên project gốc trong audit chỉ đọc.

### Bước 7.4. BugHunt

Repository: <https://github.com/carterlasalle/bughunt>

```bash
uv add --dev bughunt
uv run --locked --no-sync bughunt --help
uv run --locked --no-sync bughunt doctor
```

Kiểm tra tùy chọn của phiên bản đã cài trước khi sử dụng. BugHunt có các chế độ tự thiết lập công cụ và cấu hình, có thể thay đổi manifest hoặc tạo artifacts. Không chạy `bughunt install` hoặc chế độ tự cài đặt trong audit chỉ đọc. Nếu cần xem kế hoạch cài đặt, chạy `bughunt install --dry-run` trong bản sao cô lập và chỉ khi `--help` xác nhận hỗ trợ.

### Bước 7.5. deptry (tùy chọn)

Repository: <https://github.com/osprey-oss/deptry>

```bash
uv add --dev deptry
uv run --locked --no-sync deptry --version
```

Kiểm tra dependency thiếu, thừa, gián tiếp và việc sử dụng dev dependency trong production code. Có thể trùng một phần với Python-checkup/BugHunt.

### Bước 7.6. Cài gộp (thay cho các lệnh cài riêng bên trên)

Nếu muốn cài tất cả một lần:

```bash
uv add --dev crosshair-tool hypothesis pytest pytest-cov mutmut bughunt deptry
```

Chỉ chọn một cách cài. Cài từng công cụ sẽ dễ xác định lỗi hơn.

## Bước 8. Kiểm tra trạng thái cài đặt

Global:

```bash
uv tool list
```

Trong project:

```bash
uv run --locked --no-sync python - <<'PY'
from importlib.metadata import version, PackageNotFoundError
for name in ['crosshair-tool', 'hypothesis', 'pytest', 'pytest-cov', 'mutmut', 'bughunt', 'deptry']:
    try:
        print(f'{name}: {version(name)}')
    except PackageNotFoundError:
        print(f'{name}: NOT INSTALLED')
PY
```

Nếu chưa đồng bộ môi trường và đang ở giai đoạn cài đặt, chạy `uv sync --locked` rồi kiểm tra lại. Không thực hiện đồng bộ/cài đặt trong giai đoạn audit chỉ đọc.

## Bước 9. Sử dụng các công cụ để audit an toàn

Chỉ thực hiện các lệnh kiểm thử dưới đây trong **bản sao cô lập bên ngoài project gốc**, không sao chép `Reference-System/`, `.git`, `.venv`, cache, secrets hay artifacts không cần thiết. Không dùng symlink dẫn về project gốc; không cho phép test kết nối đến dịch vụ production hoặc database thực. Chuẩn bị môi trường kiểm thử tương thích từ trước; nếu không thể cô lập mà không cài thêm dependencies, bỏ qua và ghi nhận giới hạn.

Các lệnh ví dụ (thay `src/` và `tests/` bằng đường dẫn thực tế của bản sao):

| Công cụ | Lệnh kiểm tra |
|---|---|
| Python-checkup | `python-checkup src/ --profile full --verbose` |
| Semgrep | `semgrep scan --config auto --exclude Reference-System src/` |
| CrossHair | `uv run --locked --no-sync crosshair check src/` |
| Pytest/Hypothesis | `uv run --locked --no-sync pytest tests/ -v` |
| Coverage | `uv run --locked --no-sync pytest tests/ --cov=src --cov-report=term-missing` |
| Mutmut | `uv run --locked --no-sync mutmut run` (cần cấu hình đúng phạm vi) |
| Mutmut results | `uv run --locked --no-sync mutmut results` |
| deptry | `uv run --locked --no-sync deptry .` (chỉ trong bản sao đã loại thư mục tham khảo) |
| BugHunt | `uv run --locked --no-sync bughunt doctor` và kiểm tra `--help` trước khi chọn chế độ scan an toàn |

Lưu ý: Semgrep `--config auto` có thể tải rule từ mạng; nếu dự án yêu cầu phân tích hoàn toàn offline, dùng rule local đã được phê duyệt. MCP cũng phải được giới hạn scope tương tự. Không chạy các chế độ fix hay tự cài đặt. Các test có thể tạo cache và file đầu ra ngay cả khi không sửa source; vì vậy phải chạy trong bản sao cô lập.

## Bước 10. Prompt kiểm tra và điều tra dành cho Cursor Agent

```text
Perform a comprehensive bug investigation of the entire main Python project.

Use actual MCP calls from Analyzer, Python-checkup and Semgrep. If MemoryGraph is available, retrieve relevant project memories in read-only mode; do not write to the memory database during this audit. Use Origin only for read-only repository investigation if available. Combine with BugHunt, CrossHair, Hypothesis, Pytest, Pytest-cov, Mutmut and deptry (if installed).

Do NOT use Fast-anything, Shrink-anything or rust-anything. Completely exclude Reference-System/ and all its descendants from every scan, file read, index, test, coverage calculation and temporary copy. Exclude virtual environments, caches and generated artifacts from source analysis.

The original project must remain unchanged. Do not add, delete, move, modify or overwrite any project files, tests, configuration, dependencies, lockfiles or Git history. Do not fix, refactor or optimize anything. Record original state before and after the audit without traversing Reference-System/. Run tests and mutation testing only in an isolated external copy, without access to production services or secrets. Temporary tests are permitted only there. Do not install or upgrade dependencies during the audit. If safe isolation is impossible, skip the relevant operation and disclose why.

Understand architecture, algorithms and execution/data flows first. Perform static analysis, numerical and logical investigation, property-based testing, symbolic execution, regression testing, coverage and mutation testing where applicable. Reproduce suspected bugs, cross-check findings, remove duplicates and distinguish evidence-backed bugs from potential risks. Prioritize silent logic errors, numerical instability, data leakage, look-ahead bias and runtime failures.

For each finding report severity, confidence, status, original file path and line, triggering conditions, root cause, evidence or counterexample, impact and detection tools. Report which tools actually ran, failures, limitations, modules not verified and confirmation that the original project remained unchanged. Present the final report in Vietnamese directly in the conversation. Do not write code patches.
```

## Bước 11. Cài MemoryGraph — bộ nhớ Knowledge Graph riêng cho project

Repository: <https://github.com/memory-graph/memory-graph>  
Hướng dẫn Cursor: <https://memorygraph.dev/docs/quickstart/cursor/>  
Cấu hình: <https://memorygraph.dev/docs/configuration/>

MemoryGraph giúp Agent lưu kiến thức lâu dài về kiến trúc, quyết định thiết kế, lỗi đã xác minh, kết quả thí nghiệm và quan hệ giữa chúng. Database SQLite được lưu cục bộ. Không cần API key cho backend SQLite; Agent vẫn dùng gói Cursor hiện tại.

### Bước 11.1. Cài executable một lần trên Ubuntu

Cấu hình phiên bản đã khởi động thành công và kết nối Cursor trên máy Ubuntu của người dùng ngày 29/11/2026: MemoryGraph 0.12.4, Python 3.12, MCP SDK 1.30.0 và HTTPX 0.29.0.

Cài mới hoặc sửa bản cài hiện tại bằng một lệnh (không cần gỡ trước):

```bash
uv tool install --force --python 3.12 \
  --with httpx \
  --with 'mcp<2' \
  'memorygraphmcp==0.12.4'
```

Hai lỗi đã gặp và cách xử lý:

| Lỗi | Nguyên nhân / cách xử lý |
|---|---|
| `ModuleNotFoundError: No module named 'httpx'` | Thiếu HTTPX trong môi trường riêng; thêm `--with httpx`. |
| `AttributeError: 'Server' object has no attribute 'list_tools'` | MemoryGraph 0.12.4 sử dụng API MCP 1.x; thêm `--with 'mcp<2'`. |
| `MCP error -32000: Connection closed` | Server ngắt kết nối khi khởi tạo; đọc traceback và kiểm tra độc lập theo bước bên dưới. Đây không phải nguyên nhân cụ thể. |

Không dùng `uv add httpx` trong project để sửa lỗi của executable global. Không cần tạo project demo hay chạy `uv init`.

Kiểm tra executable và phiên bản dependency:

```bash
memorygraph --help
command -v memorygraph
uv tool list
"$(uv tool dir)/memorygraphmcp/bin/python" -c "from importlib.metadata import version; print('MCP:', version('mcp')); print('HTTPX:', version('httpx')); print('MemoryGraph:', version('memorygraphmcp'))"
```

Kết quả đã ghi nhận trên máy người dùng:

```text
MCP: 1.30.0
HTTPX: 0.29.0
MemoryGraph: 0.12.4
```

Nếu muốn tái lập đúng các phiên bản đã kiểm tra, thay `--with httpx` và `--with 'mcp<2'` bằng `--with 'httpx==0.29.0'` và `--with 'mcp==1.30.0'`. Lệnh với phiên bản ghim chính xác này là lựa chọn tái lập, chưa được chạy riêng trong quá trình trao đổi.

### Bước 11.2. Tạo cấu hình MCP riêng cho project

Mở Terminal tại thư mục gốc của **dự án thực tế**, không phải `Reference-System/`:

```bash
pwd
mkdir -p .cursor/rules
nano .cursor/mcp.json
```

**Không chỉnh `~/.cursor/mcp.json` để đăng ký MemoryGraph.** File đó áp dụng toàn Cursor. File `.cursor/mcp.json` trong project chỉ áp dụng cho workspace tương ứng.

Thêm mục sau vào `mcpServers` của project. Nếu file đã chứa server khác, giữ nguyên các mục đó.

```json
{
  "mcpServers": {
    "memorygraph": {
      "command": "/home/YOUR_USER/.local/bin/memorygraph",
      "args": ["--backend", "sqlite", "--profile", "extended"],
      "env": {
        "MEMORY_SQLITE_PATH": "/ABSOLUTE/PATH/PROJECT/.cursor/memory.db"
      }
    }
  }
}
```

- Thay `command` bằng kết quả `command -v memorygraph`.
- Thay `/ABSOLUTE/PATH/PROJECT` bằng kết quả `pwd`.
- Mỗi project phải dùng database riêng; không để mặc định dùng chung `~/.memorygraph/memory.db`.
- Nếu từng đăng ký MemoryGraph ở cấu hình global, sao lưu và chỉ gỡ mục MemoryGraph khỏi cấu hình global; giữ nguyên các MCP khác.

Lưu Nano: Ctrl+O → Enter → Ctrl+X. Kiểm tra:

```bash
python3 -m json.tool .cursor/mcp.json
```

#### Kiểm tra server độc lập trước khi kết nối Cursor

Tại thư mục gốc project, chạy:

```bash
MEMORY_SQLITE_PATH="$PWD/.cursor/memory.db" \
memorygraph --backend sqlite --profile extended
```

Log thành công đã ghi nhận (rút gọn):

```text
Starting MemoryGraph MCP Server v0.12.4
Backend: sqlite
Profile: extended
Tool profile: EXTENDED - 12/21 tools enabled
Successfully connected to SQLite database at .../.cursor/memory.db
Memory schema initialization completed
Claude Memory Server initialized successfully
Tool profile: EXTENDED (12 tools enabled)
```

Kiểm tra đường dẫn SQLite trong log đúng project hiện tại. Nhấn Ctrl+C để dừng phiên chạy thủ công; Cursor sẽ tự khởi động server khi kết nối. Không xóa database để sửa lỗi kết nối.

### Bước 11.3. Thiết lập Agent chủ động ghi nhớ bằng Project Rules

```bash
nano .cursor/rules/06-memory.mdc
```

Dán nội dung sau (bản dùng thực tế trong project này — xem `.cursor/rules/06-memory.mdc`):

```markdown
---
description: Persistent project knowledge graph — retrieve once per chat, store findings that score 6 or higher
alwaysApply: true
---

# Automatic Project Memory

Before each task:
- Retrieve memories ONCE per chat.
- Pick the tool by query type: `recall_memories` for concepts, `search_memories` with
  `tags` for acronyms, proper nouns and exact technical terms.
- Skip the call entirely only when the request has no connection to prior work at all.
- Do not re-query before every subtask.
- Verify old memories against the current source and repository state.

During and before completing each task:
- Store a memory when the finding scores >= 6 on the same 1-10 scale as the diary rule.
- Record the rationale, evidence, affected modules and relevant version or date.
- Put every acronym and proper noun in `tags` - tags are the reliable retrieval path.
- Link related memories using graph relationships; pass a descriptive sentence as the
  relationship `context` so the server can extract scope/conditions/evidence from it.
- Update existing memories instead of creating unnecessary duplicates.
- Mark superseded facts as outdated; distinguish hypotheses from confirmed facts.

Call shape that works (verified against memorygraphmcp 0.12.4 through Cursor's MCP bridge):
- `context.project_path` is mandatory, otherwise project-scoped tools filter the node out.
- Never pass numeric arguments (importance, limit, offset, min_importance, days) - Cursor's
  bridge serializes them as strings and the server's schema rejects them.
- `type` must be one of: task, code_pattern, problem, solution, project, technology,
  error, fix, command, file_context, workflow, general, conversation.

Strict boundaries:
- Only use the database belonging to this project.
- Never read, index, analyze or store content from the read-only reference folders
  (`Docs/ACE_API__Gold_/`, `Reference-System/`, `Reference-System-md/`) or their descendants.
- Never store credentials, secrets, tokens or sensitive raw data.
- Never modify implementation code to update memory.
- For a strictly read-only audit, retrieve memories only. Do not write to the
  knowledge graph or change project files unless explicitly authorized afterwards.
- Do not treat prior memories as unquestionable evidence.
- If memory tools are unavailable, report the limitation rather than inventing memories.
```

Rule này được áp dụng trong project tương ứng. Đây là tự động hóa theo hướng dẫn cho Agent, không phải cơ chế cưỡng chế ghi lại mọi hội thoại. Cần kiểm tra tool calls thật.

**Vì sao rule phải tồn tại.** Theo tài liệu chính thức của MemoryGraph: *"MemoryGraph is an MCP tool provider, not an autonomous agent — Claude needs to be prompted to use the memory tools; nothing is saved without explicit instruction."* Server không có daemon, không có watcher, không tự ghi. `.cursor/memory.db` chỉ thay đổi khi Agent gọi `store_memory` / `update_memory`. Một phiên không lưu gì thì database giữ nguyên byte-for-byte — đó là hành vi đúng, không phải lỗi.

**Chọn tool truy vấn nào.** Theo mô tả tool chính thức:

| Cần tìm | Dùng tool | Vì sao |
|---|---|---|
| Khái niệm: "auth hoạt động thế nào" | `recall_memories(query="...")` | Fuzzy matching, xử lý số nhiều/thì/hoa-thường |
| Acronym: `MCP`, `SQLite`, `API` | `search_memories(tags=["mcp"])` | `recall_memories` "LESS EFFECTIVE FOR acronyms" |
| Tên riêng / tên file | `search_memories(tags=["..."])` | Fuzzy matching không xử lý được proper noun |
| Tag đã biết | `search_memories(tags=[...])` | Exact match, đáng tin cậy nhất |
| Cần số liệu tổng quan | `get_recent_activity` | Thay thế cho session briefing |

Lưu ý khi lưu: **luôn đưa acronym và tên riêng vào `tags`** — tài liệu khuyến nghị rõ *"Always include acronyms AS TAGS … tags provide exact match fallback for reliable retrieval"*.

**Drift giữa tài liệu và code phiên bản 0.12.4 (đã kiểm tra trực tiếp package đã cài):**

| Điều tài liệu quảng cáo | Thực tế trong 0.12.4 |
|---|---|
| "Session Briefings: Yes" (cả Core lẫn Extended) | **Không dùng được.** Code nằm ở `memorygraph/proactive/session_briefing.py`, nhưng `server.py` ghi rõ *"Removed: intelligence_tools, integration_tools, proactive_tools (moved to experimental/)"* và không tool nào expose nó. `MEMORY_SESSION_BRIEFING` vẫn mặc định `true` nhưng không có tác dụng. Dùng `get_recent_activity` thay thế. |
| `memory_mode: immediate \| on-commit \| session-end` | **Không tồn tại trong code.** Grep toàn package trả về 0 kết quả — đây là hướng dẫn cho Claude Code, không phải setting của server. Đặt env var này không thay đổi gì. |
| `MEMORYGRAPH_DATA_DIR` là biến cấu hình chính | Phiên bản cài đặt đọc `MEMORY_SQLITE_PATH` (đã dùng trong `.cursor/mcp.json`). |

Profile Extended = 9 tool Core + 3 tool bổ sung (`get_memory_statistics`, `search_relationships_by_context`, `contextual_search`) = **12 tool**, khớp `config.py` (`TOOL_PROFILES`). Các tool `temporal_tools.py` (`query_as_of`, `get_relationship_history`, `what_changed`) và `migrate_database` có trong code nhưng **không** được bật ở cả hai profile.

### Bước 11.4. Kiểm tra kết nối và khả năng ghi nhớ giữa các chat

1. Trong Cursor, nhấn Ctrl+Shift+P và chọn `Developer: Reload Window` (hoặc đóng và mở lại Cursor tại thư mục dự án chính).
2. Vào Settings → Tools & MCP hoặc Customize → MCP. Nếu trạng thái Disabled, bật server.
3. Kiểm tra `memorygraph` có dấu xanh, thuộc đúng project và profile Extended có 12 tools được bật ở phiên bản 0.12.4. Người dùng đã xác nhận kết nối online thành công sau các bước trên; việc lưu và truy xuất ký ức giữa hai chat vẫn cần kiểm thử riêng.
4. Trong Agent Mode, gửi prompt sau để tạo một ký ức thử nghiệm (chỉ thực hiện ở giai đoạn setup, không phải audit chỉ đọc):

```text
Use this project's MemoryGraph MCP to store a temporary test memory with the unique identifier PROJECT_MEMORY_TEST_001. The fact is: Reference-System/ is excluded from all project audits. Confirm the actual memory tool call. Do not modify source code.
```

5. Mở **chat mới trong cùng project**, không dán lại nội dung ký ức, rồi gửi:

```text
Retrieve PROJECT_MEMORY_TEST_001 from this project's MemoryGraph using an actual MCP call. Report the stored fact. Do not infer or fabricate missing results.
```

6. Kiểm tra database tại đường dẫn đã cấu hình:

```bash
ls -l .cursor/memory.db
```

7. Có thể xóa ký ức thử nghiệm bằng tool xóa tương ứng nếu được cung cấp. Không xóa toàn bộ database chỉ để dọn một ký ức.
8. Mở một project khác không có cấu hình MemoryGraph: server project-specific không nên xuất hiện ở đó. Nếu project khác cũng dùng MemoryGraph, kiểm tra đường dẫn database khác nhau và không truy xuất được ký ức thử nghiệm ở trên.

Nếu server không xuất hiện, kiểm tra JSON, đường dẫn executable, log MCP và quyền ghi vào thư mục `.cursor`. Nếu báo `Connection closed`, kiểm tra phiên bản SDK và chạy server độc lập theo Bước 11.1–11.2; không cài lại ngẫu nhiên. Nếu server báo lỗi, không coi việc tạo file database là bằng chứng mọi tool hoạt động.

### Bước 11.5. Bảo vệ database và tách biệt khỏi Git

Cấu trúc cuối cùng:

```text
Your-Project/
├── .cursor/
│   ├── mcp.json
│   ├── memory.db
│   └── rules/
│       └── project-memory.mdc
├── Reference-System/  # Không đọc, scan hoặc ghi nhớ
├── pyproject.toml
└── uv.lock
```

Trong giai đoạn setup, có thể thêm vào `.gitignore` (hoặc `.git/info/exclude` nếu chỉ muốn áp dụng cục bộ và không thay đổi file tracked):

```gitignore
/.cursor/memory.db*
```

Database và các file SQLite phụ có thể chứa thông tin nội bộ. Nếu cấu hình MCP chứa đường dẫn tuyệt đối cá nhân, cân nhắc giữ cấu hình đó cục bộ. Không commit bí mật hoặc ký ức cá nhân.

### Bước 11.6. Kết hợp với quy trình audit

MemoryGraph giúp Agent nhớ lỗi đã phát hiện, quyết định thiết kế và các test đã thực hiện. Nó không thay thế Analyzer, Python-checkup, Semgrep, CrossHair hay Hypothesis.

Trong chế độ audit nghiêm ngặt ở Bước 10, chỉ đọc ký ức. Ghi kết quả vào Knowledge Graph sau audit là thao tác ghi database trong project, cần được cho phép riêng. Không để rule tự động ghi nhớ làm mất hiệu lực yêu cầu giữ nguyên mọi file gốc.

### Bước 11.7. Tự động hoá bằng Cursor Hooks (tuỳ chọn)

Server MemoryGraph **không có daemon** — nó chỉ ghi khi Agent gọi `store_memory`. Muốn đồ thị tự cập nhật ở hai đầu phiên chat, dùng Cursor Hooks:

| Hook | Tác dụng |
|---|---|
| `sessionStart` | Đọc đồ thị, inject `additional_context` làm briefing → Agent có context ký ức ngay từ prompt đầu tiên |
| `sessionEnd` | Đọc transcript của phiên vừa kết thúc, lọc ra phần đáng giữ, ghi vào đồ thị |

Tạo `.cursor/hooks.json`:

```json
{
  "version": 1,
  "hooks": {
    "sessionStart": [
      { "command": "uv run python .cursor/hooks/memory_hook.py sessionStart", "timeout": 60 }
    ],
    "sessionEnd": [
      { "command": "uv run python .cursor/hooks/memory_hook.py sessionEnd", "timeout": 120 }
    ]
  }
}
```

Ba điểm phải biết trước khi viết hook:

1. **Cursor không có biến môi trường tên hook.** Biến được document: `CURSOR_PROJECT_DIR`, `CURSOR_VERSION`, `CURSOR_USER_EMAIL`, `CURSOR_TRANSCRIPT_PATH`, `CURSOR_CODE_REMOTE`, `CURSOR_PLUGIN_ROOT`, `CLAUDE_PROJECT_DIR` — không có biến nào cho biết đang chạy hook nào. Vì vậy hook nhận danh tính qua `argv[1]`, và `hooks.json` truyền `sessionStart` / `sessionEnd` tường minh.
2. **Transcript nằm ở** `~/.cursor/projects/<project-slug>/agent-transcripts/<session_id>/<session_id>.jsonl` — mỗi session một thư mục, file tên trùng session id. Glob `*/<session_id>.jsonl` dưới `~/.cursor/projects` **không** tìm thấy gì.
3. **Hook phải tự khởi động server.** Nó nói chuyện MCP JSON-RPC qua stdio với `~/.local/bin/memorygraph`, đặt `MEMORY_SQLITE_PATH` trỏ đúng database của project — không giả định server do Cursor spawn là reachable.

Bộ lọc của hook `sessionEnd` (chặn đồ thị đầy text thừa): giữ một phần khi **cả ba** đúng — có tiêu đề markdown (`## ` / `### `), tiêu đề chứa marker (`Verified`, `Root cause`, `Decision`, `Bug`, `drift`, `Rule`, `Gotcha`, `Lesson`, `Phát hiện`, `Rủi ro`…), và thân phần ≥ 200 ký tự. Tiêu đề dạng chat (`Đã xong`, `Trả lời`) bị loại; tiêu đề dạng đề xuất được ghi tiền tố `[HYPOTHESIS]`, còn lại là `[VERIFIED]`. Trùng tiêu đề bị bỏ qua nên `sessionEnd` chạy hai lần không nhân bản đồ thị. Tối đa **3 node mỗi phiên**.

Agent gọi `store_memory` thủ công vẫn là đường tốt hơn cho bất kỳ fact nào cần chỉ mục chính xác: hook ghi cả một mục, Agent ghi một fact kèm con trỏ `file:line`.

## Bước 12. alphaXiv — Nghiên cứu paper AI và Computer Science

**Phạm vi:** Global MCP (toàn Cursor). Remote MCP, không cần UV hay npm để cài server.

Tài liệu: <https://www.alphaxiv.org/docs/mcp>.

### Bước 12.1. Cấu hình

Mở `nano ~/.cursor/mcp.json`, thêm mục sau bên trong `mcpServers` (giữ nguyên các server đã có):

```json
"alphaxiv": {
  "url": "https://api.alphaxiv.org/mcp/v1"
}
```

Kiểm tra `python3 -m json.tool ~/.cursor/mcp.json`, sau đó Ctrl+Shift+P → Developer: Reload Window. Vào Tools & MCP, bật server và xác thực nếu được yêu cầu. Người dùng đã xác nhận hoàn thành bước cài này.

### Bước 12.2. Kiểm thử

```text
Use actual alphaXiv MCP calls to find five recent papers on surrogate-assisted Bayesian optimization. Provide verified titles, authors, dates, contributions, limitations and arXiv or DOI links. Do not modify project files.
```

Chỉ dùng các chức năng đọc/tìm kiếm trong nghiên cứu; không tự ý đăng bài, sửa thư viện cá nhân hoặc gửi dữ liệu nội bộ của project tới dịch vụ từ xa.

## Bước 13. Scholar MCP — Literature review và Citation Graph

**Phạm vi:** Global MCP. Executable cài trong môi trường UV riêng, không sửa dependencies của project.

Repository: <https://github.com/Liyux3/scholar-mcp>.

### Bước 13.1. Cài và kiểm tra

```bash
uv tool install --python 3.12 \
  --find-links https://github.com/Liyux3/scholar-mcp/releases/latest/download/wheel-index.html \
  'scholar-mcp[rerank]'
scholar-mcp --help
command -v scholar-mcp
```

### Bước 13.2. Đăng ký tự động vào Cursor

```bash
scholar-mcp install cursor --profile research --dry-run
scholar-mcp install cursor --profile research
python3 -m json.tool ~/.cursor/mcp.json
```

Installer có sao lưu cấu hình. Reload Cursor và kiểm tra mục `scholar`. Không cần thêm một server Scholar trùng lặp bằng tay. Người dùng đã xác nhận hoàn thành cài đặt.

Profile `research` bổ sung citation graph và paper library. Thử kết nối các nguồn học thuật bằng `scholar-mcp doctor --network` nếu cần. Một số nguồn có hạn mức hoặc cần API key tùy chọn. Giấy phép hiện tại cho nghiên cứu/giáo dục phi thương mại; kiểm tra giấy phép trước khi dùng thương mại.

### Bước 13.3. Kiểm thử

```text
Use Scholar MCP to find foundational and recent work on evolutionary optimization, trace citation relationships, compare methods and identify evidence-supported research gaps. Verify identifiers and report inaccessible full text separately. Do not change project files.
```

Thư viện Scholar mặc định nằm ở `~/.scholar-mcp/`, dùng chung giữa project. Không lưu kiến thức nội bộ vào đó nếu cần cách ly; có thể cấu hình `SCHOLAR_DATA_DIR` riêng khi thực sự cần.

## Bước 14. ArxSource — Paper-to-code và đọc PDF

**Phạm vi:** Global MCP, môi trường UV độc lập.

Repository: <https://github.com/nicolaiprodromov/arxsource>.

### Bước 14.1. Chọn một phiên bản

| Phiên bản | Tính năng bổ sung |
|---|---|
| `arxsource-mcp` | Tìm paper, nội dung HTML/LaTeX và code liên quan |
| `arxsource-mcp[pdf]` | Chuyển PDF thành nội dung có thể đọc khi HTML không khả dụng |
| `arxsource-mcp[pro]` | Semantic search trên paper đã tải và local embedding |
| `arxsource-mcp[pdf,pro]` | Cả hai nhóm tính năng; tốn thêm tài nguyên |

Khuyến nghị `[pdf]` cho nghiên cứu thông thường. Chỉ chạy một lệnh cài:

```bash
uv tool install --python 3.12 'arxsource-mcp[pdf]'
```

Nếu muốn cả semantic search:

```bash
uv tool install --force --python 3.12 'arxsource-mcp[pdf,pro]'
```

Nếu đã cài bản base, dùng `uv tool install --force --python 3.12 'arxsource-mcp[pdf]'` để bổ sung PDF. PDF extra sử dụng PyMuPDF4LLM và pymupdf-layout. Không đảm bảo trích xuất chính xác mọi công thức, hình và bảng; luôn đối chiếu bản gốc.

### Bước 14.2. Kiểm tra và cấu hình

```bash
arxsource-mcp --help
command -v arxsource-mcp
arxsource-mcp
```

Nếu server chờ kết nối, Ctrl+C. Thêm mục sau vào `~/.cursor/mcp.json` trong `mcpServers`:

```json
"arxsource": {
  "command": "/home/YOUR_USER/.local/bin/arxsource-mcp",
  "args": []
}
```

Thay đường dẫn bằng kết quả `command -v arxsource-mcp`. Kiểm tra JSON và Reload Window. Paper/cache mặc định nằm ở `~/.arxsource/papers`; có thể dùng `--storage-path` với đường dẫn tuyệt đối khác nếu cần cách ly. Tính năng cơ bản không cần key; citation graph có thể chịu giới hạn Semantic Scholar.

### Bước 14.3. Kiểm thử

```text
Use ArxSource to retrieve arXiv:2312.00752, identify its methodology and relevant equations from the original source, and locate the official implementation. Distinguish official code from third-party implementations. Do not modify project files.
```

## Bước 15. Scientific Agent Skills — Phương pháp nghiên cứu

**Phạm vi khuyến nghị:** Cục bộ trong từng project. Đây là Skills (hướng dẫn chuyên môn), không phải MCP. Không thêm vào `mcp.json`.

Repository: <https://github.com/K-Dense-AI/scientific-agent-skills>.

### Bước 15.1. Chuẩn bị

Mở Terminal tại thư mục project thực tế, không tạo project mới:

```bash
pwd
node --version
npm --version
npx --version
npx skills add K-Dense-AI/scientific-agent-skills --list
```

### Bước 15.2. Cài những Skills cần thiết

```bash
npx skills add K-Dense-AI/scientific-agent-skills \
  --agent cursor \
  --skill scientific-brainstorming \
  --skill scientific-critical-thinking \
  --skill hypothesis-generation \
  --skill literature-review \
  --skill statistical-analysis \
  --skill scientific-writing \
  --skill citation-management
```

Nếu skill đã đổi tên hoặc không còn tồn tại, đối chiếu kết quả `--list` và bỏ mục không có. Không dùng `--global` vì chỉ cài cho project hiện tại. Xem danh sách sau khi cài bằng `npx skills list`, Reload Window, kiểm tra Skills trong Customize của Cursor. CLI có thể đặt skill trong `.agents/skills/` và liên kết đến đường dẫn riêng cho agent; kiểm tra vị trí thực tế thay vì tự tạo bản trùng lặp.

| Skill | Vai trò |
|---|---|
| scientific-brainstorming | Phát triển ý tưởng |
| scientific-critical-thinking | Đánh giá chất lượng bằng chứng |
| hypothesis-generation | Giả thuyết có thể kiểm chứng |
| literature-review | Tổng quan tài liệu |
| statistical-analysis | Thiết kế và phân tích thống kê |
| scientific-writing | Trình bày nghiên cứu |
| citation-management | Quản lý trích dẫn |

Skills không thay đổi mô hình AI; một số skill cần thêm thư viện hoặc dịch vụ khi thực thi. Không tự động cài tất cả hoặc chạy scripts chưa xem xét.

### Bước 15.3. Tự tìm và cài bất kỳ Skill nào

Tìm tại <https://skills.sh/>, GitHub hoặc dùng:

```bash
npx skills find
npx skills find machine-learning
```

Cú pháp cài một skill từ repo (thay tên mẫu bằng tên thật):

```bash
npx skills add OWNER/REPOSITORY --agent cursor --skill SKILL_NAME
```

Ví dụ cài Peer Review cục bộ:

```bash
npx skills add K-Dense-AI/scientific-agent-skills --agent cursor --skill peer-review
```

Cài toàn Cursor (chỉ khi chủ động muốn dùng ở mọi project):

```bash
npx skills add K-Dense-AI/scientific-agent-skills --agent cursor --skill peer-review --global
```

Cài nhiều skill bằng cách lặp `--skill`; `-y` tự xác nhận (chỉ dùng sau khi đã kiểm tra nguồn). Có thể dùng URL repository thay cho `OWNER/REPOSITORY`.

### Bước 15.4. Cài thủ công Skill có SKILL.md

Đọc `SKILL.md` và các scripts/references trước. Sao chép toàn bộ thư mục skill vào `.cursor/skills/TEN_SKILL/` tại project, hoặc vị trí được phiên bản Cursor hỗ trợ. Giữ nguyên các file phụ và đường dẫn tương đối. Ví dụ:

```text
Your-Project/
└── .cursor/
    └── skills/
        └── my-skill/
            ├── SKILL.md
            ├── scripts/
            └── references/
```

Không cần tạo thêm project demo. Không tự chạy scripts từ nguồn không tin cậy.

### Bước 15.5. Quản lý Skills

| Lệnh | Mục đích |
|---|---|
| `npx skills list` | Danh sách project |
| `npx skills list -g` | Danh sách global |
| `npx skills check` | Kiểm tra cập nhật |
| `npx skills update TEN_SKILL -p` | Cập nhật skill project |
| `npx skills update TEN_SKILL -g` | Cập nhật skill global |
| `npx skills remove TEN_SKILL` | Gỡ skill project |
| `npx skills remove TEN_SKILL -g` | Gỡ skill global |

Kiểm tra `npx skills --help` nếu CLI thay đổi. Không tự cập nhật trong giai đoạn audit chỉ đọc. Xem xét thay đổi trước khi chấp nhận.

### Bước 15.6. Find-skills (tùy chọn)

```bash
npx skills add vercel-labs/skills --agent cursor --skill find-skills --global
```

Prompt: `Find relevant skills for my research topic. Explain their source and capabilities. Do not install anything without my approval.`

## Bước 16. SymPy MCP — Symbolic Mathematics

**Phạm vi:** Global MCP. Dùng môi trường UV độc lập, không sửa `pyproject.toml`, không clone repository. Không cài Lean.

Repository: <https://github.com/sdiehl/sympy-mcp>. Commit cố định: `59ac6f9ae03e6b2eaa31676f45239ed8a5ad3975`.

### Bước 16.1. Xử lý lỗi không có executable

Lệnh `uv tool install ... sympy-mcp` đã báo `No executables are provided by package sympy-mcp; removing tool`. Không chạy lại lệnh đó: package chỉ cung cấp module `server` và `vars`, không khai báo executable. Commit này yêu cầu Python >= 3.12 và MCP SDK >= 2.3.0. Không ép `mcp<2` như với MemoryGraph.

### Bước 16.2. Kiểm tra và chạy module

```bash
uvx --python 3.12 \
  --from git+https://github.com/sdiehl/sympy-mcp.git@59ac6f9ae03e6b2eaa31676f45239ed8a5ad3975 \
  python -m server --help
```

```bash
uvx --python 3.12 \
  --from git+https://github.com/sdiehl/sympy-mcp.git@59ac6f9ae03e6b2eaa31676f45239ed8a5ad3975 \
  python -c 'import server; server.initialize_units(); server.mcp.run()'
```

Nếu `uvx` không chạy được Python do package thiếu entry point, dùng cách chạy module qua `uv run --no-project --with` (không sử dụng môi trường project):

```bash
uv run --no-project --python 3.12 \
  --with git+https://github.com/sdiehl/sympy-mcp.git@59ac6f9ae03e6b2eaa31676f45239ed8a5ad3975 \
  python -c 'import server; server.initialize_units(); server.mcp.run()'
```

Cách gọi trực tiếp `mcp.run()` tránh dòng print khởi động của `main()` gây nhiễu stdout của giao thức stdio. Nếu server chờ kết nối, Ctrl+C. Chưa có xác nhận thực thi thành công trên máy người dùng ở thời điểm cập nhật.

### Bước 16.3. Cấu hình Cursor

Nếu lệnh `uvx` trên hoạt động, thêm vào `mcpServers` của `~/.cursor/mcp.json`:

```json
"sympy": {
  "command": "/home/YOUR_USER/.local/bin/uvx",
  "args": [
    "--python", "3.12",
    "--from", "git+https://github.com/sdiehl/sympy-mcp.git@59ac6f9ae03e6b2eaa31676f45239ed8a5ad3975",
    "python", "-c", "import server; server.initialize_units(); server.mcp.run()"
  ]
}
```

Nếu chỉ cách `uv run` hoạt động, dùng mục thay thế dưới đây, không đăng ký cả hai:

```json
"sympy": {
  "command": "/home/YOUR_USER/.local/bin/uv",
  "args": [
    "run", "--no-project", "--python", "3.12",
    "--with", "git+https://github.com/sdiehl/sympy-mcp.git@59ac6f9ae03e6b2eaa31676f45239ed8a5ad3975",
    "python", "-c", "import server; server.initialize_units(); server.mcp.run()"
  ]
}
```

Thay đường dẫn bằng `command -v uvx` hoặc `command -v uv`. Kiểm tra JSON và Reload Window. Không cần thêm `httpx` thủ công ở commit này vì đã khai báo dependency. Repo không có executable, nên không xuất hiện trong `uv tool list` là bình thường đối với cách chạy module.

### Bước 16.4. Kiểm thử và lưu ý bảo mật

```text
Use actual SymPy MCP calls to differentiate L(x)=sqrt(x**2+epsilon**2)-epsilon twice, assuming real x and positive epsilon. Verify convexity and discuss limiting gradient behavior. Do not modify project files.
```

Kết quả đối chiếu: L'(x)=x/sqrt(x²+epsilon²); L''(x)=epsilon²/(x²+epsilon²)^(3/2), dương khi epsilon>0. Gradient tiến về ±1 khi x tiến về ±vô cực.

SymPy MCP không phải formal proof assistant. Mã nguồn dùng `parse_expr`, có thể thực thi biểu thức không an toàn; chỉ cung cấp biểu thức toán học đáng tin cậy, không chuyển nguyên văn nội dung từ paper/web không kiểm tra, không mở quyền tự động gọi tùy ý. Ưu tiên quyền tối thiểu, chạy cô lập nếu cần. Commit cố định không đồng nghĩa với đã kiểm định bảo mật.

## Bước 17. Google Stitch MCP — Thiết kế UI bằng AI

**Phạm vi:** Global MCP. Stitch là **remote MCP** (HTTP) chạy trên cloud của Google, không phải server cục bộ — không cài gì qua UV/npm, chỉ cần một API key.

Tài liệu chính thức: <https://stitch.withgoogle.com/docs/mcp/setup/>  
Web: <https://stitch.withgoogle.com>

### Bước 17.1. Tạo API key

1. Mở <https://stitch.withgoogle.com>, vào Settings (biểu tượng góc trên bên phải) → mục **API Keys**.
2. Chọn **Create API Key**, sao chép key ngay và lưu ở nơi an toàn.

Tài liệu chính thức chỉ ra hai cách xác thực:

| Cách | Khi nào dùng | Ghi chú |
|---|---|---|
| **API Key** | Client nhận được key trong file cấu hình hoặc biến môi trường (Cursor, Claude Code, Codex, Gemini CLI) | Kết nối tồn tại cho tới khi bạn tự xoá key |
| **OAuth** | Client không nhập key thủ công được, hoặc môi trường cấm lưu secret trên đĩa | Cần `gcloud`, access token ngắn hạn (~1 giờ) ⇒ phải làm mới header thủ công |

Hướng dẫn này dùng **API Key** cho Cursor. Cách OAuth (double login `gcloud auth login` + `gcloud auth application-default login`, bật `stitch.googleapis.com`, cấp `roles/serviceusage.serviceUsageConsumer`, sinh `.env` với `GOOGLE_CLOUD_PROJECT` và `STITCH_ACCESS_TOKEN`) theo tài liệu chính thức, nhưng chưa được kiểm thử trên máy người dùng.

**Không commit API key vào Git.** Lưu ở file cấu hình local hoặc biến môi trường.

### Bước 17.2. Cấu hình Cursor

Thêm mục sau vào `mcpServers` của `~/.cursor/mcp.json` (giữ nguyên các server đã có):

```json
"google-stitch": {
  "url": "https://stitch.googleapis.com/mcp",
  "headers": {
    "X-Goog-Api-Key": "YOUR_STITCH_API_KEY"
  }
}
```

Tài liệu chính thức cũng hỗ trợ biến môi trường, tránh lộ secret khi cấu hình nằm trong project:

```json
"google-stitch": {
  "url": "https://stitch.googleapis.com/mcp",
  "headers": {
    "X-Goog-Api-Key": "${env:STITCH_API_KEY}"
  }
}
```

Kiểm tra JSON, Reload Window, rồi vào Settings → Tools & MCP và bật server. Nếu server không kết nối, kiểm tra key còn hiệu lực và header có đúng tên `X-Goog-Api-Key`.

### Bước 17.3. Khả năng (tools)

Bản tool đang dùng trên máy người dùng có 19 tool (18 tool chức năng + `mcp_auth` của server). Nhóm theo mục đích:

| Nhóm | Tools | Việc |
|---|---|---|
| Quản lý project | `create_project`, `get_project`, `list_projects`, `update_project`, `delete_project` | Tạo/và duyệt các project thiết kế |
| Quản lý screen | `list_screens`, `get_screen`, `update_screen` | Đọc và sửa một screen |
| Sinh thiết kế bằng AI | `generate_screen_from_text`, `edit_screens`, `generate_variants` | Sinh screen từ prompt, sửa screen, sinh biến thể |
| Design system | `create_design_system`, `update_design_system`, `list_design_systems`, `apply_design_system` | Token màu/typography/shape, áp vào screen |
| Design từ tài liệu | `create_design_system_from_design_md`, `upload_design_md` | Sinh design system từ file `design.md` |
| Tài nguyên | `download_file` | Tải ảnh chụp màn hình hoặc asset của screen |

Một số tham số cần biết:

- `generate_screen_from_text` cần `projectId` + `prompt`; `deviceType` chọn trong `MOBILE`, `DESKTOP`, `TABLET`, `AGNOSTIC`; `modelId` chọn trong `GEMINI_3_8_FLASH`, `GEMINI_3_5_FLASH_LITE`. Bỏ trống `designSystem` ở screen đầu tiên ⇒ Stitch tự sinh design system hợp với prompt.
- `generate_variants` nhận `selectedScreenIds` và `variantOptions` (số biến thể, mức sáng tạo, các khía cạnh).
- `apply_design_system` nhận `selectedScreenInstances` lấy từ `get_project` — đây là **screen instance id**, không phải screen id.
- `update_screen` ghi ngược HTML/screenshot vào screen: `htmlCodeBase64`, `screenshotBase64`, `updateMask`.

### Bước 17.4. Kiểm thử

```text
Use actual Google Stitch MCP calls. List my Stitch projects, then create one titled "Tool-Install Check", generate one DESKTOP screen from the prompt "a simple sign-in form with email and password fields", and report the returned project id, screen id and design system id. Do not modify any local project files.
```

### Bước 17.5. Hướng dẫn sử dụng và giới hạn

- Stitch là dịch vụ **thiết kế**, không phải trình biên tập code: output là thiết kế và HTML/CSS để đưa vào project sau đó.
- Mọi thao tác ghi (tạo project, sinh screen, áp design system, xoá project) đều đổi trạng thái trên cloud ⇒ cần được cho phép trước, và `delete_project` là không thể hoàn tác từ phía client.
- Prompt mô tả càng cụ thể (mục đích, người dùng, dữ liệu hiển thị, số màn hình) cho kết quả ổn định hơn.
- `update_screen` ghi đè nội dung screen — đọc `get_screen` trước khi ghi nếu cần giữ bản cũ.
- API key là secret của Google Cloud project; không đưa vào code client-side, không commit, và xoá ngay khi không dùng nữa.
- Stitch dùng dịch vụ của Google ⇒ dữ liệu nội bộ của project không nên gửi vào prompt sinh thiết kế nếu chưa được phép.

## Bước 18. shrink-anything MCP — Rút gọn codebase và chứng minh không hỏng

**Phạm vi:** Global MCP. Server stdio cục bộ, cài bằng npm, không cần API key.

Repository: <https://github.com/EL4CTEO/shrink-anything>  
npm: <https://www.npmjs.com/package/@el4cteo/shrink-anything>

shrink-anything tìm **code chết, file chết, dependency không dùng, asset thừa và code trùng lặp**, xoá những gì chắc chắn chết, rồi chạy **test của chính bạn** sau mỗi lần xoá: cái nào vượt qua thì giữ, cái nào làm hỏng thì trả lại. Mọi thay đổi hoàn tác được byte-for-byte.

### Bước 18.1. Cài đặt

Kiểm tra Node.js và npm:

```bash
node --version
npm --version
```

Cài toàn cục:

```bash
npm install -g @el4cteo/shrink-anything
shrink-anything --version
command -v shrink-anything
```

Cài từ Rust nếu không dùng npm: `cargo install shrink-anything`. Bản npm và bản crates cùng dự án, cùng tên lệnh.

Nếu đã cài, bỏ qua bước này.

### Bước 18.2. Cấu hình Cursor

Thêm mục sau vào `mcpServers` của `~/.cursor/mcp.json`:

```json
"shrink-anything": {
  "command": "shrink-anything",
  "args": ["mcp"]
}
```

Hoặc không cài global, dùng `npx` (theo hướng dẫn chính thức của npm package):

```json
"shrink-anything": {
  "command": "npx",
  "args": ["-y", "@el4cteo/shrink-anything", "mcp"]
}
```

Cách `npx` không cần bước cài global nhưng tải package mỗi lần khởi động server; nên ghim phiên bản (`@el4cteo/shrink-anything@0.1.3`) nếu cần tái lập đúng. Kiểm tra JSON và Reload Window.

### Bước 18.3. Khả năng (tools)

Server có 8 tool stdio:

| Tool | Việc | Tham số chính |
|---|---|---|
| `shrink_scan` | Liệt kê cái có thể xoá, **không** thay đổi gì | `path`, `library` |
| `shrink_cut` | Xoá candidate an toàn rồi chạy check; cái vỡ thì trả lại | `check` (mảng lệnh), `aggressive`, `only`, `max_runs` |
| `shrink_task` | Phần cần phán đoán: code trùng để gộp, candidate rủi ro để xem lại | `path`, `library` |
| `shrink_verify` | Chạy check hiện tại; fail nếu check exit khác 0 hoặc chạy **ít test hơn** lần đầu | `check`, `path` |
| `shrink_undo` | Hoàn tác lần cắt gần nhất (`all` cho mọi lần, `force` để bỏ qua kiểm tra file đã đổi) | `all`, `force` |
| `shrink_report` | Báo cáo trước/sau dạng markdown + `.shrink/report.md` + `.shrink/report.svg` | `path`, `library` |
| `shrink_weigh` | Cân trọng lượng build: byte theo loại file, file nặng nhất, file bị lưu hai lần | `paths` (ví dụ `["dist"]`) |
| `shrink_status` | Lệnh check hiện tại, số đo trước lần cắt đầu, và lịch sử mọi lần chạy | `path` |

Mặc định `library` được đoán theo từng ngôn ngữ: library giữ tên public, app thì không. Ghi đè bằng `library: true|false`.

### Bước 18.4. Kiểm thử

Chỉ đọc trước, không cắt gì:

```text
Use the shrink-anything MCP. Call shrink_scan on this project with no changes, then shrink_status, and report the dead code, dead files, unused dependencies and duplicated code it found, with the counts. Do not run shrink_cut.
```

### Bước 18.5. Vòng lặp cắt và kiểm chứng

Đây là cách dùng đầy đủ, mỗi bước một tool:

1. `shrink_scan` — xem cái gì có thể xoá.
2. `shrink_cut` với `check` là lệnh chứng minh project chạy được (ví dụ `["uv", "run", "--locked", "--no-sync", "pytest"]`) — xoá rồi kiểm chứng.
3. `shrink_task` — phần cần phán đoán (code trùng, candidate rủi ro): Agent tự sửa, rồi gọi `shrink_verify`.
4. `shrink_verify` — chạy check lần nữa.
5. `shrink_report` — xuất báo cáo trước/sau.
6. `shrink_undo` — hoàn tác nếu cần.

Một lệnh CLI duy nhất cho phần cơ bản:

```bash
shrink-anything go --agent claude -- uv run --locked --no-sync pytest
```

### Bước 18.6. Hướng dẫn sử dụng và giới hạn

- **Cut chỉ đáng tin khi có check.** Không có test ⇒ `scan` cho danh sách, không phải cut để tin. Một check vốn đã fail bị từ chối ngay.
- **Không bao giờ sửa test để cho check pass.** Đó là mất kiểm chứng, không phải rút gọn.
- **Chạy trong bản sao cô lập** khi project có thao tác phá hủy, `.git` cần giữ nguyên, hoặc có thư mục tham khảo phải loại trừ (xem Bước 9). `undo` khôi phục byte-for-byte nhưng chỉ trong phạm vi các lần cắt của shrink-anything.
- Công cụ đếm **tên** được nhắc tới, không dựng call graph ⇒ có thể **bỏ sót** code chết, nhưng không tạo ra code chết giả. Public method, export của library, class do framework đăng ký và file theo convention được xếp vào "cần phán đoán", chỉ xoá khi bật `aggressive`.
- **Test không bao giờ bị đụng tới.**
- Nhiều ngôn ngữ được hỗ trợ (Python, JS/TS, Rust, Go, Java, Kotlin, C#, C, C++, PHP, Ruby, Swift, Dart, Lua, Elixir, Shell); file text khác (HTML, Vue, Svelte, YAML, SQL, template) chỉ được đọc để tìm tên.
- `shrink_weigh` cần thư mục build; project không có build output thì bỏ qua bước này.
- `shrink-anything` là công cụ **rút gọn**, khác `fast-anything` (tối ưu hiệu năng). Cả hai đều nằm ngoài quy trình audit chỉ đọc của Bước 9–10.

## Bước 19. rust-anything MCP — Viết lại app bằng Rust và chứng minh hành vi giống nhau

**Phạm vi:** Global MCP. Server stdio cục bộ, cài bằng npm hoặc cargo, không cần API key.

Repository: <https://github.com/erkamyaman/rust-anything>  
Website: <https://rustanything.ai/>  
Tài liệu cài đặt: <https://rustanything.ai/docs/introduction/install>  
Cấu hình agent: <https://rustanything.ai/docs/introduction/agents>  
Danh sách MCP tool: <https://rustanything.ai/docs/reference/mcp-tools>

rust-anything **không dịch code tự động**. Nó *ghi lại* (record) hành vi của code gốc, sinh khung crate Rust và wrapper, rồi *phát lại* (replay) từng case đã ghi lên bản Rust. Agent — hoặc chính bạn — viết `src/port.rs`. Chỉ khi `gate` pass thì port mới được coi là xong.

Vòng lặp chuẩn cho **một unit**:

```text
profile ──> analyze ──> bridge ──> record ──> port.rs ──> build ──> diff ──> shadow ──> gate
  đo chỗ     lập kế     khung crate  ghi hành vi   bạn viết   biên dịch   so khớp   chạy song   xong khi
  nào nặng   hoạch động  + wrapper    của gốc        Rust                              song      gate pass
```

### Bước 19.1. Yêu cầu môi trường

Bản npm đóng gói sẵn binary, nên **không cần Rust toolchain** để dùng. Chỉ cần Rust khi bạn muốn build từ mã nguồn, cài bằng cargo, hoặc làm việc với bridge wasm.

| Thành phần | Cần cho | Kiểm tra |
|---|---|---|
| Node.js + npm | cài đặt qua npm, và chạy workload Node | `node --version`, `npm --version` |
| Rust + Cargo | cài đặt qua cargo, build từ mã nguồn, target wasm | `rustc --version`, `cargo --version` |
| Rust runtime của **ngôn ngữ gốc** | `record`/`diff`/`bench` chạy code gốc trong runtime của chính nó | xem bảng bên dưới |

Cài Rust toolchain (nếu chưa có): <https://rustup.rs/>

```bash
curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh
```

Runtime cần cho từng ngôn ngữ gốc:

| Ngôn ngữ gốc | Runtime tối thiểu |
|---|---|
| TypeScript / JavaScript | Node 22.6+ |
| Python, C (ctypes) | Python 3.9+; C cần thêm C compiler |
| Go | Go 1.22+ |
| Ruby | Ruby 3+ (magnus không build trên bản cũ hơn) |
| Java | JDK 17+ (`javac` và `java`) |
| Kotlin | `kotlinc` |
| PHP | PHP 8+ kèm extension FFI (`ext-ffi`) |
| C# | .NET SDK (`dotnet`) |
| PowerShell | PowerShell 7.4+ (`pwsh`) |
| Swift | Swift 5.9+ (`swiftc`) |

Bridge wasm cần thêm:

```bash
rustup target add wasm32-unknown-unknown
cargo install wasm-bindgen-cli --version <phiên bản wasm-bindgen của crate> --locked
```

`build` sẽ in ra đúng phiên bản `wasm-bindgen-cli` cần dùng.

### Bước 19.2. Cài đặt trên Ubuntu

**Cách A — npm (khuyến nghị, không cần Rust toolchain):**

```bash
npm install -g rust-anything@latest
rust-anything --version
command -v rust-anything
```

**Cách B — cargo (build từ mã nguồn, cần Rust toolchain):**

```bash
cargo install rust-anything
rust-anything --version
command -v rust-anything
```

**Cách C — gói `.deb` của release (không cần cargo/npm):**

Mỗi release trên GitHub có file `.deb` cho x86_64 (`amd64`) và arm64. Tải đúng bản cho máy rồi cài:

```bash
sudo apt install ./rust-anything_*_amd64.deb   # hoặc ./rust-anything_*_arm64.deb
```

Chưa có kho apt, nên `apt upgrade` **không** cập nhật bản này; phải tải `.deb` của release mới và cài lại theo cách trên.

**Cách D — Homebrew (nếu dùng trên Linux):**

```bash
brew install erkamyaman/tap/rust-anything
```

### Bước 19.3. Đăng ký MCP server vào Cursor

```bash
rust-anything setup
```

`setup` tự thêm MCP server vào các agent mà nó tìm thấy (Claude Code, Codex, Cursor, Gemini CLI, OpenCode) và cài workflow skill ở nơi agent đọc skill. Với **Cursor** nó ghi vào `~/.cursor/mcp.json`. Lệnh giữ nguyên các mục khác, chạy lại được, và `--remove` gỡ đúng các mục của rust-anything.

Trước khi sửa một file đã tồn tại, `setup` lưu một bản sao cạnh nó (`.rust-anything.bak`); bản sao này **không** bị `--remove` xoá.

Đăng ký bằng tay (nếu không dùng `setup`), thêm vào `mcpServers` của `~/.cursor/mcp.json`:

```json
"rust-anything": {
  "command": "rust-anything",
  "args": ["mcp"]
}
```

Hoặc dùng đường dẫn tuyệt đối nếu Cursor không tìm thấy executable trong PATH:

```json
"rust-anything": {
  "command": "/home/YOUR_USER/.local/bin/rust-anything",
  "args": ["mcp"]
}
```

Thay đường dẫn bằng kết quả `command -v rust-anything`. Kiểm tra JSON rồi Reload Window:

```bash
python3 -m json.tool ~/.cursor/mcp.json
python3 -c 'import json,pathlib; print(list(json.loads((pathlib.Path.home()/".cursor/mcp.json").read_text())["mcpServers"]))'
```

### Bước 19.4. Kiểm tra cài đặt

```bash
rust-anything --version
rust-anything doctor
```

`doctor` kiểm tra các runtime của ngôn ngữ, cấu hình agent và MCP server, in ra **lệnh sửa** cho từng vấn đề, và **exit 1** nếu thiếu thứ bắt buộc. Dùng `--json` để lấy cùng kết luận ở dạng máy đọc được:

```bash
rust-anything doctor --json
```

Trên máy người dùng, `doctor` báo `ok` cho `cargo` 1.100.1, `node` v24.22.1, `python3` 3.14.10, `cc` 13.3.0 và `java` 21.0.13.1; các runtime còn lại (`go`, `ruby`, `javac`, `kotlinc`, `php`, `dotnet`, `pwsh`, `swiftc`, wasm, Android NDK) bị báo `missing` và đánh dấu **optional** — thiếu chúng chỉ bỏ qua phần test tương ứng, không làm hỏng port.

Sau khi cấu hình, mở Cursor → Settings → Tools & MCP và xác nhận server `rust-anything` có dấu xanh.

### Bước 19.5. Khả năng (tools)

Server có **31 tool stdio** (đã đối chiếu với server đang chạy trên máy người dùng ngày 06/12/2026: rust-anything 5.1.1):

| Nhóm | Tools | Việc |
|---|---|---|
| Lập kế hoạch | `analyze` | Vẽ bản đồ repository: unit, thứ tự port (wave), rủi ro kèm `file:line`, bridge cho từng unit, dependency nào hợp crate nào, `start_here` |
| Đo hiệu năng | `profile` | Chạy workload thật dưới profiler của ngôn ngữ, xếp hạng hàm nóng theo thời gian bao hàm |
| Khung port | `bridge`, `refresh` | Sinh crate Rust + wrapper (napi-rs, wasm-bindgen, PyO3); `refresh` sinh lại bindings sau khi đổi chữ ký trong `port.rs` |
| Ghi lại | `record` | Chạy code gốc trên input biên (non-ASCII, emoji, -0, NaN…) và lưu kết quả thành `cases.jsonl` |
| Kiểm chứng | `build`, `diff`, `bench`, `fuzz`, `shadow`, `gate` | Build crate; phát lại case và liệt kê chỗ lệch; đo tốc độ; differential test bằng seed mới; chạy song song gốc–Rust; **cổng định nghĩa "xong"** |
| Bật/tắt | `enable`, `disable` | Bật unit trên code gốc (một khối đánh dấu trong file nguồn); `disable` gỡ đúng các dòng đó, file về byte-for-byte |
| Báo cáo | `report`, `log`, `map`, `rules` | Viết `REPORT.md` + `card.svg`; nhật ký audit `rust/audit.jsonl`; bản đồ port; các quy tắc hành vi phải giữ |
| Cả app | `app_record`, `app_replay`, `app_front_door`, `app_wire`, `app_lift`, `app_drift` | Ghi/replay hành vi cả CLI hoặc server; dựng cửa Rust; nối unit vào app; nâng thành app Rust thuần; phát hiện trôi |
| Nghĩa vụ | `obligations`, `obligations_check`, `obligations_fallbacks` | Đọc từ nguồn gốc những gì app cung cấp (export, lệnh, route, biến môi trường) và chỗ cố ý hỏng; phần nào chưa được case nào kiểm chứng |
| App mới | `new`, `spec_check` | Tạo app Rust mới theo spec trước; `spec_check` là phán quyết duy nhất |
| Vòng lặp | `go` | Chuỗi hot-path trong một lệnh: profile → bridge → record → port → build → diff → gate → bật |
| Tự kiểm | `selftest` | Kiểm tra chính bộ kiểm: cài sẵn port sai, xem `diff`/`gate` có chặn được không |

Server còn cung cấp hai prompt, `port_unit` và `port_whole_app`, dựng từ workflow skill.

### Bước 19.6. Kiểm thử (chỉ đọc)

```text
Use the rust-anything MCP. Call analyze on this repository with no changes, and report the units it found, the port order, the risks with their file:line, and start_here. Then call map and report the current port map. Do not run bridge, record, build, enable, go or app_lift.
```

`analyze` không ghi vào mã nguồn — nó chỉ lập kế hoạch.

### Bước 19.7. Hướng dẫn sử dụng và giới hạn

**Phải được cho phép trước khi migrate code.** Skill chính thức của rust-anything yêu cầu Agent làm đúng thứ tự: *profile → lập kế hoạch → **dừng lại chờ duyệt** → port từng unit → chứng minh → ship sau shadow → chỉ coi là xong khi `gate` pass*. Khi `gate` pass, skill yêu cầu Agent **báo cáo rồi dừng**, chờ đồng ý trước unit tiếp theo. Trong quy trình này hãy giữ nguyên điều đó: không tự ý chạy `go`, `enable`, `app_lift` hay `app_wire` mà không có yêu cầu rõ ràng của bạn.

**Phân loại rủi ro theo tool** (theo tài liệu chính thức, mỗi tool ghi rõ nó có thể chạm vào gì):

| Tool | Mức chạm |
|---|---|
| `analyze`, `profile`, `map`, `log`, `rules`, `obligations*` | Chỉ đọc |
| `record`, `diff`, `bench`, `fuzz`, `shadow`, `gate`, `selftest` | **Chạy code gốc hoặc lệnh của bạn** — có side effect ngoài đĩa |
| `bridge`, `refresh`, `build`, `package`, `report` | Ghi file trong thư mục crate `rust/` |
| `enable`, `disable`, `go`, `app_lift` | **Ghi đè file nguồn gốc** (chèn/xoá khối đánh dấu trong file code gốc) |

- **`enable` chèn code vào file nguồn gốc.** Đây là thay đổi lớn nhất: file nguồn của project bị sửa. `disable` gỡ lại đúng những dòng đó, để file về byte-for-byte — nhưng chỉ trong phạm vi các lần `enable` của rust-anything, và **không** hoàn tác được việc bạn tự sửa file.
- **`go` và `app_lift` chạy code gốc và ghi đè file.** `go` còn chạy một agent khác (`claude`, `codex`, hoặc lệnh đọc prompt từ stdin) để viết port — cần đồng ý rõ ràng trước khi chạy.
- **`record` chạy code gốc của bạn.** Nó sinh input biên và chạy chúng; code gốc có thể ghi file, gọi network hay chạm dữ liệu thật. Dùng `sandbox` để chạy trong sandbox (bubblewrap trên Linux — tool thiếu thì `record` **fail** chứ không chạy không sandbox), và dùng `test_command` để ghi lại chính các lệnh test của bạn.
- **Không dịch code tự động.** Agent viết `src/port.rs`; `diff` và `gate` mới quyết định port đúng hay sai. Đừng coi "biên dịch được" là "xong".
- **`gate` là phán quyết duy nhất.** Nó kiểm tra `cargo fmt`, `clippy -D warnings`, `cargo test`, audit `unsafe` (chỉ còn `unsafe` kèm comment `SAFETY`), không còn hàm `todo!`/`unimplemented!`, hành vi khớp mọi case đã ghi, input held-out khớp, port không hard-code giá trị đã ghi, không chạy lại code gốc và không đọc file recording. Không đạt thì `isError` và `verdict: "fail"`.
- **`enable` có thể bị từ chối** nếu case đã ghi lệch, recording cũ/bị sửa/rỗng, hoặc port chạy lại code gốc. `force` vượt qua các cấm đó — và ghi rõ vào `notes` cùng nhật ký audit. **Đừng dùng `force` để né kiểm chứng.**
- **Các cờ `accept_*` của `gate` làm lỏng bớt kiểm chứng.** `accept_known_diffs` cho phép case lệch, `accept_smaller_recording` cho phép recording ít case hơn, `accept_dropped` cho phép bỏ qua input không ghi được. Mỗi cái phải được xem xét và nêu rõ với bạn, không bật "cho có".
- **`float_tolerance` và `ignore_key_order` thay đổi tiêu chuẩn so khớp.** Chỉ nới khi sai khác là do làm tròn thật sự, và phải nói rõ giá trị đã dùng. Trên `gate`, `float_tolerance` trên `1e-6` cần thêm `allow_large_tolerance`.
- **`bridge` hỏi `end_state` trước khi sinh binding:** `replace` (xoá gốc sau cut-over), `bindings` (binding là API công khai, giữ lâu dài) hay `scaffold` (xoá binding sau cut-over). Đây là quyết định về API công khai ⇒ cần bạn chọn, không chọn hộ.
- **`app_lift` là bước nặng nhất:** nó biến cả app thành app Rust thuần. Công cụ **từ chối** (lỗi `obligations_open`) nếu còn nghĩa vụ chưa được case nào kiểm chứng, fallback rate chưa về 0, hoặc unit nào chưa qua `gate`. `obligations_check` cho biết cần làm gì với từng nghĩa vụ còn mở. Việc này chạy **trên bản sao trước**, và không bao giờ đụng vào code gốc.
- **Đường dẫn cần loại trừ.** `record`/`diff`/`analyze` quét cả repository. Thư mục tham khảu (`Docs/ACE_API__Gold_/`), môi trường ảo, cache và artifact phải bị loại trừ giống Bước 9, nếu không port sẽ nhặp cả code của người khác.
- **Chạy trong bản sao cô lập** khi project có thao tác phá hủy, `.git` cần giữ nguyên, hoặc có thư mục tham khảo phải loại trừ. `disable` hoàn tác được `enable` byte-for-byte, nhưng không hoàn tác được việc agent viết `src/port.rs` hay commit.
- **Đây là công cụ *chuyển đổi ngôn ngữ*, khác `fast-anything` (chỉ tối ưu phần nóng) và `shrink-anything` (chỉ rút gọn).** Cả ba đều nằm ngoài quy trình audit chỉ đọc của Bước 9–10.
- **Không có telemetry và không cần tài khoản.** `analyze` không dùng model và không tốn token.

### Bước 19.8. Cập nhật và gỡ

```bash
cargo install rust-anything                                     # cập nhật (Cargo)
npm install -g rust-anything@latest                             # cập nhật (npm)
brew upgrade rust-anything                                      # cập nhật (Homebrew)
rust-anything setup                                             # làm mới cấu hình agent
```

```bash
rust-anything setup --remove && cargo uninstall rust-anything   # gỡ (Cargo)
rust-anything setup --remove && npm uninstall -g rust-anything  # gỡ (npm)
rust-anything setup --remove && sudo apt remove rust-anything   # gỡ (.deb)
```

## Bước 20. Kiểm tra cấu hình tổng hợp và workflow nghiên cứu

Không ghi đè file global bằng các đoạn JSON riêng lẻ. Mọi server phải là các mục ngang hàng bên trong `mcpServers`. Sau khi thêm từng công cụ:

```bash
python3 -m json.tool ~/.cursor/mcp.json
python3 -c 'import json,pathlib; print(list(json.loads((pathlib.Path.home()/".cursor/mcp.json").read_text())["mcpServers"]))'
```

Kiểm tra Global MCP: fast-anything (tùy chọn), analyzer, python-checkup, semgrep, alphaxiv, scholar, arxsource, sympy, google-stitch, shrink-anything, rust-anything. Origin do Cursor cung cấp nếu có. MemoryGraph chỉ xuất hiện từ `.cursor/mcp.json` riêng của project. Skills và thư viện UV không xuất hiện như MCP server.

### Bước 20.1. Prompt nghiên cứu tổng hợp

```text
Act as a senior Computer Science and AI research scientist. Use relevant installed Scientific Agent Skills, alphaXiv, Scholar MCP, ArxSource and SymPy MCP.
1. Define the research question and assumptions.
2. Identify foundational and recent papers; verify titles, DOI/arXiv IDs and publication status.
3. Read relevant methods and limitations, compare baselines and check implementation links.
4. Verify mathematical derivations with SymPy where appropriate.
5. Propose falsifiable hypotheses, experimental controls, ablations and statistical evaluation.
6. Separate verified evidence, inference and unverified hypotheses. Report missing full text and failed tool calls.
Do not modify source code, tests, settings, dependencies, Git history or memory databases. Exclude Reference-System/ entirely. Do not use Fast-anything, Shrink-anything or rust-anything. Do not upload private project data. Present findings in Vietnamese directly in chat.
```

Trong audit chỉ đọc, các quy định cách ly và bảo vệ project ở Bước 9–11 vẫn được ưu tiên. Không tự lưu paper hoặc ghi memory trong project nếu chưa được phép. Remote research tools chỉ nhận câu truy vấn học thuật đã loại bỏ thông tin nội bộ. Việc cài các công cụ không bảo đảm Agent tự động dùng đúng: kiểm tra tool calls thực tế và bật phê duyệt khi cần.


## Phụ lục A. Fast-anything (tùy chọn, ngoài phạm vi audit)

Repository: <https://github.com/EL4CTEO/fast-anything>

Nếu đã cài và kết nối, bỏ qua. Nếu chưa cài, kiểm tra Node.js và npm:

```bash
node --version
npm --version
npm install -g @el4cteo/fast-anything
fast-anything --help
command -v fast-anything
```

Nếu cần biên dịch Rust và chưa có Rust, xem <https://rustup.rs/> để cài Rust toolchain. Có thể cần `build-essential`, Python profiler và các công cụ khác tùy tác vụ; dùng `fast-anything doctor` nếu phiên bản hỗ trợ.

Thêm mục sau vào bên trong `mcpServers` hiện có (điều chỉnh đường dẫn nếu Cursor không tìm thấy executable):

```json
"fast-anything": {
  "command": "fast-anything",
  "args": ["mcp"]
}
```

Đây chỉ là một mục JSON, không phải toàn bộ file. Kiểm tra kết nối như Bước 6. Không sử dụng server này trong quy trình chỉ điều tra lỗi.

## Phụ lục B. Dọn các thư mục demo cũ (tùy chọn)

Nếu trước đây đã tạo `~/crosshair-test` và `~/hypothesis-test` chỉ để thử công cụ, kiểm tra nội dung trước:

```bash
ls -ld ~/crosshair-test ~/hypothesis-test
```

Nếu chắc chắn không còn dữ liệu cần giữ, có thể xóa tương tác:

```bash
rm -ri ~/crosshair-test ~/hypothesis-test
```

Nếu CrossHair đã cài trong project, có thể gỡ bản global dư thừa bằng `uv tool uninstall crosshair-tool`. Không ảnh hưởng bản cài trong project.

## Tài liệu tham khảo

- MemoryGraph: <https://github.com/memory-graph/memory-graph>
- MemoryGraph Cursor setup: <https://memorygraph.dev/docs/quickstart/cursor/>
- MemoryGraph configuration: <https://memorygraph.dev/docs/configuration/>
- UV: <https://docs.astral.sh/uv/>
- Cursor MCP: <https://cursor.com/docs/context/mcp>
- Python-checkup: <https://pypi.org/project/python-checkup/>
- Analyzer: <https://anselmoo.github.io/mcp-server-analyzer/tools/>
- Semgrep MCP: <https://github.com/semgrep/semgrep/tree/develop/cli/src/semgrep/mcp>
- CrossHair: <https://crosshair.readthedocs.io/>
- Hypothesis: <https://hypothesis.readthedocs.io/>
- Pytest: <https://docs.pytest.org/>
- Pytest-cov: <https://pytest-cov.readthedocs.io/>
- Mutmut: <https://mutmut.readthedocs.io/>
- BugHunt: <https://github.com/carterlasalle/bughunt>
- deptry: <https://deptry.com/>
- Fast-anything: <https://github.com/EL4CTEO/fast-anything>
- Shrink-anything: <https://github.com/EL4CTEO/shrink-anything>
- Shrink-anything (npm): <https://www.npmjs.com/package/@el4cteo/shrink-anything>
- rust-anything: <https://github.com/erkamyaman/rust-anything>
- rust-anything (npm): <https://www.npmjs.com/package/rust-anything>
- rust-anything (crates.io): <https://crates.io/crates/rust-anything>
- rust-anything Quick start: <https://rustanything.ai/docs/introduction/quick-start>
- rust-anything Install: <https://rustanything.ai/docs/introduction/install>
- rust-anything Set up your agent: <https://rustanything.ai/docs/introduction/agents>
- rust-anything MCP tools: <https://rustanything.ai/docs/reference/mcp-tools>
- Google Stitch MCP: <https://stitch.withgoogle.com/docs/mcp/setup/>
- Google Stitch Skills (tham khảo cấu hình MCP): <https://github.com/google-labs-code/stitch-skills>

- alphaXiv MCP: <https://www.alphaxiv.org/docs/mcp>
- Scholar MCP: <https://github.com/Liyux3/scholar-mcp>
- ArxSource: <https://github.com/nicolaiprodromov/arxsource>
- Scientific Agent Skills: <https://github.com/K-Dense-AI/scientific-agent-skills>
- Skills CLI: <https://github.com/vercel-labs/skills/blob/main/docs/commands.md>
- SymPy MCP (commit cố định): <https://github.com/sdiehl/sympy-mcp/tree/59ac6f9ae03e6b2eaa31676f45239ed8a5ad3975>

**Giới hạn xác minh:** Cấu hình MCP và cách xử lý lỗi được tổng hợp từ quá trình cài đặt đã trao đổi và tài liệu công khai. Các lệnh chưa được chạy lại trên một máy Ubuntu sạch trong phiên tạo tài liệu này. Phiên bản công cụ có thể thay đổi cú pháp; ưu tiên `--help` của phiên bản thực tế và kiểm tra từng công cụ trước khi tiếp tục.

Bước 17 (Google Stitch) và Bước 18 (Shrink-anything) được đối chiếu với tài liệu chính thức và với server đang chạy trên máy người dùng ngày 06/12/2026: Google Stitch 18 tool chức năng trên remote `https://stitch.googleapis.com/mcp`, shrink-anything 0.1.3 với 8 tool stdio qua `shrink-anything mcp`. Cả hai server đã có trong `~/.cursor/mcp.json`. Cách xác thực OAuth của Stitch **chưa** được kiểm thử; hướng dẫn dùng API key đã được dùng thực tế.

Bước 19 (rust-anything) được đối chiếu với tài liệu chính thức trên `rustanything.ai` và với server đang chạy trên máy người dùng ngày 06/12/2026: rust-anything 5.1.1 với **31 tool stdio** qua `rust-anything mcp`, đã có trong `~/.cursor/mcp.json` (đường dẫn tuyệt đối tới binary của npm). `rust-anything doctor` trên máy đó báo `ok` cho `cargo`, `node`, `python3`, `cc` và `java`; các runtime còn lại bị báo `missing` và đánh dấu optional. Các cách cài bằng npm, cargo và `.deb` của release trên Ubuntu được lấy từ tài liệu chính thức; **cách cài `.deb` chưa được chạy thử** trên máy này (bản đang chạy cài qua npm). Không có lệnh nào trong Bước 19 được chạy để sửa mã nguồn của bất kỳ project nào.
