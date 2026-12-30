# Hướng dẫn cài đặt Cursor — Python Audit, Knowledge Graph và AI Research và Context Optimization (V8)

**Môi trường:** Ubuntu/Linux, Cursor, Python, Astral UV.  
**Mục tiêu:** Phân tích toàn bộ dự án Python, tìm lỗi tiềm tàng, kiểm tra logic, bảo mật, chất lượng kiểm thử và thiết lập bộ nhớ Knowledge Graph riêng cho từng dự án; bổ sung nghiên cứu Computer Science, AI, toán học và Agent Skills.  
**Cập nhật:** 27/12/2026. V8 — kế thừa toàn bộ V7 (bao gồm Graphify), bổ sung RTK (30), Headroom (31), workflow phối hợp có điều kiện với Graphify và MemoryGraph (32).

> Fast-anything, Shrink-anything và rust-anything là công cụ tối ưu hiệu năng, rút gọn codebase và chuyển đổi ngôn ngữ, không thuộc quy trình điều tra lỗi bên dưới. Hướng dẫn cài đặt của chúng được giữ ở phụ lục (Fast-anything), Bước 18 (Shrink-anything) và Bước 19 (rust-anything) để tham khảo. Không cần tạo các project demo hoặc thư mục thử nghiệm trong quá trình cài đặt.
>
> Agent Engineering Handbook (Bước 20), Cursor Rules Generator (Bước 21) và Rulesync (Bước 22) là nhóm công cụ quản lý **rule**, nằm ngoài quy trình audit chỉ đọc ở Bước 9–10: Cursor Rules Generator và Rulesync đều **ghi file** vào project. Quy trình phối hợp của ba công cụ nằm ở Bước 23.

> Nhóm audit kiến trúc: PySCN (25), MCP Architect (26) và Rope MCP (27). Hai MCP sau đã được người dùng xác nhận cài thành công. Dùng quy trình riêng Bước 28 để phân tích và đề xuất tái cấu trúc; Rope chỉ được ghi file sau khi có duyệt rõ ràng. Không sử dụng write tools trong bug audit Bước 9–10.

> **Nhóm tối ưu context V8:** RTK là CLI + Cursor global hook; Headroom là global MCP nén theo yêu cầu, không phải proxy bắt buộc. Chúng không thay thế audit và không bắt buộc phải kết hợp với hai Knowledge Graph. Xem Bước 30–32. Từ V8, ưu tiên mở file cấu hình bằng lệnh `cursor` thay vì Nano; `cursor -r` để dùng lại cửa sổ.

## Bước 1. Hiểu cách tổ chức công cụ

| Công cụ | Chức năng | Vị trí cài đặt |
|---|---|---|
| Analyzer | Static analysis, type checking, dead code | Global MCP |
| PySCN | Phân tích cấu trúc, dependency, coupling/cohesion, module communities | Global MCP + cấu hình project (Bước 25) |
| MCP Architect | Tổng quan kiến trúc, import graph, impact, hotspots | UV tool + Project MCP (Bước 26) |
| Rope MCP | Tái cấu trúc Python, di chuyển module, cập nhật imports | UV tool + Project MCP; chỉ ghi sau duyệt (Bước 27) |
| Python-checkup | Đánh giá chất lượng toàn dự án | Global MCP |
| Semgrep | Phát hiện lỗi và mẫu code nguy hiểm | Global MCP |
| MemoryGraph | Bộ nhớ Knowledge Graph lâu dài | Project MCP + database riêng |
| Graphify | Knowledge Graph cấu trúc codebase | Global UV tool + Project MCP (Bước 29) |
| RTK | Rút gọn output Shell khi Agent chạy lệnh | Global CLI + Cursor global hook (Bước 30) |
| Headroom | Nén context theo yêu cầu và truy xuất bản gốc tạm thời | Global UV tool + Global MCP (Bước 31) |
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
| Agent Engineering Handbook | Chuẩn kỹ thuật, luật tham chiếu, Agent Skills | Project MCP (clone cục bộ) + Skills |
| Cursor Rules Generator | Phân tích project, sinh Cursor Rules | Global MCP |
| Rulesync | Quản lý, validate, đồng bộ rule nhiều agent | Global MCP |
| alphaXiv | Tìm và đọc paper AI | Global Remote MCP |
| Scholar MCP | Literature review, citation graph | Global MCP |
| ArxSource | Paper-to-code, PDF, semantic search | Global MCP |
| SymPy MCP | Symbolic Mathematics | Global MCP (chạy module) |
| Scientific Agent Skills | Phương pháp nghiên cứu | Project Skills |

Global MCP chỉ cần cài một lần. Riêng MemoryGraph cài executable một lần nhưng chỉ đăng ký MCP và tạo database tại từng project (Bước 11). Graphify cũng cài executable một lần và đăng ký MCP riêng từng project, với graph/cache riêng (Bước 29). RTK chỉ dùng global hook (30), Headroom dùng global MCP (31); phối hợp bốn công cụ là tùy chọn (32). Các thư viện kiểm thử nên được cài trong môi trường của từng dự án để truy cập đúng dependencies. Không cần mua thêm gói AI để chạy các công cụ cục bộ; một số tính năng dịch vụ nâng cao có thể yêu cầu tài khoản riêng. Trên máy mới, nếu dùng MCP npm, chuẩn bị Node/NVM ở Phụ lục A.1 trước Bước 15, 18–22. Với bất kỳ MCP npm nào lỗi PATH trong Cursor, dùng nguyên tắc tìm launcher và runtime thực tế ở A.4–A.8; không áp dụng mẫu JavaScript của Fast-anything cho binary native.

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
umask 077
mkdir -p ~/.cursor
if [ -f ~/.cursor/mcp.json ]; then
  cp ~/.cursor/mcp.json "${HOME}/.cursor/mcp.json.bak.$(date +%Y%m%d-%H%M%S-%N)"
fi
cursor ~/.cursor/mcp.json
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
python3 -m json.tool ~/.cursor/mcp.json > /dev/null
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

Do NOT use Fast-anything, Shrink-anything or rust-anything. Do NOT invoke Rope write tools or tools that create project metadata. Do NOT use Cursor Rules Generator, Rulesync generate/import/convert, or any tool that writes rule files. Completely exclude Reference-System/ and all its descendants from every scan, file read, index, test, coverage calculation and temporary copy. Exclude virtual environments, caches and generated artifacts from source analysis.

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
cursor .cursor/mcp.json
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
python3 -m json.tool .cursor/mcp.json > /dev/null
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
cursor .cursor/rules/06-memory.mdc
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
│       └── 06-memory.mdc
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

### Bước 12.1. Dùng API key trong cấu hình Global MCP của Cursor

1. Đăng nhập [alphaXiv](https://www.alphaxiv.org/), vào **Settings → MCP/API** và tạo API key. Khi nhận được key hợp lệ, alphaXiv bỏ qua bước cấp quyền OAuth trên trình duyệt.
2. Sao lưu cấu hình theo Bước 6.2 rồi mở file tổng của Cursor từ terminal.

```bash
cursor -r ~/.cursor/mcp.json
```

3. Trong `mcpServers`, tìm và **thay riêng mục `"alphaxiv"`** bằng đoạn dưới đây. Nếu chưa có, thêm mục này cùng cấp với các server khác. Dùng dấu phẩy giữa hai mục liền nhau. Giữ nguyên các server còn lại.

```json
"alphaxiv": {
  "url": "https://api.alphaxiv.org/mcp/v1",
  "headers": {
    "Authorization": "Bearer YOUR_API_KEY"
  }
}
```

4. Trong file cấu hình trên máy, chỉ thay `YOUR_API_KEY` bằng key vừa tạo. Giữ nguyên chữ `Bearer`, một dấu cách sau đó và cặp dấu nháy kép. Nhấn **Ctrl+S**.

**Bảo mật.** Cách dán trực tiếp lưu key dưới dạng văn bản thuần trong file và các bản sao lưu sau này. Không đưa key vào tài liệu, Git, ảnh chụp hoặc chat. Nếu đã đặt biến môi trường `ALPHAXIV_API_KEY` cho tiến trình Cursor, có thể thay riêng dòng `Authorization` bằng dòng dưới đây để tránh ghi key vào file.

```json
"Authorization": "Bearer ${env:ALPHAXIV_API_KEY}"
```

5. Kiểm tra cú pháp mà không in nội dung cấu hình ra terminal.

```bash
python3 -m json.tool ~/.cursor/mcp.json > /dev/null && echo "JSON hợp lệ"
```

6. Khi thấy `JSON hợp lệ`, nhấn **Ctrl+Shift+P → Developer: Reload Window**. Vào **Cursor Settings → Tools & MCP**, bật lại `alphaxiv` và chạy thử ở Bước 12.2. Kiểm tra cú pháp chưa xác nhận key có hiệu lực.

**Nếu Cursor vẫn mở OAuth hoặc báo 401**, kiểm tra xem còn nguyên `YOUR_API_KEY` hay thừa chữ `Bearer` không. Nếu dùng biến môi trường, thoát hẳn Cursor rồi mở lại từ terminal đã đặt biến. Kiểm tra thêm xem `.cursor/mcp.json` trong project có khai báo trùng `alphaxiv` chỉ với `url` hay không.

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
python3 -m json.tool ~/.cursor/mcp.json > /dev/null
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
Use actual Google Stitch MCP calls to list my Stitch projects. Report whether authentication and listing work; do not create, update, generate or delete anything. If a write smoke test is needed, propose it and wait for explicit approval. Do not modify any local project files.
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

shrink-anything tìm **code chết, file chết, dependency không dùng, asset thừa và code trùng lặp**, xoá những gì chắc chắn chết, rồi chạy **test của chính bạn** sau mỗi lần xoá: cái nào vượt qua thì giữ, cái nào làm hỏng thì trả lại. Công cụ có cơ chế hoàn tác; không giả định hoàn tác bao phủ mọi thay đổi bên ngoài tool hoặc thay đổi đồng thời. Luôn dùng Git checkpoint và kiểm tra diff.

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

Cách `npx` không cần bước cài global nhưng có thể tải hoặc dùng package từ cache khi khởi động server; nên ghim phiên bản (`@el4cteo/shrink-anything@0.1.3`) nếu cần tái lập đúng. Kiểm tra JSON và Reload Window.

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

Bản npm đóng gói sẵn binary, nên không cần Rust toolchain để cài CLI/khởi động MCP. Khi biên dịch port Rust (kể cả bridge native) cần Rust/Cargo và công cụ build phù hợp; wasm cần thêm target và công cụ riêng.

| Thành phần | Cần cho | Kiểm tra |
|---|---|---|
| Node.js + npm | cài đặt qua npm, và chạy workload Node | `node --version`, `npm --version` |
| Rust + Cargo | cài đặt qua cargo, build từ mã nguồn, target wasm | `rustc --version`, `cargo --version` |
| Runtime của **ngôn ngữ gốc** | `record`/`diff`/`bench` chạy code gốc trong runtime của chính nó | xem bảng bên dưới |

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
# Thay X.Y.Z bằng đúng phiên bản wasm-bindgen mà build yêu cầu:
cargo install wasm-bindgen-cli --version X.Y.Z --locked
```

`build` sẽ in ra đúng phiên bản `wasm-bindgen-cli` cần dùng.

### Bước 19.2. Cài đặt trên Ubuntu

**Cách A — npm (khuyến nghị, không cần Rust toolchain):**

```bash
npm install -g rust-anything@5.2.0
rust-anything --version
command -v rust-anything
```

Phiên bản `5.2.0` được ghim để tái lập môi trường đã xử lý lỗi ngày 07/12/2026. Nếu chủ động chọn bản mới hơn, xem `npm view rust-anything version`, cài phiên bản đã chọn và chạy lại Bước 19.3–19.4. Không cài đồng thời qua npm và Cargo để tránh nhiều executable cùng tên. Nếu dùng NVM, kích hoạt đúng Node trước khi cài; không dùng `sudo npm install -g`.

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

Khuyến nghị chỉ đăng ký cho Cursor. Tắt riêng server rust-anything trong Cursor nếu đang bật; không chạy setup khi một tiến trình khác đang sửa cùng file cấu hình.

```bash
umask 077
mkdir -p "$HOME/.cursor"
if [ -f "$HOME/.cursor/mcp.json" ]; then
  python3 -m json.tool "$HOME/.cursor/mcp.json" > /dev/null &&
    cp "$HOME/.cursor/mcp.json" "$HOME/.cursor/mcp.json.bak.$(date +%Y%m%d-%H%M%S-%N)"
fi
```

Nếu kiểm tra JSON hoặc backup báo lỗi, dừng và sửa trước khi chạy tiếp.

```bash
rust-anything setup --help
rust-anything setup --agent cursor
```

`--agent cursor` chỉ đăng ký cho Cursor, ghi vào `~/.cursor/mcp.json`; đây cũng là lệnh đã sửa thành công sự cố sau khi nâng cấp 5.2.0 (Bước 19.9). `setup` không kèm `--agent` sẽ đăng ký cho tất cả agent được phát hiện; chỉ dùng nếu chủ động muốn như vậy. Lệnh setup giữ các mục khác, có thể chạy lại; xem `setup --help` trước khi dùng `--remove`.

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

Thay đường dẫn bằng executable đúng của bản đã cài. Nếu cài npm, `command -v` có thể là launcher JavaScript hoặc symlink, không nhất thiết là binary native; ưu tiên đường dẫn mà `setup --agent cursor`/`doctor` xác nhận (Bước 19.9). Không dùng `node` để chạy binary Rust. Kiểm tra JSON rồi Reload Window:

```bash
python3 -m json.tool ~/.cursor/mcp.json > /dev/null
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

Trên máy người dùng ngày 07/12/2026, phiên bản 5.2.0 báo `ok` cho Cargo 1.100.1, Node v24.22.1, Python hệ thống 3.14.3, cc 13.3.0 và Java 21.0.13.1; server trả về 31 tools. Các runtime khác được đánh dấu **optional**; chỉ cần bổ sung khi workload/target thật sự yêu cầu. Python hệ thống không đồng nghĩa Python trong project UV. Bubblewrap không khởi động sandbox và cấu hình một số agent bị `outdated`; xem Bước 19.9.

Sau khi cấu hình, mở Cursor → Settings → Tools & MCP, kiểm tra danh sách tool thật, không chỉ dấu xanh. Nếu `doctor` exit 1 do agent khác bị outdated nhưng Cursor là mục tiêu duy nhất, xem riêng trạng thái `mcp server` và `Cursor mcp`.

### Bước 19.5. Khả năng (tools)

Server có **31 tool stdio** (ghi nhận ở 5.1.1 ngày 06/12/2026 và được `doctor` xác nhận số lượng ở 5.2.0 ngày 07/12/2026; danh sách thực tế kiểm tra qua `tools/list`):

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
| `analyze`, `map`, `log`, `rules`, `obligations*` | Theo tài liệu, các thao tác phân tích/truy xuất; vẫn kiểm tra schema và giới hạn scope |
| `profile`, `record`, `diff`, `bench`, `fuzz`, `shadow`, `gate`, `selftest` | **Có thể chạy code hoặc lệnh thực tế** — có side effect, không coi là audit chỉ đọc trên project gốc |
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

Chọn đúng **một** lệnh cập nhật phù hợp phương thức đã cài; không chạy cả ba:

```bash
# cargo install rust-anything --locked                         # cập nhật (Cargo)
npm install -g rust-anything@latest                            # cập nhật (npm)
# brew upgrade rust-anything                                  # cập nhật (Homebrew)
```

Sau khi cập nhật thành công, sao lưu cấu hình theo Bước 19.3, rồi chạy:

```bash
rust-anything --version
rust-anything setup --agent cursor
rust-anything doctor
```

```bash
rust-anything setup --agent cursor --remove                     # gỡ đăng ký Cursor (kiểm tra --help trước)
# Chọn đúng MỘT cách gỡ package đã cài; chỉ gỡ executable nếu agent khác không còn dùng:
# cargo uninstall rust-anything
# npm uninstall -g rust-anything
# sudo apt remove rust-anything
```

### Bước 19.9. Sự cố thực tế sau khi nâng cấp 5.2.0: Cursor báo unknown progress token

**Đã xử lý thành công trên máy người dùng ngày 07/12/2026.** Đây là hướng xử lý ưu tiên khi đã cài được CLI nhưng Cursor không kết nối được sau khi cập nhật. Không mặc định mọi lỗi progress token đều có cùng nguyên nhân.

#### 19.9.1. Nhận diện lỗi

Trong Cursor → Output → MCP Logs, lỗi đã gặp:

```text
createClient completed for server: user-rust-anything, connected=false,
error=Received a progress notification for an unknown token:
{"method":"notifications/progress","params":{"progress":1,"total":1,"message":"profile failed","progressToken":109}}
```

`progressToken` là định danh theo dõi tiến trình MCP, không phải API key. Không đủ căn cứ chỉ từ dòng này để khẳng định lỗi trong SDK hay profiling của ứng dụng.

#### 19.9.2. Chẩn đoán trước khi sửa

Mở Terminal (có thể đứng ở thư mục gốc project, không cần chuyển sang thư mục npm):

```bash
rust-anything --version
command -v rust-anything
type -a rust-anything
npm list -g rust-anything --depth=0
rust-anything doctor
```

Nếu đã cài bằng Cargo, thay bước kiểm tra npm bằng `cargo install --list`. Nếu CLI không chạy được, khắc phục PATH/Node trước (Phụ lục A); nếu doctor xác nhận server khỏe nhưng Cursor outdated, không cài lại Rust, Cargo hay npm.

Kết quả quan trọng thực tế trên máy cũ (đã rút gọn và ẩn username):

```text
rust-anything 5.2.0
ok        mcp server    .../rust-anything/node_modules/rust-anything-linux-x64/rust-anything mcp
                         answered with 31 tools
outdated  Cursor mcp    .../rust-anything/binaries/linux-x64/rust-anything
```

Cấu trúc package npm thay đổi: cấu hình Cursor còn trỏ đường dẫn `binaries/linux-x64/rust-anything` trong khi binary mới mà doctor xác nhận nằm tại `node_modules/rust-anything-linux-x64/rust-anything` bên trong package. Không giả định đường dẫn cũ luôn tồn tại hay luôn lỗi trên mọi phiên bản.

#### 19.9.3. Sửa bằng installer chính thức (cách đã thành công)

1. Dừng thao tác Agent đang chạy, tắt riêng rust-anything trong Tools & MCP. Không tắt các MCP khác.
2. Sao lưu và kiểm tra JSON theo Bước 19.3.
3. Chạy:

```bash
rust-anything setup --agent cursor
rust-anything doctor
```

4. Kiểm tra lại kết nối trong Cursor sau khi reload ở 19.9.5.

Không chạy `rust-anything setup` không tham số chỉ để sửa Cursor: lệnh đó có thể cập nhật Claude Code, Codex, Gemini CLI và OpenCode cùng lúc. `doctor` có thể tiếp tục trả mã 1 vì những agent khác outdated; không bắt buộc sửa chúng nếu không dùng. Trạng thái mục tiêu riêng là server trả tools và Cursor mcp không còn outdated.

#### 19.9.4. Kiểm tra cấu hình và binary trên máy hiện tại

Nếu cần kiểm tra chính xác file đã được setup sửa (không in toàn bộ JSON vì có thể chứa API key của MCP khác):

```bash
python3 -m json.tool "$HOME/.cursor/mcp.json" > /dev/null
python3 - <<'PY'
import json
import os
from pathlib import Path

p = Path.home() / ".cursor/mcp.json"
server = json.loads(p.read_text())["mcpServers"]["rust-anything"]
command = server["command"]
print("Command:", command)
print("Args:", server.get("args", []))
if os.path.isabs(command):
    assert os.path.isfile(command) and os.access(command, os.X_OK), "Binary không chạy được"
else:
    print("Command chưa là đường dẫn tuyệt đối; kiểm tra PATH của Cursor.")
PY
```

Dạng cấu hình **minh họa cho Linux x86_64, NVM, npm, Rust-anything 5.2.0**:

```json
"rust-anything": {
  "command": "/home/YOUR_USER/.nvm/versions/node/v24.22.1/lib/node_modules/rust-anything/node_modules/rust-anything-linux-x64/rust-anything",
  "args": ["mcp"]
}
```

Không copy nguyên mẫu này sang máy mới. `setup --agent cursor` là cách ưu tiên để chọn binary theo package và CPU hiện tại. Chỉ khi cần sửa thủ công trên đúng bản npm Linux x86_64, tìm binary bằng:

```bash
RA_BIN="$(npm root -g)/rust-anything/node_modules/rust-anything-linux-x64/rust-anything"
test -x "$RA_BIN" && "$RA_BIN" --version
```

Nếu không tìm thấy, đọc lại đường dẫn mà `rust-anything doctor` in ra. Không suy đoán tên package cho arm64 hoặc phiên bản khác. Với đường dẫn native đã xác minh, chỉnh đúng mục `rust-anything` trong `~/.cursor/mcp.json`, giữ nguyên mọi server khác. Không truyền binary Rust vào Node.js. Không đăng ký trùng cùng server ở cả global và project.

#### 19.9.5. Reload và nghiệm thu

Nhấn Ctrl+Shift+P → Developer: Reload Window (hoặc đóng hẳn và mở lại Cursor). Bật lại rust-anything; mở chat mới.

- `rust-anything --version` phải đúng bản dự định.
- `doctor` phải báo `ok mcp server`; ở 5.2.0 số tools ghi nhận là 31.
- `Cursor mcp` không còn outdated, Cursor liệt kê tools và log không còn lỗi trên khi kết nối.
- Gọi một tool phân tích đã xác minh không ghi file trên phạm vi được phép (Bước 19.6). Chưa chạy `profile`, `record`, `bridge`, `enable`, `go`, `app_lift` chỉ để thử kết nối.

**Kết quả thực tế:** người dùng đã xác nhận khắc phục thành công sau hướng dẫn đăng ký lại Cursor. Log doctor trước sửa chứng minh bản 5.2.0 có 31 tools; chưa có log doctor sau sửa hay benchmark/port thực tế được cung cấp. Vì vậy không suy diễn đã kiểm chứng mọi tool hoặc xác định chính xác cơ chế lỗi giao thức.

#### 19.9.6. Nếu lỗi vẫn tái diễn

Dùng MCP Inspector CLI (Node/npm đang hoạt động, xem A.7). Đọc đúng binary từ mục Cursor sau setup, rồi kiểm tra:

```bash
RA_BIN="$(python3 -c 'import json,pathlib; print(json.loads((pathlib.Path.home()/".cursor/mcp.json").read_text())["mcpServers"]["rust-anything"]["command"])')"
test -x "$RA_BIN" && npx -y @modelcontextprotocol/inspector \
  --cli "$RA_BIN" mcp --method tools/list
```

Đoạn trên dành cho cấu hình native tuyệt đối và `args: ["mcp"]`. Nếu setup tạo cấu hình khác, chạy Inspector với đúng command/args tương ứng.

| Kết quả | Xử lý |
|---|---|
| doctor báo Cursor outdated | Chạy lại setup có `--agent cursor`; xác minh binary được thay |
| Inspector cũng không initialize/tools/list được | Đọc stderr, kiểm tra runtime, binary, config và version; báo upstream nếu cần |
| Inspector trả tools nhưng Cursor lỗi | Kiểm tra Cursor version, log, config trùng global/local, reload; lỗi progress token còn có thể liên quan giao thức |
| Chỉ tool `profile` thất bại | Tách riêng lỗi workload/profiler, kiểm tra lệnh UV, cwd, input; không tự chạy lại workload thật để debug kết nối |

Issue tham khảo về race condition progress token của MCP SDK: <https://github.com/modelcontextprotocol/typescript-sdk/issues/2580>. Đây là khả năng tương thích cần điều tra nếu lỗi tái diễn, không phải nguyên nhân đã được chứng minh của sự cố này. Không tạo wrapper bỏ qua toàn bộ progress notification khi chưa có bằng chứng và kiểm thử.

#### 19.9.7. Cảnh báo optional và bảo mật sandbox

Trên Ubuntu 24.04, doctor ghi nhận `/usr/bin/bwrap` đã cài nhưng không thể tạo sandbox (`bwrap: loopback: FailedRTM_NEWADDR: Operation not permitted`). Đây không phải lỗi chặn kết nối MCP. Không tắt AppArmor, không bật quyền user namespace toàn hệ thống hoặc chạy workload không sandbox chỉ để xóa cảnh báo.

Nếu tác vụ cần thực thi code, sử dụng môi trường cô lập thực sự đã kiểm chứng, không có secrets, không truy cập production và không có đường dẫn ghi về project gốc. Nếu chưa có cách cô lập phù hợp, dừng các tool thực thi; chỉ phân tích tĩnh. Các runtime Go, Ruby, JVM compiler, wasm, Android... chỉ cài khi có mục tiêu cụ thể.

#### 19.9.8. Checklist khi cập nhật hoặc chuyển máy

- Cài bằng một package manager, ghim 5.2.0 nếu muốn tái lập bản đã xác nhận; bật đúng NVM trước khi cài npm.
- Tìm lại executable trên máy mới; không copy `node_modules`, thư mục NVM hay đường dẫn username máy cũ.
- Sau **mỗi lần** nâng package hoặc đổi Node/NVM, sao lưu và chạy `rust-anything setup --agent cursor`, `rust-anything doctor`.
- Kiểm tra JSON, tools và Cursor log theo thứ tự trên; lưu version và log đã che secrets. Chỉ rollback config từ backup đã biết tốt khi cần, chú ý không ghi đè thay đổi hợp lệ của MCP khác.
- Không coi trạng thái `doctor ok` hoặc số lượng tools là bằng chứng các phép chuyển đổi Rust đã chính xác.

## Bước 20. Agent Engineering Handbook MCP — Chuẩn kỹ thuật và luật tham chiếu

**Phạm vi:** **Project MCP** (cài cục bộ trong từng project), server stdio chạy bằng Node.js. Đây là nguồn **chuẩn kỹ thuật và luật tham chiếu** — không phải công cụ sinh rule, không phải công cụ quản lý rule.

Repository: <https://github.com/d-padmanabhan/agent-engineering-handbook>  
MCP server: <https://github.com/d-padmanabhan/agent-engineering-handbook/tree/main/mcp/cursor-rules-mcp>  
Tài liệu cài đặt: <https://github.com/d-padmanabhan/agent-engineering-handbook/blob/main/mcp/cursor-rules-mcp/INSTALLATION.md>

Repository chứa **52 rule file** (`.cursor/rules/*.mdc`), **80 Agent Skill**, **19 Cursor command**, 35 bộ eval và một MCP server. MCP server **đọc file rule từ đĩa** — nó không sinh rule mới.

### Bước 20.1. Yêu cầu môi trường

| Thành phần | Yêu cầu | Kiểm tra |
|---|---|---|
| Node.js | 20+ (README ghi 25+; bản đã cài chạy với Node 24) | `node --version` |
| npm | 10+ | `npm --version` |
| TypeScript | 5.x (dev dependency, dùng để build) | `npm run build` |
| TypeScript target | ES2022, module NodeNext | xem `tsconfig.json` |

Không cần Python, Rust, Docker hay API key. Không sửa `pyproject.toml` của project.

### Bước 20.2. Cài đặt cục bộ trong project

Đây là cách **đã thực hiện thật** trong project này: clone vào `.cursor/mcp-tools/agent-engineering-handbook/` để server, rule và skill nằm trong workspace mà không đụng vào thư mục gốc của project.

```bash
cd /path/to/your-project
mkdir -p .cursor/mcp-tools
git clone https://github.com/d-padmanabhan/agent-engineering-handbook.git \
  .cursor/mcp-tools/agent-engineering-handbook
HANDBOOK_ROOT="$(pwd -P)/.cursor/mcp-tools/agent-engineering-handbook"
git -C "$HANDBOOK_ROOT" rev-parse HEAD
```

Không `npm link` và không cài global: server được gọi bằng đường dẫn tuyệt đối tới `dist/index.js`, nên không cần executable trên `PATH`.

### Bước 20.3. Cài dependency và build TypeScript

```bash
cd "$HANDBOOK_ROOT/mcp/cursor-rules-mcp"
npm install
npm run build
```

Nếu mở terminal mới, vào thư mục gốc project và đặt lại `HANDBOOK_ROOT="$(pwd -P)/.cursor/mcp-tools/agent-engineering-handbook"` trước khi chạy. Không chạy `cd .cursor/...` từ bên trong repo Handbook.

`npm run build` chạy `tsc`, biên dịch `src/` → `dist/`. Kiểm tra kết quả:

```bash
ls -la dist/
ls -la dist/index.js dist/server/ dist/api/
```

### Bước 20.4. Lỗ hổng bảo mật của MCP SDK và cách xử lý

**Đây là phần quan trọng nhất của bước này và là trải nghiệm thật trong project này.**

Bản `package.json` gốc của repo khai báo:

```json
"dependencies": {
  "@modelcontextprotocol/sdk": "^0.6.0"
}
```

Phiên bản `^0.6.0` **không** phải bản 1.x hiện hành của MCP SDK. Khi cài và build với range này, `npm audit` báo lỗ hổng trong chuỗi dependency (SDK 0.6.x kéo theo `zod` 3.x — bản cũ có advisory đã biết). Cách xử lý **đã áp dụng** trong project này là:

1. **Nâng SDK lên bản 1.x hiện hành** — ghim chính xác, không dùng `^`:

```json
"dependencies": {
  "@modelcontextprotocol/sdk": "1.32.2"
}
```

2. **Chạy `npm audit fix`** để nâng `zod` lên bản đã vá (Zod 4.x).

3. **Build lại** và kiểm tra audit còn sạch.

Bằng chứng trực tiếp từ `package-lock.json.bak` (trước bản vá) và `package-lock.json` (sau bản vá):

| Package | Trước bản vá | Sau bản vá |
|---|---|---|
| `@modelcontextprotocol/sdk` | `0.6.1` | **`1.32.2`** |
| `zod` | `3.25.76` | **`4.6.7`** |
| `zod-to-json-schema` | — | `3.25.2` |
| `typescript` | — | `5.9.3` |

Sau khi áp dụng, phiên bản thực tế trong project này:

| Package | Phiên bản |
|---|---|
| `@modelcontextprotocol/sdk` | **1.32.2** |
| `zod` | **4.6.7** |
| `typescript` | **5.9.3** |
| `zod-to-json-schema` | **3.25.2** |

Kiểm tra audit:

```bash
npm audit
npm audit --json | node -e "let d='';process.stdin.on('data',c=>d+=c).on('end',()=>{console.log(JSON.stringify(JSON.parse(d).metadata.vulnerabilities))})"
```

Kết quả đã ghi nhận trong project này: **`{"info":0,"low":0,"moderate":0,"high":0,"critical":0,"total":0}`** — 0 lỗ hổng.

**Tại sao không dùng `npm audit fix --force`.**

`--force` cho phép npm cập nhật ngoài khoảng phiên bản đã khai báo, kể cả thay đổi major hoặc xung đột peer dependency. Nâng SDK từ 0.6.x lên 1.x có nguy cơ thay đổi API; không kết luận chắc chắn không tương thích vì bản 1.32.2 đã build và smoke test được theo hồ sơ cài đặt. Không mặc định kết quả đó đúng cho mọi phiên bản upstream.

Thứ tự an toàn đã dùng:

1. Sửa `package.json` **thủ công** để ghim đúng phiên bản đã kiểm chứng tương thích (`"1.32.2"`, không có `^`).
2. `npm install` — cài đúng phiên bản đó.
3. `npm audit fix` — chỉ vá những gì **không** phá major.
4. `npm run build` — build lại; build fail nghĩa là phiên bản đó không tương thích, phải chọn phiên bản khác.
5. `npm audit` — xác nhận 0 lỗ hổng.
6. Smoke test server (Bước 20.6) — xác nhận tool thực sự chạy.

Lệnh cụ thể để tái lập bản vá **chỉ khi** bản đang cài là SDK cũ có advisory như hồ sơ này. Nếu bản mới đã vá, không hạ SDK xuống phiên bản cũ chỉ để khớp hướng dẫn:

```bash
# Đang ở mcp/cursor-rules-mcp bên trong repo Handbook
pwd
npm ls @modelcontextprotocol/sdk zod
npm audit
cp -p package.json "package.json.bak.$(date +%s)"
cp -p package-lock.json "package-lock.json.bak.$(date +%s)"
npm install @modelcontextprotocol/sdk@1.32.2 --save-exact
npm audit fix
npm ls @modelcontextprotocol/sdk zod
npm run build
npm audit
npm audit --omit=dev
```

Chạy từng lệnh, dừng nếu install/build lỗi. `npm audit fix` vẫn có thể đổi nhiều dependency/lockfile dù không có `--force`; xem `git diff -- package.json package-lock.json`. Nếu còn high/critical, không bật MCP cho đến khi đánh giá và xử lý. `0 vulnerabilities` chỉ phản ánh advisory npm tại thời điểm kiểm tra, không phải chứng nhận an toàn. Giữ **cả package.json và package-lock.json đã vá**; nếu đã lưu lockfile tương thích và tin cậy, dùng `npm ci` khi tái lập, sau đó build và audit. Không copy `node_modules` giữa máy.

Nếu `npm audit fix` (không có `--force`) vẫn báo lỗi, **đừng** dùng `--force`; hãy chọn phiên bản dependency cụ thể đã biết là vá và tương thích.

### Bước 20.5. Cấu hình `.cursor/mcp.json` của project

Dùng `${workspaceFolder}` để cấu hình **theo project**, không hard-code đường dẫn tuyệt đối. File `.cursor/mcp.json` của project này hiện có **hai** mục ngang hàng — `memorygraph` và `agent-engineering-handbook`:

```json
{
  "mcpServers": {
    "memorygraph": {
      "command": "${userHome}/.local/bin/memorygraph",
      "args": ["--backend", "sqlite", "--profile", "extended"],
      "env": {
        "MEMORY_SQLITE_PATH": "${workspaceFolder}/.cursor/memory.db"
      }
    },
    "agent-engineering-handbook": {
      "command": "node",
      "args": [
        "${workspaceFolder}/.cursor/mcp-tools/agent-engineering-handbook/mcp/cursor-rules-mcp/dist/index.js"
      ],
      "env": {
        "CURSOR_RULES_PATH": "${workspaceFolder}/.cursor/mcp-tools/agent-engineering-handbook/rules"
      }
    }
  }
}
```

| Biến | Ý nghĩa |
|---|---|
| `${workspaceFolder}` | Thư mục gốc project đang mở trong Cursor — có tính di động nếu phiên bản Cursor hỗ trợ nội suy và thư mục đã được cài ở đúng vị trí |
| `${userHome}` | Thư mục home của người dùng — dùng cho executable global như `memorygraph` |
| `CURSOR_RULES_PATH` | Thư mục chứa file `.mdc`. **Bắt buộc** khi clone vào `.cursor/mcp-tools/`, vì mặc định server tìm `rules` theo đường dẫn tương đối so với `dist/api/` |

Biến `CURSOR_RULES_PATH` là tham số của `ApiClient` constructor (`src/api/client.ts:22`): `this.rulesPath = baseUrl || join(__dirname, '../../../rules')`. Khi clone ở vị trí khác, đường dẫn tương đối mặc định **không** trỏ đúng ⇒ phải đặt `CURSOR_RULES_PATH`.

**Cấu hình global (tuỳ chọn).** Nếu muốn dùng ở mọi project, cài global và đăng ký ở `~/.cursor/mcp.json`. Dùng `HANDBOOK_ROOT` từ Bước 20.2, không chạy từ một đường dẫn tương đối không rõ:

```bash
cd "$HANDBOOK_ROOT/mcp/cursor-rules-mcp"
npm install -g .
```

```json
"agent-engineering-handbook": {
  "command": "cursor-rules-mcp",
  "env": {
    "CURSOR_RULES_PATH": "/ABSOLUTE/PATH/TO/agent-engineering-handbook/rules"
  }
}
```

Với cài global, `CURSOR_RULES_PATH` phải trỏ tới **đường dẫn tuyệt đối thực tế của repo đang chứa rules**, lấy bằng `realpath "$HANDBOOK_ROOT/rules"`, không mặc định repo nằm ngay dưới home. Nếu muốn dùng ở mọi project độc lập với repo hiện tại, clone vào thư mục công cụ riêng của user. Không đăng ký đồng thời local và global.

Nếu dùng NVM và Cursor không tìm thấy `node`, thay `"command": "node"` bằng kết quả `node -p 'process.execPath'` (xem Phụ lục A.4–A.6). Giữ nguyên các args/env của Handbook. Nếu Cursor không nội suy `${workspaceFolder}`, dùng `realpath` để lấy đường dẫn tuyệt đối tới `dist/index.js` và `rules` trên máy đó.

Quay về thư mục gốc project (nếu đang ở thư mục MCP local, dùng `cd "$HANDBOOK_ROOT/../../.."`), rồi kiểm tra JSON local (hoặc thay bằng `~/.cursor/mcp.json` nếu chọn global) và Reload Window:

```bash
python3 -m json.tool .cursor/mcp.json > /dev/null
```

### Bước 20.6. Kiểm tra cài đặt và xác minh server chạy

Smoke test server **độc lập** với Cursor (không cần Cursor mở). Bắt đầu từ thư mục gốc project. Nếu đang ở thư mục khác, quay về project trước hoặc giữ `HANDBOOK_ROOT` đúng từ Bước 20.2 và bỏ dòng gán đầu tiên:

```bash
HANDBOOK_ROOT="$(pwd -P)/.cursor/mcp-tools/agent-engineering-handbook"
cd "$HANDBOOK_ROOT/mcp/cursor-rules-mcp"
export CURSOR_RULES_PATH="$HANDBOOK_ROOT/rules"
printf '%s\n' \
  '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"t","version":"1"}}}' \
  '{"jsonrpc":"2.0","method":"notifications/initialized"}' \
  '{"jsonrpc":"2.0","id":2,"method":"tools/list"}' \
  | timeout 20 node dist/index.js
```

Kết quả đã ghi nhận trong project này:

```text
INIT OK: {"name":"cursor-engineering-rules-mcp","version":"1.0.0"}
TOOLS: fetch_workflow_guide, fetch_rule, list_available_rules
```

Server ghi log khởi động ra **stderr** (`console.error`), không phải stdout — đúng chuẩn stdio MCP, nên stdout chỉ mang JSON-RPC.

Pipeline JSON-RPC gửi các message liên tiếp và đóng stdin; một số phiên bản server có thể chưa kịp trả kết quả. Ưu tiên Inspector nếu smoke test không ổn định:

```bash
CURSOR_RULES_PATH="$HANDBOOK_ROOT/rules" \
  npx -y @modelcontextprotocol/inspector --cli \
  "$(node -p 'process.execPath')" "$HANDBOOK_ROOT/mcp/cursor-rules-mcp/dist/index.js" \
  --method tools/list
```

Trong Cursor: Reload Window → Settings → Tools & MCP → xác nhận `agent-engineering-handbook` có dấu xanh với **3 tools**. Gọi `list_available_rules` và `fetch_workflow_guide` trong Agent Mode để kiểm tra truy cập rules thực tế; chỉ liệt kê tool chưa xác nhận thư mục rules đúng.

### Bước 20.7. Khả năng (tools)

Server có **3 tool** (đã đối chiếu với `src/server/mcp-server.ts` và server đang chạy):

| Tool | Tham số | Việc |
|---|---|---|
| `fetch_workflow_guide` | không có | Lấy `010-workflow.mdc` — triết lý workflow Plan/Implement/Review + Golden Rules. **Đọc bắt buộc trước khi làm việc.** |
| `fetch_rule` | `category`, `topic` | Lấy một rule cụ thể, kèm title/description/priority đọc từ frontmatter |
| `list_available_rules` | không có | Liệt kê toàn bộ rule theo category, sắp theo priority |

Server **đọc file từ đĩa** và trả về nội dung `.mdc` nguyên văn — không gọi API, không sinh nội dung, không sửa file.

**Drift giữa README của repo và code thực tế** (đã kiểm tra trên `src/server/mcp-server.ts:63`): enum `category` trong `fetch_rule` khai báo `['core', 'languages', 'infrastructure', 'cloud', 'devops', 'patterns', 'databases', 'other']`, trong khi README liệt kê thêm `data`, `ai`, `docs` và bản `fileMap` trong `src/api/client.ts:55-128` **có** thực sự hỗ trợ `data`, `ai`, `docs`. Enum của tool chỉ là metadata mô tả — `fetchRule` tra `fileMap` chứ không kiểm tra enum, nên `fetch_rule(category="data", topic="postgresql")` vẫn chạy được. Nhưng client MCP nào kiểm tra enum trước khi gửi có thể chặn. Cứ dùng `category` **có** trong `fileMap`.

### Bước 20.8. Cài Agent Skills mà không ghi đè skill đã có

Cài skill **cục bộ trong project** (không dùng `--global`). Không dùng `cp -R skills/. .cursor/skills/` vì có thể ghi đè skill đã tồn tại. Đọc SKILL.md và scripts, chỉ chọn những skill cần thiết; vòng lặp dưới đây là lựa chọn cài toàn bộ skill còn thiếu, chỉ chạy khi đã xem xét và đồng ý. Không ghi đè:

```bash
cd /path/to/your-project
HANDBOOK_ROOT="$(pwd -P)/.cursor/mcp-tools/agent-engineering-handbook"
mkdir -p .cursor/skills
shopt -s nullglob

for source in "${HANDBOOK_ROOT}"/skills/*; do
  if [[ ! -f "${source}/SKILL.md" ]]; then
    continue
  fi
  destination=".cursor/skills/$(basename "${source}")"
  if [[ -e "$destination" || -L "$destination" ]]; then
    printf 'Skip existing: %s\n' "$destination"
    continue
  fi
  cp -R -- "$source" "$destination"
done
```

Destination đã tồn tại được **giữ nguyên**; script chỉ copy phần chưa có. Xem lại các tên bị bỏ qua và đối chiếu thủ công — đừng ghi đè cấu hình của người dùng.

Cài skill **cho user** (mọi project) — bản merge-safe trong README của repo, dùng `test -e … || ln -s …` để không đè lên destination đã có:

```bash
export HANDBOOK_ROOT="/home/YOUR_USER/.cursor/mcp-tools/agent-engineering-handbook"
mkdir -p "${HOME}/.cursor/rules" "${HOME}/.cursor/skills" "${HOME}/.cursor/commands"
shopt -s nullglob

for source in "${HANDBOOK_ROOT}"/skills/*; do
  if [[ ! -f "${source}/SKILL.md" ]]; then continue; fi
  destination="${HOME}/.cursor/skills/$(basename "${source}")"
  test -e "${destination}" || test -L "${destination}" || ln -s "${source}" "${destination}"
done
```

Sau khi cài: `npx skills list` hoặc Customize → Skills trong Cursor để xác nhận. Skill trùng tên với skill sẵn có của Cursor có thể bị Cursor ưu tiên; kiểm tra bằng `ls .cursor/skills/`.

### Bước 20.9. Phân biệt MCP tool, Agent Skill và Cursor Rule

Ba khái niệm này thường bị nhầm là một. Bảng này là ranh giới cần giữ:

| | **MCP tool** | **Agent Skill** | **Cursor Rule** |
|---|---|---|---|
| Bản chất | Hàm tool server gọi được | Thư mục có `SKILL.md` | File `.mdc` có frontmatter |
| Vị trí | Không có trên đĩa — khai báo trong server | `.cursor/skills/<tên>/SKILL.md` | `.cursor/rules/<tên>.mdc` |
| Kích hoạt | Agent chủ động gọi tool | Cursor tự chọn theo `description`, hoặc gọi `/tên-skill` | `alwaysApply: true`, hoặc theo `globs`, hoặc theo mô tả |
| Ai cung cấp | Agent Engineering Handbook MCP (3 tool đọc rule) | Agent Engineering Handbook (`skills/`, 80 skill) | Agent Engineering Handbook (`rules/`, 52 file) |
| Ghi file? | **Không** — server chỉ đọc | Không (trừ skill có script riêng) | Không (trừ khi Agent sửa) |
| Cài ở đâu | `.cursor/mcp.json` của project | `.cursor/skills/` của project | `.cursor/rules/` của project |

Quy trình đúng: **MCP tool** đọc rule từ đĩa và trả nội dung cho Agent; **Cursor Rule** là file Cursor tự nạp và áp dụng; **Agent Skill** là playbook dài, Agent tự kích hoạt khi đúng ngữ cảnh.

### Bước 20.10. `.gitignore` và cấu trúc thư mục cuối cùng

`.cursor/mcp-tools/` chứa **một repo Git lồng nhau** (`.git` riêng) và `node_modules/` — cả hai **không** nên vào Git của project. Thêm vào `.gitignore` của project:

```gitignore
# Agent Engineering Handbook: repo lồng nhau + node_modules + build output
.cursor/mcp-tools/
```

Nếu muốn **theo dõi phiên bản** của handbook trong Git project, dùng submodule thay vì clone (lựa chọn riêng từ đầu; đường dẫn chưa tồn tại, không áp dụng ignore cả `.cursor/mcp-tools/`; không chạy lệnh này trên repo clone hiện có):

```bash
git submodule add https://github.com/d-padmanabhan/agent-engineering-handbook.git \
  .cursor/mcp-tools/agent-engineering-handbook
```

Submodule chỉ theo dõi commit của repo con. Quy tắc ignore artifact build cần ở repo con, không trông chờ `.gitignore` của repo cha đi xuyên submodule. Kiểm tra các mẫu sau tại repo con (đường dẫn tương đối tương ứng):

```gitignore
mcp/cursor-rules-mcp/node_modules/
mcp/cursor-rules-mcp/dist/
```

Cấu trúc cuối cùng trong project này:

```text
Your-Project/
├── .cursor/
│   ├── mcp.json                     # memorygraph + agent-engineering-handbook
│   ├── memory.db                    # SQLite của MemoryGraph (gitignored)
│   ├── rules/                       # Cursor Rules của project (01..15)
│   ├── skills/                      # Agent Skills đã cài (nếu có)
│   └── mcp-tools/
│       └── agent-engineering-handbook/     # clone cục bộ (gitignored hoặc submodule)
│           ├── rules/                        # 52 file .mdc — nguồn cho MCP
│           ├── skills/                       # 80 Agent Skill
│           ├── commands/                     # 19 Cursor command
│           └── mcp/cursor-rules-mcp/
│               ├── package.json              # đã patch: sdk 1.32.2
│               ├── package-lock.json
│               ├── node_modules/             # gitignored
│               ├── dist/                     # build output — gitignored
│               └── src/                      # TypeScript nguồn
```

**Lưu ý quan trọng:** nếu `.cursor/mcp-tools/` **không** được gitignore, `git add` sẽ thêm cả repo lồng nhau vào Git của project — Git sẽ lưu nó dưới dạng gitlink (submodule-like) **không** có commit tương ứng trong repo cha, và clone máy khác sẽ hỏng. Kiểm tra trước khi commit:

```bash
git check-ignore -v .cursor/mcp-tools/agent-engineering-handbook/README.md
git status --short .cursor/
```

### Bước 20.11. Cập nhật repository mà không mất bản vá bảo mật

Bản vá SDK (`package.json` ghim `1.32.2`) là **thay đổi cục bộ chưa commit** trong repo clone. `git pull` sẽ báo conflict nếu upstream cũng sửa `package.json`.

Cách an toàn — giữ bản vá thành patch tách riêng:

```bash
cd .cursor/mcp-tools/agent-engineering-handbook
git diff > /tmp/aeh-mcp-sdk-1.32.2.patch
git stash
git pull --ff-only
git stash pop          # hoặc: git apply /tmp/aeh-mcp-sdk-1.32.2.patch
```

Sau khi pull, xác nhận lại phiên bản và audit:

```bash
cd mcp/cursor-rules-mcp
node -e "console.log(JSON.parse(require('fs').readFileSync('node_modules/@modelcontextprotocol/sdk/package.json','utf8')).version)"
npm install
npm audit
npm run build
```

Nếu `stash pop` có conflict, dừng lại và xử lý; không apply thêm patch lên cùng thay đổi. Patch trong `/tmp` có thể mất sau reboot; lưu một bản đã kiểm tra (không chứa secret) tại vị trí backup bền vững, gồm cả lockfile. Nếu lockfile đã được xác minh và đồng nhất manifest, dùng `npm ci` thay cho `npm install`.

**Cách bền hơn:** đẩy bản vá lên nhánh riêng của **bạn** thay vì giữ nó là thay đổi cục bộ:

```bash
cd .cursor/mcp-tools/agent-engineering-handbook
git checkout -b local/mcp-sdk-1.32.2
git add mcp/cursor-rules-mcp/package.json mcp/cursor-rules-mcp/package-lock.json
git commit -m "fix(mcp): pin @modelcontextprotocol/sdk to 1.32.2 for security"
```

Rồi `git pull --rebase origin main` để rebase lên upstream. Nhánh `local/…` không bị `git pull` ghi đè.

### Bước 20.12. Gỡ cài đặt

```bash
# Gỡ mục khỏi .cursor/mcp.json của project (xoá tay mục "agent-engineering-handbook")
# Rồi:
rm -ri .cursor/mcp-tools/agent-engineering-handbook

# Nếu đã npm link / cài global:
npm unlink -g cursor-engineering-rules-mcp
```

Không xóa toàn bộ `.cursor/skills/`. Chỉ xóa từng skill được xác nhận thuộc Handbook và không có sửa đổi cần giữ; kiểm tra các symlink nếu có. Tắt MCP, sao lưu patch/lockfile trước khi xóa repo. Nếu dùng submodule, quy trình gỡ khác; không dùng lệnh trên cho submodule.

### Bước 20.13. Hướng dẫn sử dụng và giới hạn

- **Server chỉ đọc.** Nó trả nội dung `.mdc` từ đĩa; không sinh, không sửa, không xoá rule. Muốn *sinh* rule mới ⇒ dùng Cursor Rules Generator (Bước 21). Muốn *quản lý đồng bộ* rule ⇒ dùng Rulesync (Bước 22).
- **Đọc `fetch_workflow_guide` trước.** Đây là quy trình Plan/Implement/Review mà các rule khác giả định đã biết.
- **Đừng nhét cả handbook vào `.cursor/rules/`.** 52 file rule của handbook ở mức generic (SOLID, AWS, Terraform…) — chúng **không** biết gì về project của bạn. Rule của project phải viết riêng cho project đó. Handbook là nguồn tham khảo để tra cứu, không phải bộ rule áp dụng.
- **Cần `CURSOR_RULES_PATH` trỏ đúng.** Nếu trỏ sai, `fetch_rule` ném lỗi `ENOENT`; `fetch_workflow_guide` sẽ fail trước cả khi bạn kịp kiểm tra.
- **Skill của handbook giả định tooling riêng** (một số skill dùng script riêng của repo). Đọc `SKILL.md` trước khi chạy.
- **Cập nhật upstream có thể thêm/bớt rule.** Sau `git pull`, danh sách rule thay đổi — `list_available_rules` là nguồn sự thật, không phải README.

## Bước 21. Cursor Rules Generator MCP — Phân tích project và sinh rule

**Phạm vi:** Global MCP. Server stdio cục bộ, cài bằng npm, không cần API key.

Repository: <https://github.com/ankitpro/cursor-rules-generator>  
npm: <https://www.npmjs.com/package/cursor-rules-generator-mcp>

Cursor Rules Generator **phân tích project** rồi **sinh rule modular** dạng `.cursor/rules/*.mdc` — mục tiêu là bắt đầu từ số 0 cho một project chưa có rule.

### Bước 21.1. Yêu cầu môi trường

| Thành phần | Yêu cầu | Kiểm tra |
|---|---|---|
| Node.js | 20+ | `node --version` |
| npm | 10+ (dùng `npx`) | `npm --version` |
| Network | Cần cho `npx` tải package lần đầu | — |

Không cần Python, Rust hay API key. `TEMPLATE_REPO_URL` trỏ tới repo template công khai nên template cần tải từ mạng.

### Bước 21.2. Cài đặt trên Ubuntu

**Cách A — qua `npx` (không cài gì, khuyến nghị):**

```json
"cursor-rules-generator": {
  "command": "npx",
  "args": ["-y", "cursor-rules-generator-mcp@latest"],
  "env": {
    "TEMPLATE_REPO_URL": "https://github.com/ankitpro/cursor-rules-generator.git"
  }
}
```

`npx` có thể tải hoặc dùng package từ cache khi khởi động server. Ghim phiên bản (`cursor-rules-generator-mcp@3.3.0`) nếu muốn tái lập bản server đã ghi nhận; 3.4.0 chỉ là phiên bản registry được báo tại thời điểm đó, chưa có bằng chứng server đó đã chạy.

**Cách B — cài global:**

```bash
npm install -g cursor-rules-generator-mcp
cursor-rules-mcp --version
command -v cursor-rules-mcp
```

```json
"cursor-rules-generator": {
  "command": "cursor-rules-mcp",
  "env": {
    "TEMPLATE_REPO_URL": "https://github.com/ankitpro/cursor-rules-generator.git"
  }
}
```

### Bước 21.3. Kiểm tra cài đặt

Smoke test server độc lập:

```bash
printf '%s\n' \
  '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"t","version":"1"}}}' \
  '{"jsonrpc":"2.0","method":"notifications/initialized"}' \
  '{"jsonrpc":"2.0","id":2,"method":"tools/list"}' \
  | timeout 120 npx -y cursor-rules-generator-mcp@latest
```

Kết quả đã ghi nhận trên máy người dùng:

```text
INIT: {"name":"cursor-rules-generator","version":"3.3.0"}
TOOLS: analyze_project, list_templates, suggest_templates, generate_cursor_rules
```

Lưu ý: `npm view` báo phiên bản **3.4.0** (bản mới nhất trên npm), còn server chạy báo **3.3.0** — đây là do `npx` dùng cache hoặc bản đã tải trước đó. Ghim phiên bản cụ thể nếu cần nhất quán.

### Bước 21.4. Khả năng (tools)

Server có **4 tool**:

| Tool | Tham số chính | Việc |
|---|---|---|
| `analyze_project` | `projectPath` (bắt buộc) | Quét project: công nghệ, pattern, cấu trúc. **Bước đầu tiên** trước khi sinh rule |
| `list_templates` | `category`, `tags` | Liệt kê template dựng sẵn cho các stack/framework phổ biến |
| `suggest_templates` | `analysisResult` (bắt buộc) | Gợi ý template dựa trên kết quả phân tích |
| `generate_cursor_rules` | `projectPath` (bắt buộc), `analysisResult`, `approach`, `template` | Sinh rule modular vào `.cursor/rules/` |

Tham số của `generate_cursor_rules`:

| Tham số | Giá trị | Nghĩa |
|---|---|---|
| `approach` | `current_patterns` | Ghi lại project **đúng như hiện tại** |
| | `best_practices` (mặc định) | Áp dụng chuẩn ngành |
| | `hybrid` | Trộn cả hai |
| `template.templateId` | id từ `list_templates` | Bắt đầu từ template dựng sẵn |
| `template.mergeStrategy` | `template-first` / `analysis-first` / `balanced` | Cách trộn template với phân tích |

### Bước 21.5. Kiểm thử (chỉ đọc)

```text
Use the Cursor Rules Generator MCP. Call analyze_project on this project with no changes, then list_templates, and report the detected technologies, patterns and structure it found, plus the available templates. Do not run generate_cursor_rules.
```

`analyze_project` và `list_templates` **không ghi file**. `generate_cursor_rules` **ghi vào `.cursor/rules/`** — cần được cho phép trước.

### Bước 21.6. Hướng dẫn sử dụng và giới hạn

- **Cần duyệt trước khi sinh.** `generate_cursor_rules` ghi đè/thêm file trong `.cursor/rules/`. Trong project đã có rule (ví dụ `.cursor/rules/01-language.mdc`…`15-direct-execution.mdc`), hãy sinh vào **thư mục riêng** rồi đọc trước khi di chuyển, hoặc copy project ra bản sao cô lập.
- **Đây là công cụ *sinh*, không phải công cụ *quản lý*.** Sau khi sinh, dùng Rulesync (Bước 22) để quản lý, validate và đồng bộ rule giữa nhiều agent.
- **Đừng để nó sinh đè lên rule tay.** `current_patterns` mô tả project đúng như hiện tại — đôi khi project hiện tại có anti-pattern, và rule sinh ra có thể khẳng định anti-pattern đó là chuẩn. Đọc kỹ trước khi áp dụng.
- **Cần network.** Template tải từ `TEMPLATE_REPO_URL`; project offline thì `list_templates`/`generate_cursor_rules` có thể lỗi.
- **Không dùng trong quy trình audit chỉ đọc** của Bước 9–10, vì nó ghi file.

## Bước 22. Rulesync MCP — Quản lý, validate và đồng bộ rule

**Phạm vi:** Global MCP. Server stdio cục bộ, cài bằng npm, không cần API key.

Repository: <https://github.com/dyoshikawa/rulesync>  
npm: <https://www.npmjs.com/package/rulesync>  
Tài liệu: <https://rulesync.dyoshikawa.com>

Rulesync quản lý rule theo kiểu **single source of truth**: bạn viết rule trong `.rulesync/`, rồi `generate` ra bản dịch cho từng agent (Cursor, Claude Code, Copilot, Codex…). Nó cũng **import** được config sẵn có của agent về `.rulesync/`.

### Bước 22.1. Yêu cầu môi trường

| Thành phần | Yêu cầu | Kiểm tra |
|---|---|---|
| Node.js | 20+ | `node --version` |
| npm | 10+ | `npm --version` |
| Git | bắt buộc cho `fetch`/`add` từ remote | `git --version` |

Không cần API key cho phần cơ bản. Token GitHub (biến `GITHUB_TOKEN` / `GH_TOKEN`) chỉ cần cho thao tác private repo.

### Bước 22.2. Cài đặt trên Ubuntu

```bash
npm install -g rulesync
rulesync --version
command -v rulesync
```

### Bước 22.3. Cấu hình Cursor

```json
"rulesync": {
  "command": "rulesync",
  "args": ["mcp"]
}
```

Nếu cài bằng `npx` thay vì global:

```json
"rulesync": {
  "command": "npx",
  "args": ["-y", "rulesync", "mcp"]
}
```

### Bước 22.4. Kiểm tra cài đặt

```bash
rulesync --version
rulesync --help
rulesync doctor
```

`doctor` là **read-only, không bao giờ ghi file** — chẩn đoán cấu hình rulesync và báo vấn đề theo mức độ. Dùng `--strict` để coi warning là lỗi (exit 1).

Smoke test server:

```bash
printf '%s\n' \
  '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"t","version":"1"}}}' \
  '{"jsonrpc":"2.0","method":"notifications/initialized"}' \
  '{"jsonrpc":"2.0","id":2,"method":"tools/list"}' \
  | timeout 30 rulesync mcp
```

Kết quả đã ghi nhận trên máy người dùng:

```text
INIT: {"name":"Rulesync MCP Server","version":"43.20.1"}
TOOLS: rulesyncTool
```

### Bước 22.5. Khả năng (tools)

Server có **1 tool** (`rulesyncTool`) với hai tham số bắt buộc: `feature` và `operation`. Mọi lệnh CLI đều chạy qua tool này.

| `feature` | `operation` | Việc |
|---|---|---|
| `rule`, `command`, `subagent`, `skill`, `check` | `list` / `get` / `put` / `delete` | Đọc và ghi file nguồn trong `.rulesync/` |
| `ignore`, `mcp`, `permissions`, `hooks` | `get` / `put` / `delete` | File cấu hình dạng cố định (`.rulesyncignore`, `mcp.jsonc`, `permissions.jsonc`) |
| `generate` | `run` | Sinh bản cho các agent khác từ `.rulesync/` |
| `import` | `run` | Nhập config của agent về `.rulesync/` |
| `convert` | `run` | Chuyển trực tiếp giữa hai agent, không ghi `.rulesync/` |
| `init` | `run` | Khởi tạo `.rulesync/` trong thư mục hiện tại |
| `gitignore` | `run` | Thêm file sinh ra vào `.gitignore` |
| `add` | `run` | Cài rule/skill/command/subagent từ nguồn khai báo (`source`) |
| `fetch` | `run` | Tải file từ repo Git (GitHub/GitLab) |
| `install` | `run` | Cài từ nguồn khai báo (`rulesync.jsonc`) hoặc `apm.yml` |
| `doctor` | `run` | Chẩn đoán cấu hình, read-only |
| `docs` | `run` | In tài liệu đi kèm |
| `releaseNotes` | `run` | In release notes GitHub của một repo |

Tham số `generateOptions` quan trọng:

| Tham số | Việc |
|---|---|
| `targets` | Danh sách agent đích (`cursor`, `claudecode`, `copilot`, `codexcli`, `*`) |
| `features` | `rules`, `ignore`, `mcp`, `subagents`, `commands`, `skills`, `hooks`, `permissions`, `checks` |
| `delete` | Xoá file cũ trước khi sinh |
| `dryRun` | **Chỉ xem** sẽ làm gì, không ghi |
| `global` | Sinh cho phạm vi user (`~/.cursor/…`) thay vì project |
| `outputRoots` / `inputRoots` | Thư mục output / input |
| `configPath` | Đường dẫn file cấu hình rulesync |

**Ràng buộc đường dẫn:** `configPath` và `output` **phải nằm trong project**. Tool sẽ từ chối đường dẫn ra ngoài.

### Bước 22.6. Cấu trúc `.rulesync/`

```text
.rulesync/
├── rules/
│   └── *.md            # rule nguồn, frontmatter + body
├── skills/
│   └── <tên>/
│       ├── SKILL.md
│       └── ...         # file phụ, nhận encoding "utf-8" (mặc định) hoặc "base64"
├── commands/
├── subagents/
├── mcp.jsonc
├── permissions.jsonc
└── .rulesyncignore
```

Rule nguồn có frontmatter `root`, `localRoot`, `targets`, `description`, `globs`.

### Bước 22.7. Kiểm thử (chỉ đọc)

```text
Use the Rulesync MCP. Call rulesyncTool with feature "doctor" and operation "run" to diagnose the rulesync configuration, and call feature "docs" with operation "run" to list the bundled documents. Report the diagnostics with their severities. Do not run generate, import, convert, init, add, fetch or install.
```

### Bước 22.8. Hướng dẫn sử dụng và giới hạn

- **`dryRun` trước khi `generate`.** `generate` ghi file vào thư mục của agent đích (`.cursor/`, `.claude/`, `.github/…`). Chạy `dryRun: true` để xem danh sách sẽ ghi rồi mới chạy thật.
- **`--delete` xoá file.** `generate` với `delete: true` xoá sạch output directory trước khi sinh — file tay trong đó cũng mất. Không dùng ở lần đầu.
- **`--retire-targets`** xoá output của agent project không còn dùng; cần `--features` đi kèm.
- **`install --mode gh`** và **`--mode apm`** ở phạm vi project **từ chối** mọi symlink bên dưới project root, kể cả symlink ở lại trong project (lỗi `Refusing to follow a symbolic link`) — biện pháp chống việc remote bytes ghi đè file khác.
- **`fetch` chỉ tải về trong project root.** Link ra ngoài ⇒ lỗi `Path resolves outside … through a symbolic link`.
- **MCP server nghiêm ngặt hơn CLI về symlink**: `list` / `get` / `put` **từ chối** file nguồn đi tới qua symlink bên dưới thư mục feature — tức là một skill dùng chung được link vào sẽ **không** truy cập được qua MCP server (dù CLI vẫn dùng được).
- **Token GitHub** đọc từ `GITHUB_TOKEN` / `GH_TOKEN`; không nhúng token vào cấu hình.
- **Không đồng bộ rule của project trong lúc audit chỉ đọc** (Bước 9–10) — `generate`/`import`/`convert` đều ghi file.

## Bước 23. Quy trình phối hợp của ba MCP: chuẩn → sinh → quản lý

Ba công cụ trên làm ba việc khác nhau, theo đúng thứ tự:

| Công cụ | Vai trò | Ghi file? |
|---|---|---|
| **Agent Engineering Handbook** | **Chuẩn kỹ thuật và luật tham chiếu** — 52 rule `.mdc` + 80 skill, đọc qua 3 MCP tool | Không (server chỉ đọc) |
| **Cursor Rules Generator** | **Phân tích project và sinh rule** — đọc code, sinh `.cursor/rules/` ban đầu | **Có** (`generate_cursor_rules`) |
| **Rulesync** | **Quản lý, validate và đồng bộ** — single source of truth, generate cho nhiều agent | **Có** (`generate`, `import`, `convert`) |

```mermaid
flowchart TD
    A[Handbook: tra cứu chuẩn] --> B[Phân tích project và rules hiện có]
    C[Project hiện tại] --> B
    B --> D[Đề xuất rules và kế hoạch merge]
    D --> E{Duyệt trước khi ghi?}
    E -->|Chưa duyệt| Z[STOP]
    E -->|Đã duyệt| F[Git checkpoint và sinh rules trong bản sao]
    F --> G[Review diff và merge phần đã duyệt]
    G --> H[Rulesync import nếu được duyệt]
    H --> I[Rulesync generate dry-run]
    I --> J{Duyệt danh sách file?}
    J -->|Chưa duyệt| Z
    J -->|Đã duyệt| K[Generate và kiểm tra diff]
```


**Cổng duyệt của người dùng** là điểm bắt buộc trong vòng lặp: `generate_cursor_rules` và `rulesync generate` đều **ghi file** vào project. Quy trình đúng:

1. `fetch_workflow_guide` + `fetch_rule` — đọc chuẩn Handbook có liên quan.
2. `analyze_project` — hiểu project (chỉ đọc).
3. `list_templates` / `suggest_templates` — chọn nền tảng.
4. **Duyệt** cách sinh rule và cách merge.
5. Tạo Git checkpoint; `generate_cursor_rules` trong bản sao cô lập — sinh rule (ghi file).
6. **Đọc lại rule đã sinh**, review diff và chỉ merge phần được duyệt.
7. `rulesync import` → `.rulesync/` — chỉ khi đã duyệt thao tác ghi; chỉ định phạm vi rules để không kéo theo MCP, hooks hoặc permissions.
8. `rulesync generate --dry-run` → xem sẽ ghi gì.
9. **Duyệt** danh sách file sẽ ghi.
10. `rulesync generate` — đồng bộ sang các agent khác.

Bước 4 và 9 là cổng duyệt. Không bỏ qua: rule sinh tự động mà không đọc là rule chưa kiểm chứng.

## Bước 24. Kiểm tra cấu hình tổng hợp và workflow nghiên cứu

Không ghi đè file global bằng các đoạn JSON riêng lẻ. Mọi server phải là các mục ngang hàng bên trong `mcpServers`. Sau khi thêm từng công cụ:

```bash
python3 -m json.tool ~/.cursor/mcp.json > /dev/null
python3 -c 'import json,pathlib; print(list(json.loads((pathlib.Path.home()/".cursor/mcp.json").read_text())["mcpServers"]))'
```

Kiểm tra Global MCP: fast-anything (tùy chọn), analyzer, python-checkup, semgrep, alphaxiv, scholar, arxsource, sympy, google-stitch, shrink-anything, rust-anything, cursor-rules-generator, rulesync, pyscn (Bước 25). Origin do Cursor cung cấp nếu có. MemoryGraph và agent-engineering-handbook chỉ xuất hiện từ `.cursor/mcp.json` riêng của project. MCP Architect và rope-refactor cũng đăng ký local theo quy trình Bước 26–27 (không đăng ký trùng global). Graphify đăng ký local theo Bước 29, không đăng ký trùng global; chỉ kết nối khi graph hợp lệ đã được tạo. Skills và thư viện UV không xuất hiện như MCP server.

### Bước 24.1. Prompt nghiên cứu tổng hợp

```text
Act as a senior Computer Science and AI research scientist. Use relevant installed Scientific Agent Skills, alphaXiv, Scholar MCP, ArxSource and SymPy MCP.
1. Define the research question and assumptions.
2. Identify foundational and recent papers; verify titles, DOI/arXiv IDs and publication status.
3. Read relevant methods and limitations, compare baselines and check implementation links.
4. Verify mathematical derivations with SymPy where appropriate.
5. Propose falsifiable hypotheses, experimental controls, ablations and statistical evaluation.
6. Separate verified evidence, inference and unverified hypotheses. Report missing full text and failed tool calls.
Do not modify source code, tests, settings, dependencies, Git history or memory databases. Exclude Reference-System/ entirely. Do not use Fast-anything, Shrink-anything or rust-anything. Do not use Cursor Rules Generator or Rulesync generate/import/convert (they write rule files); reading rules via the Agent Engineering Handbook MCP is allowed. Do not upload private project data. Present findings in Vietnamese directly in chat.
```

Trong audit chỉ đọc, các quy định cách ly và bảo vệ project ở Bước 9–11 vẫn được ưu tiên. Không tự lưu paper hoặc ghi memory trong project nếu chưa được phép. Remote research tools chỉ nhận câu truy vấn học thuật đã loại bỏ thông tin nội bộ. Việc cài các công cụ không bảo đảm Agent tự động dùng đúng: kiểm tra tool calls thực tế và bật phê duyệt khi cần.


## Bước 25. PySCN MCP — Audit cấu trúc thư mục và kiến trúc Python

**Phạm vi:** Global MCP (UV tool, môi trường độc lập) + cấu hình phạm vi theo project. Phân tích tĩnh, không tự sửa code hay di chuyển module. Không cần API key. Cài PySCN trước MCP Architect và Rope MCP; phối hợp theo Bước 28.

Repository: <https://github.com/ludo-technologies/pyscn>  
Installation: <https://docs.codescan.dev/pyscn/getting-started/installation/>  
MCP: <https://docs.codescan.dev/pyscn/integrations/mcp/>  
MCP README: <https://github.com/ludo-technologies/pyscn/blob/main/mcp/README.md>

**Trạng thái xác minh:** hướng dẫn dưới đây đã được đối chiếu với tài liệu chính thức, chưa nhận log cài đặt hoặc kết nối PySCN từ máy người dùng. Ghi lại phiên bản và danh sách tools thật sau khi cài, không mặc định số tools cố định.

### Bước 25.1. Chuẩn bị môi trường

Mở Terminal Ubuntu, ở bất kỳ thư mục nào. Không cần tạo project demo.

```bash
uv --version
uvx --version
uname -m
uv python install 3.12
uv tool list
```

Nếu chưa có UV, thực hiện Bước 2 trước. Python 3.12 dùng cho môi trường tool, không đổi Python của project. Tài liệu cài đặt PySCN mô tả Python 3.8–3.13 cho launcher và wheel Linux x86_64/arm64; dùng 3.12 để tránh phụ thuộc Python 3.14 của hệ thống. Kiểm tra yêu cầu phiên bản thực tế nếu package thay đổi. PySCN dùng engine Go đã biên dịch trong bản phân phối; không cần cài Go compiler, Node, Cargo hoặc Rust để sử dụng bản wheel hỗ trợ. Node/npm chỉ cần nếu sử dụng Inspector.

### Bước 25.2. Cài đặt global bằng UV

```bash
uv tool install --python 3.12 pyscn
```

Lệnh này cung cấp CLI `pyscn` và server `pyscn-mcp` từ cùng package. Không dùng `uv add pyscn` vì không cần thêm dependency vào project. Không cần cài thêm package MCP riêng hoặc cài bằng pip toàn hệ thống.

Kiểm tra:

```bash
uv tool list
pyscn version
pyscn --help
pyscn analyze --help
command -v pyscn
command -v pyscn-mcp
```

Nếu shell chưa nhận executable:

```bash
uv tool update-shell
export PATH="$(uv tool bin-dir):$PATH"
```

Kiểm tra lại `command -v` sau đó. Không cài lại nếu chỉ thiếu PATH.

Để tái lập đúng bản đã cài trên máy mới, lưu phiên bản distribution từ `uv tool list` và phiên bản engine từ `pyscn version`. Khi cần ghim distribution:

```bash
# Thay X.Y.Z bằng phiên bản distribution thực tế đã ghi nhận.
uv tool install --python 3.12 'pyscn==X.Y.Z'
```

Không mặc định version trong ví dụ tài liệu là version đang chạy.

### Bước 25.3. Tìm executable của MCP trên máy hiện tại

```bash
uv tool dir
ls -l "$(uv tool dir)/pyscn/bin/pyscn-mcp"
realpath "$(uv tool dir)/pyscn/bin/pyscn-mcp"
```

Nếu cấu trúc mặc định khác, dùng `command -v pyscn-mcp` và kiểm tra `realpath` của kết quả. Ghi lại đường dẫn thật; kiểm tra executable:

```bash
PYSCN_MCP="$(uv tool dir)/pyscn/bin/pyscn-mcp"
test -x "$PYSCN_MCP" && printf '%s\n' "$PYSCN_MCP"
```

Nếu không có executable, kiểm tra `uv tool list` và danh sách file của môi trường tool; không tiếp tục đăng ký đường dẫn không tồn tại.

### Bước 25.4. Đăng ký MCP vào Cursor (global)

Sao lưu `~/.cursor/mcp.json` theo Bước 6.2. Nếu chưa có file, tạo cấu trúc JSON có object `mcpServers`. Không thay thế toàn bộ file nếu đã có server khác. Chỉnh:

```bash
cursor "$HOME/.cursor/mcp.json"
```

Thêm mục `pyscn` bên trong `mcpServers`:

```json
"pyscn": {
  "command": "/home/YOUR_USER/.local/share/uv/tools/pyscn/bin/pyscn-mcp",
  "args": []
}
```

Thay `command` bằng đường dẫn đã kiểm tra ở Bước 25.3 (không copy username máy cũ). Lưu Ctrl+O → Enter → Ctrl+X. Đường dẫn tuyệt đối giúp tránh lỗi PATH khi Cursor mở từ desktop.

Ví dụ cấu trúc hoàn chỉnh **chỉ dành cho file mới chưa có MCP khác**:

```json
{
  "mcpServers": {
    "pyscn": {
      "command": "/home/YOUR_USER/.local/share/uv/tools/pyscn/bin/pyscn-mcp",
      "args": []
    }
  }
}
```

Nếu chỉ cần đăng ký cho một workspace, dùng `.cursor/mcp.json` tại root project thay cho global. Chỉ chọn **một** scope. Cài executable bằng UV vẫn là global; scope đăng ký là việc riêng. Không đặt `PYSCN_CONFIG` cố định trỏ một project trong MCP global vì có thể nạp nhầm cấu hình khi đổi workspace.

Kiểm tra cú pháp mà không in secrets:

```bash
python3 -m json.tool "$HOME/.cursor/mcp.json" > /dev/null
python3 - <<'PY'
import json
import os
from pathlib import Path

def unique_pairs(pairs):
    d = {}
    for k, v in pairs:
        if k in d:
            raise ValueError(f"Duplicate JSON key: {k}")
        d[k] = v
    return d

p = Path.home() / ".cursor/mcp.json"
servers = json.loads(p.read_text(), object_pairs_hook=unique_pairs)["mcpServers"]
cmd = servers["pyscn"]["command"]
assert os.path.isabs(cmd) and os.path.isfile(cmd) and os.access(cmd, os.X_OK), "Invalid executable"
print("pyscn MCP configuration: OK")
PY
```

Với cấu hình local, thay `p` và đường dẫn kiểm tra JSON bằng `.cursor/mcp.json` ở root project. Không chạy đoạn kiểm tra trước khi thay đường dẫn mẫu.

### Bước 25.5. Kiểm tra server độc lập và Cursor

Chạy trực tiếp server để phát hiện lỗi khởi động:

```bash
"$(uv tool dir)/pyscn/bin/pyscn-mcp"
```

Nếu server tiếp tục chờ input stdio, nhấn Ctrl+C. Đây chỉ là smoke test khởi động, chưa xác nhận handshake.

Nếu Node/npm đã được thiết lập ở Phụ lục A, dùng Inspector CLI:

```bash
npx -y @modelcontextprotocol/inspector \
  --cli "$(uv tool dir)/pyscn/bin/pyscn-mcp" --method tools/list
```

Inspector có thể tải package nếu chưa được cache; dùng phiên bản Inspector đã kiểm tra nếu yêu cầu tái lập nghiêm ngặt. Chưa chạy phân tích, chỉ discovery. Nếu executable nằm nơi khác, dùng đường dẫn đã xác minh ở 25.3.

Ctrl+Shift+P → Developer: Reload Window. Vào Settings → Tools & MCP, bật `pyscn`. Xác nhận có tools thực tế; nếu thiếu, xem Output → MCP Logs.

| Tool (tùy version) | Chức năng |
|---|---|
| `analyze_code` | Tổng hợp các chỉ số, dependency và community nếu được hỗ trợ |
| `check_complexity` | Độ phức tạp của các scope Python |
| `detect_clones` | Phát hiện cấu trúc code trùng lặp |
| `check_coupling` | Độ phụ thuộc của class (CBO) |
| `check_cohesion` | Mức gắn kết phương thức trong class (LCOM4); có trong MCP README mới, không phải mọi bản |
| `find_dead_code` | Phát hiện code không thể thực thi theo phân tích tĩnh |
| `get_health_score` | Điểm sức khỏe codebase |

Tài liệu tổng quan liệt kê 6 tools; README server mới mô tả thêm `check_cohesion`. Lấy `tools/list` làm nguồn chuẩn cho version đã cài, không coi thiếu tool thứ bảy là lỗi nếu bản đó không hỗ trợ. Không tự phát minh tool `move_module`, `dependency_graph` hay `detect_communities` cho PySCN: dùng `analyze_code` hoặc CLI đã xác minh.

### Bước 25.6. Cấu hình phạm vi phân tích cho từng project

Đây là bước setup có thể ghi `.pyscn.toml`; chỉ thực hiện khi được phép thiết lập config, không thực hiện trong audit chỉ đọc.

Mở Terminal tại root dự án thực tế. Ví dụ:

```bash
cd "$HOME/Desktop/Brain-Alpha-API"
pwd
```

Trên máy khác, thay đường dẫn bằng root project tương ứng. Kiểm tra `.pyscn.toml` và `[tool.pyscn]` trong `pyproject.toml` trước khi tạo config (không ghi đè cấu hình hiện có):

```bash
ls -la .pyscn.toml pyproject.toml 2>/dev/null
```

Nếu project chưa có config PySCN, có thể tạo template bằng:

```bash
pyscn init
```

Nếu đã có config, không chạy `init` lần nữa. Mở `.pyscn.toml` hoặc sửa section tương ứng của `pyproject.toml` nếu đó là nguồn cấu hình đang dùng. Với file riêng `.pyscn.toml`, phần cấu hình ví dụ:

```toml
[analysis]
recursive = true
follow_symlinks = false
include_patterns = ["**/*.py"]
exclude_patterns = [
    "test_*.py", "*_test.py",
    "**/__pycache__/*", "**/*.pyc", "**/.pytest_cache/",
    ".tox/", "venv/", "env/", ".venv/", ".env/",
    ".git/", ".git/**",
    ".cursor/", ".cursor/**",
    "Reference-System/", "Reference-System/**",
    "Reference-System-md/", "Reference-System-md/**",
    "Docs/ACE_API__Gold_/", "Docs/ACE_API__Gold_/**",
    "build/", "build/**", "dist/", "dist/**",
    ".pyscn/", ".pyscn/**"
]
```

Chỉ merge các key vào section `[analysis]` hiện hữu. Không khai báo trùng table. Nếu dùng `pyproject.toml`, dùng namespace `[tool.pyscn.analysis]` thay cho `[analysis]`. Sao lưu config trước khi chỉnh. Kiểm tra TOML bằng Python 3.11+ (Ubuntu 24.04 thường có Python 3.12 trở lên):

```bash
python3 - <<'PY'
import tomllib
from pathlib import Path
p = Path(".pyscn.toml")  # nếu dùng pyproject.toml, thay tên file
with p.open("rb") as f:
    tomllib.load(f)
print("TOML syntax: OK")
PY
```

**Lưu ý Red Team về scope:**

- PySCN tìm config dựa trên đường dẫn phân tích; từng MCP tool có thể nạp config khác nhau. `PYSCN_CONFIG` chỉ dùng nếu chủ động ghim file cho server/project phù hợp. Không giả định mọi tool đều áp dụng `exclude_patterns` giống nhau.
- Pattern trên là mẫu hướng dẫn, phải kiểm tra hành vi glob trên version thực tế. Các thư mục tham khảo của Brain-Alpha-API phải bị loại khỏi *mọi lần đọc* chứ không chỉ kết quả hiển thị. Config glob không phải sandbox, và việc truyền đường dẫn root có thể đọc file ngoài phạm vi mong muốn.
- `pyscn init` có thể tạo layer/rule kiến trúc mẫu. Đọc phần `[architecture]`, không mặc định Clean/Layered/MVC là kiến trúc đúng cho project; điều chỉnh hoặc bỏ mẫu không phù hợp sau khi xem xét.
- Không scan thư mục gốc `.` nếu chưa chứng minh phạm vi. Với project có quy định tuyệt đối không đọc thư mục tham khảo, cách an toàn hơn là tạo bản sao cô lập ngoài project theo Bước 9, chỉ đưa các thư mục source được phê duyệt vào bản sao (không symlink, không secrets, không `.git`, không `Reference-System/` và các đường dẫn bị cấm khác). Giữ cấu trúc đường dẫn tương đối giữa các module để dependency graph còn ý nghĩa. Nếu không thể bảo đảm scope, bỏ qua phân tích tổng thể và ghi rõ giới hạn.
- Mặc định loại test theo filename để đo production code. Khi muốn đánh giá cấu trúc tests, tạo scope/config riêng và không so sánh trực tiếp hai health score từ scope khác nhau.

### Bước 25.7. Phân tích kiến trúc bằng CLI

Thực hiện trên phạm vi đã cho phép hoặc bản sao cô lập. Ví dụ dùng `src/` **chỉ nếu project thực sự có thư mục này và đã kiểm tra scope**; thay bằng đường dẫn thật. Không tạo thư mục `src/` chỉ vì ví dụ.

```bash
pyscn analyze --help
pyscn analyze --json --output - --select deps,communities,cbo,lcom src/
```

Các lựa chọn CLI được tài liệu chính thức mô tả:

| Lệnh (scope ví dụ `src/`) | Mục đích |
|---|---|
| `pyscn analyze --json --output - src/` | Phân tích tổng hợp, JSON stdout |
| `pyscn analyze --json --output - --select deps src/` | Đồ thị phụ thuộc và phân tích kiến trúc |
| `pyscn analyze --json --output - --select communities src/` | Phân cụm module, standalone community JSON |
| `pyscn analyze --json --output - --select cbo,lcom src/` | Coupling/cohesion |
| `pyscn analyze --json --output - --skip-clones src/` | Tạm bỏ clone detector khi codebase lớn |
| `pyscn analyze --html --no-open src/` | Báo cáo HTML (ghi file; chỉ chạy khi được phép hoặc trong bản sao) |
| `pyscn check --select deps src/` | Quality gate có exit code theo ngưỡng cấu hình |

`analyze` mặc định ghi báo cáo vào `.pyscn/reports/` trong working directory; `--json --output -` xuất stdout, tránh ghi báo cáo mặc định. Nếu cần lưu file để so sánh, ghi ngoài project gốc và không lưu code/đường dẫn bí mật. `analyze` exit code 0 chỉ nghĩa là quá trình hoàn thành, không có nghĩa codebase đạt chuẩn. Dùng `check` khi cần gate và đọc ngưỡng của phiên bản đang dùng. Xem `diagnostics`, `failures`, số file và scope trong báo cáo; không coi kết quả một phần là đầy đủ.

Nếu sử dụng MCP `analyze_code`, khám phá schema của tool trước. Các bản có community context map nhận `analyses` chứa `communities` và `output_mode: "full"`; dùng đúng enum từ `tools/list`, không copy nguyên tên selector CLI vào MCP nếu khác. Bản không hỗ trợ thì chạy CLI như trên trên scope an toàn.

### Bước 25.8. Hiểu kết quả và quyết định tổ chức lại thư mục

| Phép đo | Ý nghĩa | Quyết định kiến trúc |
|---|---|---|
| Dependency graph, cycles | Module import lẫn nhau | Xem xét phá vòng phụ thuộc, tách interface |
| Community detection (Leiden) | Phân nhóm dựa trên quan hệ import | Gợi ý các module nên xem xét cùng nhau |
| Bridge modules | Module nối nhiều nhóm | Kiểm tra trách nhiệm chung và điểm coupling |
| CBO | Coupling ở cấp class | Giảm phụ thuộc không cần thiết |
| LCOM4 | Thiếu gắn kết phương thức của class | Xem xét tách trách nhiệm nếu có bằng chứng |
| Complexity/hotspots | Độ phức tạp và nơi tập trung vấn đề | Ưu tiên điều tra, không tự động chia file |
| Health score | Chỉ số tổng hợp | So sánh trước/sau cùng version, scope, config |

Phân cụm thuật toán không phải ranh giới nghiệp vụ. Không tự gộp module vì một cluster, không ép mọi project về một cây thư mục mẫu. Phân tích thêm entry point, API công khai, dynamic imports, plugin registration, đường dẫn dữ liệu, config, tests, packaging, pickle/model artifacts và scripts CI. Dependency graph tĩnh không đảm bảo quan sát mọi runtime dependency. Một score cao hơn không chứng minh behavior đúng hơn.

```mermaid
flowchart TD
    A[Approved source scope] --> B[PySCN static analysis]
    B --> C[Dependency and community results]
    C --> D[Review domain responsibilities and runtime contracts]
    D --> E[Proposed directory tree and move plan]
    E --> F{Explicit user approval}
    F -->|Pending| G[STOP - report only]
    F -->|Approved| H[Separate implementation task]
    H --> I[Regression tests and architecture recheck]
```

MCP Architect bổ sung phân tích ảnh hưởng (Bước 26); Rope MCP hỗ trợ di chuyển sau duyệt (Bước 27). Người dùng đã xác nhận cài hai MCP này, chưa xác nhận chạy refactor thực tế.

### Bước 25.9. Prompt audit cấu trúc project (chỉ đọc)

```text
Act as a Principal Python Software Architect and use actual PySCN MCP calls to audit the approved Python source scope. Discover tool schemas and the installed version first. Inspect project rules and the main source architecture before making recommendations.

Analyze dependencies, cycles, layer violations, coupling, cohesion, complexity, clones, directory hotspots and module communities. Use the documented PySCN CLI in an isolated copy if the installed MCP does not expose the needed analysis. Never scan reference folders, MCP implementation directories, secrets, virtual environments, caches or generated artifacts. Do not rely solely on glob exclusions when strict isolation is required.

Explain each finding with file:line or graph evidence. Separate static findings from runtime assumptions, and disclose failed analyzers or incomplete coverage. Validate clusters against business responsibilities, public APIs, dynamic imports, configuration, data paths, tests and packaging.

Deliver: current directory tree; Mermaid dependency graph; evidence-backed proposed directory tree; old-to-new file mapping; imports and other references affected by each move; prioritized migration waves; risks; regression test plan; rollback plan. Preserve existing functionality and numerical reproducibility. Do not optimize or delete code just to improve a score.

Do not edit, move, rename, delete, install, generate project files, change rules, write memory, or run tests in the original project. If safe analysis is impossible, skip and disclose it. Present the report and STOP. Wait for explicit approval before any structural refactoring.
```

### Bước 25.10. Troubleshooting

| Vấn đề | Cách xử lý |
|---|---|
| `pyscn` không có trong PATH | Kiểm tra `uv tool list`, `uv tool bin-dir`, `uv tool update-shell` |
| `pyscn-mcp` không có | Kiểm tra package/wheel và executable thực tế trong UV tool environment |
| Wheel không tương thích | Kiểm tra `uname -m`, Python launcher; ưu tiên Python 3.12, không ép build source khi chưa có yêu cầu |
| Cursor connected nhưng không hiện tools | Inspector `tools/list`, MCP log, JSON và đường dẫn tuyệt đối; reload |
| Config không được áp dụng | Kiểm tra config discovery, tool schema, đường dẫn target, `PYSCN_CONFIG` nếu có; chuyển sang bản sao cô lập |
| Quét nhầm reference hoặc quá nhiều file | Dừng scan, không dùng báo cáo sai phạm vi; kiểm tra scope và cấu hình lại trên bản sao |
| JSON thiếu analyzer hoặc kết quả không đủ | Kiểm tra `diagnostics`, `failures`, `--select`, version và schema |
| Scan clone tốn RAM/CPU | Giảm scope, chạy từng nhóm phân tích hoặc `--skip-clones`; không chạy nhiều scan đồng thời |

Không coi dấu xanh là kiểm chứng tất cả phép phân tích. Sau discovery, gọi `analyze_code` trên một file Python được phép hoặc scope cô lập nhỏ, kiểm tra JSON thực tế rồi mới phân tích toàn bộ scope.

### Bước 25.11. Update, uninstall và chuyển máy

Cập nhật (ngoài audit):

```bash
uv tool upgrade pyscn
pyscn version
uv tool list
command -v pyscn-mcp
```

Kiểm tra lại `tools/list`, config schema, executable và reload Cursor; cập nhật JSON nếu đường dẫn đã đổi.

Gỡ: tắt server, sao lưu và xóa **chỉ** mục `pyscn` khỏi `mcpServers` đúng scope. Sau đó:

```bash
uv tool uninstall pyscn
```

Không xóa `.pyscn.toml`/report của project tự động; chúng có thể chứa cấu hình cần tái sử dụng. Khi chuyển máy, lưu phiên bản package, config TOML đã duyệt, phạm vi phân tích, kết quả tools/list và report không chứa secrets. Cài lại UV tool, phát hiện đường dẫn executable mới, cấu hình MCP rồi kiểm tra như 25.1–25.10. Không copy virtual environment giữa các máy.

## Bước 26. MCP Architect — Phân tích cấu trúc và ảnh hưởng của thay đổi

**Phạm vi khuyến nghị:** UV tool cài một lần cho user, đăng ký **Project MCP** trong `.cursor/mcp.json`. Đây là cách người dùng đã cài trong Brain-Alpha-API. Có thể đăng ký global nếu cần, nhưng không đăng ký trùng hai scope. Server stdio cục bộ, không cần API key.

Repository: <https://github.com/kannajune/mcp-architect>  
PyPI: <https://pypi.org/project/mcp-architect/>  
Manifest: <https://github.com/kannajune/mcp-architect/blob/main/pyproject.toml>  
Server: <https://github.com/kannajune/mcp-architect/blob/main/src/mcp_architect/server.py>

**Trạng thái xác minh (08/12/2026):** người dùng xác nhận cài đặt thành công sau khi gỡ môi trường UV cũ và cài lại với Python 3.12, `mcp<2`. Chưa có log phiên bản dependency sau sửa hoặc kết quả scan kiến trúc thực tế. Bản 0.2.1 trong manifest/PyPI là phiên bản tham chiếu, không mặc định là phiên bản đang chạy trên máy người dùng.

### Bước 26.1. Chuẩn bị và cài đặt trên máy mới

Mở Terminal ở bất kỳ thư mục nào; không tạo project mới. Nếu chưa cài UV, thực hiện Bước 2.

```bash
uv --version
uv python install 3.12
```

Cài mới (đã bổ sung ràng buộc tương thích từ sự cố thực tế):

```bash
uv tool install --python 3.12 --with 'mcp<2' mcp-architect
```

Nếu cần tái lập bản phát hành tham chiếu 0.2.1, dùng **thay cho** lệnh trên:

```bash
uv tool install --python 3.12 --with 'mcp<2' 'mcp-architect==0.2.1'
```

MCP Architect 0.2.1 yêu cầu Python >=3.10 và khai báo `mcp>=1.2.0` nhưng import `mcp.server.fastmcp.FastMCP` (API SDK 1.x). Vì vậy dependency resolver có thể chọn SDK 2.x không tương thích. Ràng buộc `mcp<2` xử lý lỗi này; không phải hạ cấp Python của project. Nếu bản Architect tương lai đã chuyển sang SDK 2.x, kiểm tra manifest và source thay vì ép ràng buộc cũ. Không dùng `uv add` hay `pip install` vào Python hệ thống.

### Bước 26.2. Kiểm tra executable và dependency

```bash
uv tool list
command -v mcp-architect
realpath "$(command -v mcp-architect)"
```

Nếu không tìm thấy lệnh, dùng `uv tool update-shell` rồi mở terminal mới, hoặc `export PATH="$(uv tool bin-dir):$PATH"` cho phiên hiện tại. Không cấu hình Cursor bằng đường dẫn chưa tồn tại.

```bash
"$(uv tool dir)/mcp-architect/bin/python" - <<'PY'
import sys
from importlib.metadata import version
print('Python:', sys.version)
print('MCP SDK:', version('mcp'))
print('MCP Architect:', version('mcp-architect'))
from mcp.server.fastmcp import FastMCP
from mcp_architect.server import main
print('FastMCP and server imports: OK')
PY
```

Kết quả mong muốn: Python 3.12.x, MCP SDK 1.x, cả hai import thành công. Ghi lại version chính xác để cài trên máy khác. Nếu lỗi, thực hiện Bước 26.6 trước khi bật server.

### Bước 26.3. Đăng ký project MCP vào Cursor

Mở Terminal tại root project thực tế (ví dụ trên máy hiện tại):

```bash
cd "$HOME/Desktop/Brain-Alpha-API"
pwd
umask 077
mkdir -p .cursor
if [ -f .cursor/mcp.json ]; then
  cp .cursor/mcp.json ".cursor/mcp.json.bak.$(date +%Y%m%d-%H%M%S-%N)"
fi
cursor .cursor/mcp.json
```

Thêm mục sau **bên trong** `mcpServers`. Không ghi đè MemoryGraph, Handbook hoặc MCP khác.

```json
"mcp-architect": {
  "command": "${userHome}/.local/bin/mcp-architect",
  "args": []
}
```

Đây là mẫu portable nếu `uv tool bin-dir` là `~/.local/bin` và Cursor hỗ trợ nội suy `${userHome}`. Nếu khác, dùng đường dẫn tuyệt đối từ `command -v mcp-architect`. Ví dụ file mới hoàn chỉnh (chỉ khi chưa có server nào):

```json
{
  "mcpServers": {
    "mcp-architect": {
      "command": "${userHome}/.local/bin/mcp-architect",
      "args": []
    }
  }
}
```

Nếu muốn global, thay file bằng `$HOME/.cursor/mcp.json` và sao lưu file đó; không giữ hai đăng ký trùng. Lưu Nano Ctrl+O → Enter → Ctrl+X. Kiểm tra cú pháp và tên server không in secrets:

```bash
python3 -m json.tool .cursor/mcp.json > /dev/null
python3 -c 'import json,pathlib; print(list(json.loads(pathlib.Path(".cursor/mcp.json").read_text())["mcpServers"]))'
```

Với global, thay đường dẫn tương ứng. Kiểm tra duplicate key theo Phụ lục A.6.

### Bước 26.4. Kiểm tra stdio và Cursor

```bash
mcp-architect
```

Nếu chạy và chờ input, Ctrl+C để dừng. Không coi việc chờ input là bằng chứng MCP đã kết nối. Nếu đã có Node/npm (A.1), kiểm tra handshake và tool discovery:

```bash
npx -y @modelcontextprotocol/inspector \
  --cli "$(command -v mcp-architect)" --method tools/list
```

Sau đó Ctrl+Shift+P → Developer: Reload Window (hoặc đóng hoàn toàn Cursor và mở lại đúng project). Bật `mcp-architect` trong Settings → Tools & MCP. Kiểm tra Output → MCP Logs nếu không kết nối. Số tool dự kiến ở mã nguồn 0.2.1 là 5; schema thực tế là nguồn chuẩn.

### Bước 26.5. Các tools và phạm vi an toàn

| Tool | Chức năng | Tham số chính (kiểm tra schema thực tế) |
|---|---|---|
| `architecture_overview` | Tổng quan stack, entry points, cây cấu trúc | `path` |
| `dependency_graph` | Import graph, hub, dependency cycle | `path`, `language` |
| `impact_analysis` | Importer trực tiếp và bắc cầu của module định thay đổi | `target`, `path`, `language` |
| `hotspots` | File lớn, phức tạp và churn nếu có lịch sử Git | `path`, `top` |
| `explain` | Trách nhiệm, symbol và dependency của file/thư mục | `path`, `module` |

Theo source hiện tại, không có tham số `exclude` tùy chỉnh ở các tools này. `.pyscn.toml` không áp dụng cho Architect. `MCP_ARCHITECT_ROOT` chỉ đặt root mặc định cho đường dẫn tương đối, không khóa truy cập filesystem. Đăng ký local cũng không phải sandbox. Log thực tế ban đầu có `sandboxed=false`.

**Không truyền root Brain-Alpha-API vào tool quét đệ quy nếu root chứa `Reference-System/`, `Reference-System-md/`, `Docs/ACE_API__Gold_/`, `.cursor/mcp-tools/` hoặc các thư mục bị cấm khác.** Dùng đường dẫn tuyệt đối của source được duyệt; để phân tích liên-module toàn dự án, dùng bản sao cô lập đã loại bỏ thư mục tham khảo, symlink, secrets, cache, venv, dữ liệu thực. Không sao chép `.git` nếu không được phép; khi đó churn Git không khả dụng. Không giả định static graph bao phủ dynamic imports, plugin registry hoặc đường dẫn cấu hình. Kết quả giới hạn phạm vi có thể thiếu cạnh dependency.

Smoke test: yêu cầu Agent gọi `architecture_overview` với đường dẫn tuyệt đối của một thư mục source đã duyệt, chỉ trả kết quả trong chat. Không thử bằng quét root không kiểm soát. Sau đó sử dụng prompt tổng hợp Bước 28.

### Bước 26.6. Troubleshooting — lỗi FastMCP / Connection closed đã gặp thực tế

Log ngày 08/12/2026 lúc 00:24:05 cho thấy môi trường cũ dùng Python 3.14 và MCP SDK 2.x:

```text
from mcp.server.fastmcp import FastMCP
ModuleNotFoundError: No module named 'mcp.server.fastmcp'. This is mcp 2.x ...
Connection failed: MCP error -32000: Connection closed
```

Đây là lỗi import xác định được từ traceback. `Connection closed` chỉ là hệ quả server thoát. Python 3.14 không tự nó chứng minh gây lỗi; nguyên nhân trực tiếp là SDK không tương thích. Dòng `createClient ... initializing, success=true` chưa xác nhận server hoạt động. Lần retry lúc 00:25:08 chỉ có `Connection closed`, không phải traceback mới.

**Quy trình đã thành công:** tắt riêng MCP Architect trong Cursor; gỡ tool và cài lại môi trường tương thích. Không chỉ chạy `--force` lặp lại; phương án gỡ sạch rồi cài lại được người dùng xác nhận thành công.

```bash
uv tool uninstall mcp-architect
uv python install 3.12
uv tool install --python 3.12 --with 'mcp<2' mcp-architect
```

1. Chạy kiểm tra import và version tại Bước 26.2.
2. Kiểm tra launcher bằng `command -v` và `realpath`.
3. Giữ cấu hình executable ban đầu tại Bước 26.3 nếu đúng. Không cần đổi sang Python trực tiếp, không sửa source MCP.
4. Đóng/mở lại Cursor hoặc Reload Window, bật server. Xem log với timestamp mới và kiểm tra tool discovery.

Nếu vẫn lỗi: kiểm tra file cấu hình project/global thực tế, đường dẫn launcher, shebang (`head -n 1 "$(command -v mcp-architect)"`), kiểm tra trực tiếp môi trường UV và Inspector. Chỉ khi launcher còn trỏ sai, cân nhắc gọi đúng Python môi trường UV với `-c "from mcp_architect.server import main; main()"` (phương án dự phòng, không phải bước cần thiết đã dùng). Không ép `mcp<2` trên toàn máy hoặc những MCP khác. Không in toàn bộ JSON chứa API key.

### Bước 26.7. Update, uninstall và chuyển máy

Ghi lại Python, Architect, MCP SDK và đường dẫn executable đã kiểm tra. Nếu cập nhật, dùng release đã xem manifest; với bản còn dùng API v1, giữ `--with 'mcp<2'`. Ví dụ tái lập phiên bản tham chiếu (gỡ/cài lại trong giai đoạn setup nếu cần):

```bash
uv tool uninstall mcp-architect
uv tool install --python 3.12 --with 'mcp<2' 'mcp-architect==0.2.1'
```

Gỡ hoàn toàn: tắt server, xóa **riêng** mục `mcp-architect` trong cấu hình đăng ký, rồi `uv tool uninstall mcp-architect`. Không xóa `.cursor` hoặc các MCP khác. Khi chuyển máy, thực hiện lại Bước 26.1–26.5; không copy UV venv cũ. Kiểm tra dependency và handshake sau mọi upgrade.

## Bước 27. Rope MCP — Tái cấu trúc file, module và Python imports

**Phạm vi:** UV tool cài một lần, đăng ký **Project MCP** (khuyến nghị). Rope có tool ghi, khác với MCP Architect; giới hạn quyền và chỉ sử dụng sau khi có duyệt. Không cần API key. Người dùng xác nhận cài đặt thành công ngày 08/12/2026. Chưa có log phiên bản dependency, số tool hiển thị thực tế hoặc thao tác move đã chạy trên project.

Repository: <https://github.com/krystofbe/rope-mcp-server>  
PyPI: <https://pypi.org/project/rope-mcp-server/>  
Manifest: <https://github.com/krystofbe/rope-mcp-server/blob/main/pyproject.toml>  
Server: <https://github.com/krystofbe/rope-mcp-server/blob/main/src/rope_mcp_server/server.py>

### Bước 27.1. Cài đặt bằng UV trên máy mới

```bash
uv --version
uv python install 3.12
uv tool install --python 3.12 rope-mcp-server==0.1.2
```

Manifest 0.1.2 yêu cầu Python >=3.12, `fastmcp>=2.14.3` và `rope>=1.14.0`. Server dùng `from fastmcp import FastMCP` — thư viện riêng, không giống import `mcp.server.fastmcp` của Architect. **Không áp dụng `mcp<2` mặc định**: chỉ pin khi xác định được dependency xung đột cụ thể. Tool environment tách biệt với Architect và Python project.

### Bước 27.2. Xác minh môi trường

```bash
uv tool list
command -v rope-mcp-server
realpath "$(command -v rope-mcp-server)"
```

```bash
"$(uv tool dir)/rope-mcp-server/bin/python" - <<'PY'
import sys
from importlib.metadata import version
print('Python:', sys.version)
for pkg in ['rope-mcp-server', 'rope', 'fastmcp', 'mcp']:
    print(pkg, version(pkg))
from rope_mcp_server.server import main
print('Server import: OK')
PY
```

Ghi lại kết quả thực tế, không suy đoán phiên bản phụ thuộc từ phiên bản package chính. Nếu thiếu launcher, dùng cách xử lý PATH ở 26.2. Nếu lỗi import, thực hiện 27.7.

### Bước 27.3. Cấu hình local trong Cursor

Tại root project thực tế:

```bash
cd "$HOME/Desktop/Brain-Alpha-API"
pwd
umask 077
mkdir -p .cursor
if [ -f .cursor/mcp.json ]; then
  cp .cursor/mcp.json ".cursor/mcp.json.bak.$(date +%Y%m%d-%H%M%S-%N)"
fi
cursor .cursor/mcp.json
```

Thêm mục sau vào `mcpServers`:

```json
"rope-refactor": {
  "command": "${userHome}/.local/bin/rope-mcp-server",
  "args": []
}
```

Giữ nguyên MemoryGraph, Handbook và Architect. Nếu đường dẫn bin khác, thay bằng `command -v rope-mcp-server`. Nếu dùng global thay vì local, chỉ thêm tại `$HOME/.cursor/mcp.json`, không đăng ký trùng. Cài UV global không có nghĩa server phải đăng ký global.

Ví dụ hai mục kiến trúc cùng cấp (chỉ minh họa đoạn trong `mcpServers`, không phải thay thế toàn bộ cấu hình hiện tại):

```json
{
  "mcp-architect": {
    "command": "${userHome}/.local/bin/mcp-architect",
    "args": []
  },
  "rope-refactor": {
    "command": "${userHome}/.local/bin/rope-mcp-server",
    "args": []
  }
}
```

Lưu file và kiểm tra:

```bash
python3 -m json.tool .cursor/mcp.json > /dev/null
python3 -c 'import json,pathlib; print(list(json.loads(pathlib.Path(".cursor/mcp.json").read_text())["mcpServers"]))'
```

Kiểm tra duplicate key theo A.6 và không in secret.

### Bước 27.4. Kiểm tra kết nối (chưa thực hiện refactor)

```bash
rope-mcp-server
```

Nếu server chờ stdio, nhấn Ctrl+C; kiểm tra handshake thực tế với Inspector:

```bash
npx -y @modelcontextprotocol/inspector \
  --cli "$(command -v rope-mcp-server)" --method tools/list
```

Reload Window hoặc đóng/mở Cursor → Settings → Tools & MCP → `rope-refactor`. Mã nguồn 0.1.2 đăng ký 10 tools. Số thực tế lấy từ `tools/list`; không gọi thao tác move để kiểm tra kết nối. Có thể tắt Rope hoặc các write tools trong giai đoạn audit; bật lại khi đã duyệt migration plan. Tắt auto-approval cho thao tác ghi nếu phiên bản Cursor hỗ trợ.

### Bước 27.5. Tools và quyền thay đổi

| Tool | Mục đích | Trước khi duyệt |
|---|---|---|
| `list_symbols` | Liệt kê top-level symbols | Chỉ khi kiểm chứng không ghi project; nếu không thì dùng bản sao được duyệt |
| `move_symbol` | Di chuyển class/function, cập nhật tham chiếu | Cấm |
| `move_module` | Chuyển module/package | Cấm |
| `move_and_rename_module` | Chuyển và đổi tên module | Cấm |
| `convert_module_to_init` | Chuyển module thành package qua `__init__.py` | Cấm |
| `convert_module_to_package` | Chuyển module thành package lồng | Cấm |
| `rename_symbol` | Đổi tên symbol trên phạm vi project | Cấm |
| `extract_method` | Tách đoạn code thành function/method | Cấm |
| `inline_variable` | Inline biến | Cấm |
| `close_rope_project` | Đóng đối tượng project | Chỉ dùng nếu không gây ghi trạng thái/cache; không cần trong audit |

Các tool refactor nhận `project_path` và đường dẫn/symbol theo schema; đọc `tools/list` trước. Rope có thể tạo metadata `.ropeproject` hoặc ghi trạng thái project tùy phiên bản/cách mở, nên không coi `list_symbols`/`close_rope_project` là read-only tuyệt đối. Nếu chưa xác minh, không gọi chúng trên project gốc trước duyệt. Không giả định có chế độ dry-run cho mọi tool. Dùng diff trên bản sao sau khi được cho phép thay vì chạy thật rồi mới hỏi.

### Bước 27.6. Rủi ro và cách ly

- Không cho Rope xử lý root có thư mục cấm: công cụ refactor project-wide có thể đọc/sửa file ngoài module đích. Local MCP và prompt không phải cơ chế chặn filesystem.
- `move_and_rename_module` có logic xử lý tên file xung đột/đường dẫn và có thể thao tác nhiều file; kiểm tra mã nguồn phiên bản đang dùng. Không sử dụng trên project gốc khi chưa có kiểm thử trên bản sao cô lập.
- Không bảo đảm Rope cập nhật dynamic imports (`importlib`, strings), entry points, `pyproject.toml`, tài nguyên, JSON/YAML/TOML, checkpoint pickle, database/cache paths, multiprocessing hoặc Rust build manifests. Kiểm tra thủ công và chạy regression test.
- Không xóa test hoặc thay đổi logic toán học/tài chính để làm refactor pass. Không trộn tối ưu hiệu năng, shrink hoặc Rust migration vào cùng đợt.
- Giữ nguyên thay đổi chưa commit của user, kiểm tra diff và backup riêng; không dùng `git reset --hard`, `git clean -fd` hoặc rollback toàn project để hoàn tác một batch.

Quy trình chuẩn và approval gate: Bước 28.

### Bước 27.7. Troubleshooting, cập nhật và chuyển máy

Nếu `Connection closed`, kiểm tra traceback mới, Python của UV tool, imports và Inspector như 27.2–27.4. Nếu môi trường cũ lỗi, có thể làm sạch và cài lại đúng bản:

```bash
uv tool uninstall rope-mcp-server
uv tool install --python 3.12 rope-mcp-server==0.1.2
```

Đây là hướng dẫn dự phòng, không phải lỗi đã xảy ra ở máy người dùng. Không cài lại toàn bộ UV hoặc MCP Architect. Khi cập nhật, xem release/manifest trước, dùng `uv tool upgrade rope-mcp-server` nếu muốn nâng bản hiện tại; nếu pin cũ không cho phép nâng, cài lại phiên bản đã chọn. Sau update kiểm tra import, tools, permission và rehearsal trước khi refactor.

Gỡ cài: tắt server, xóa mục `rope-refactor` khỏi file cấu hình tương ứng rồi `uv tool uninstall rope-mcp-server`. Không xóa source hoặc `.cursor` chung. Máy mới: thực hiện lại các bước 27.1–27.4 và lưu phiên bản dependency thực tế. Không copy venv/tool directory cũ.

## Bước 28. Quy trình phối hợp PySCN + MCP Architect + Rope — Structural Refactoring

**Mục tiêu:** phân tích, đánh giá và đề xuất tổ chức file/thư mục; không thay đổi thuật toán, mô hình toán học, business logic hoặc hành vi ứng dụng. Handbook chỉ cung cấp chuẩn tham chiếu, không tự sinh rules. Quy trình này độc lập với bug audit Bước 9–10 và performance/shrink/Rust migration. Mọi thao tác ghi cần approval.

| Công cụ | Giai đoạn phân tích | Giai đoạn thực thi đã duyệt |
|---|---|---|
| PySCN | CBO/LCOM, complexity, dependency, community | Đo lại cùng phạm vi, cùng cấu hình |
| MCP Architect | Overview, impact, hotspots | Kiểm tra import graph và impact sau thay đổi |
| Agent Engineering Handbook | Chuẩn thiết kế tham chiếu | Đối chiếu chất lượng, không ghi rules |
| Rope | Discovery schema; không gọi write tools | Move/rename được duyệt, cập nhật imports |
| Pytest/Hypothesis và công cụ audit hiện có | Baseline nếu môi trường cô lập đã được phép | Regression, edge cases và kiểm chứng hành vi |

```mermaid
flowchart TD
    A[Inspect rules and authorized source scope] --> B[PySCN and MCP Architect]
    A --> C[Handbook reference standards]
    B --> D[Architecture audit and Red Team]
    C --> D
    D --> E[Current and proposed trees]
    E --> F[File-by-file plan and validation]
    F --> G{Explicit user approval?}
    G -->|No| H[STOP - no project changes]
    G -->|Yes| I[Preserve changes and baseline tests]
    I --> J[Isolated rehearsal with Rope]
    J --> K{Regression and scope checks pass?}
    K -->|No| L[Reject or revise plan]
    K -->|Yes| M[Approved incremental migration]
    M --> N[Regression tests and architecture re-evaluation]
    N --> O{Acceptance criteria met?}
    O -->|No| P[Rollback only affected changes]
    O -->|Yes| Q[Final tree and evidence report]
```

### Bước 28.1. Prompt tổng hợp dành cho Cursor Agent

```text
# ROLE: Principal Software Architect & Structural Refactoring Engineer

Perform a rigorous, evidence-backed structural audit of the current project. Propose a simpler, more logical and maintainable directory architecture, preserving all current functionality. This is NOT a performance optimization, dead-code removal or algorithm migration task.

1. DISCOVERY AND SCOPE
- Read existing .cursor/rules/, project documentation, pyproject.toml, entry points, dependencies, test structure and relevant configuration first.
- Inventory authorized files, packages, modules, their responsibilities and runtime/data flows. Identify actual project architecture rather than imposing a generic template.
- Discover real tool schemas and installed versions. Use actual PySCN MCP/CLI for architecture metrics, dependency and communities; MCP Architect for overview, dependency graph, impact, hotspots and explain; Agent Engineering Handbook as reference standards. Inspect Rope schemas to assess feasibility; do not invoke write tools. Do not assume list_symbols or close_rope_project is safe on the original tree if it may create metadata.
- Completely exclude Reference-System/, Reference-System-md/, Docs/ACE_API__Gold_/, .cursor/mcp-tools/, .venv/, third-party repositories, secrets, generated artifacts and their descendants. Do not follow symlinks. A default root, project MCP registration, glob or instruction is not a sandbox. Never scan the unrestricted project root. If a tool cannot honor exclusions, use a previously authorized isolated copy with no prohibited files or skip and disclose the gap. If creating a copy or running tests requires permission, request it or defer; no new files in the original project.

2. STRUCTURAL AUDIT
- Evaluate root clutter, misplaced files, unclear names, excessive nesting, oversized or over-fragmented modules, mixed responsibilities, separation of source/tests/config/docs/experiments, public/private API boundaries, coupling, cohesion, circular imports and dependency direction.
- Cross-check PySCN communities with real domain responsibilities and import graph. Use impact analysis for every proposed move; do not assume graph clusters alone dictate folder layout. Record actual measured evidence, paths/lines and tool failures.
- Apply SOLID, DRY, KISS, YAGNI and separation of concerns pragmatically. Reject changes justified only by aesthetics or unnecessary architecture patterns.

3. RED TEAM
- Challenge current and proposed structures. Check dynamic/relative imports, entry points, uv execution, resource/config paths, dependency manifests, serialization/checkpoints, multiprocessing, database/cache locations, Rust extensions, tests/fixtures, reproducibility and financial/backtesting logic. Check filename collisions, package __init__.py side effects, namespace packages and public import compatibility.
- Treat static analysis as incomplete. Distinguish simulated failure scenarios from verified findings. Do not fabricate metrics, benchmarks, test results or MCP calls. Keep unavailable evidence explicit.

4. PROPOSAL AND MIGRATION PLAN
- Show current and proposed directory trees, each directory's responsibility, current/proposed Mermaid dependency diagrams and rationale for every change.
- Provide a file-by-file matrix: current path | proposed path | action (KEEP/MOVE/RENAME/SPLIT/MERGE/CREATE/DELETE) | evidence and reason | affected dependencies | risk | acceptance test | rollback method.
- Separate DELETE, SPLIT, MERGE and public API changes for explicit approval. Identify Rope-compatible changes and manual checks. Order batches to minimize broken intermediate states. Compare against the option of keeping current structure.
- Score current/proposed architecture out of 100: directory organization 20, responsibility separation 20, dependencies 20, maintainability 15, testability 10, naming 5, extensibility 5, simplicity 5. Justify scores; label proposed scores as estimates, not measured PySCN outputs.
- Specify baseline/after test strategy, same-scope metrics and import/config/runtime validation. Include residual risks and limitations.

5. APPROVAL GATE — STOP
- Deliver the audit, red-team review, trees and migration plan in Vietnamese directly in chat. Do not write report files unless separately approved.
- Before explicit approval, DO NOT create, move, rename, split, merge, delete or edit any project file. DO NOT run Rope write tools, modify tests/configs/rules/hooks/MCP settings, install packages, alter Git history or write MemoryGraph. Do not run commands that execute untrusted code or change production services. Honor the read-only isolation policy even for tools described as analysis tools.
- STOP after the plan. Wait for explicit approval of specific changes; agreement with the audit, silence or incomplete feedback is not authorization. Approval of one batch is not approval of additional scope.

6. ONLY AFTER APPROVAL
- Preserve unrelated user changes and establish a recoverable checkpoint without destructive Git operations. Capture baseline tests in an authorized isolated environment, rehearse approved changes with Rope, inspect full diff and check excluded paths remain untouched. If unable to isolate safely, STOP.
- Implement only approved changes incrementally. Validate imports, public APIs, config/resource paths, entry points, tests, numerical outputs and runtime behavior after each batch. Do not change algorithms, models, business logic, financial methods, dependencies or tests to conceal regression. Fast-anything, Shrink-anything and rust-anything are out of scope.
- Re-run PySCN and MCP Architect with the same scope/settings. Roll back only failed changes, preserving user work. If new changes are necessary, request separate approval. Report final tree, actual before/after evidence, failed tests and remaining risks.
```

### Bước 28.2. Tiêu chí chấp nhận và checklist

- Có inventory đúng scope, current/proposed tree, dependency graph, file mapping và lý do từng thay đổi; không có nhận định dựa trên thư mục tham khảo.
- Kết quả trước/sau dùng cùng scope/phiên bản/cấu hình; không nhầm điểm đánh giá thủ công với health score của PySCN.
- Trước duyệt: project gốc, tests, rules, hooks, config, database và lịch sử Git không đổi; xác nhận bằng bằng chứng phù hợp, không chỉ lời tuyên bố của Agent.
- Sau duyệt: diff đúng phạm vi; không thất lạc file, không broken import, entry point và data path vẫn hoạt động; regression test không bị giảm độ bao phủ để hợp thức hóa thay đổi. Với logic tài chính, so sánh output, ordering, seed và tolerance đã duyệt.
- Nếu chưa chạy baseline, chưa xác nhận dependency hoặc không có isolation an toàn, đánh dấu chưa kiểm chứng và không tự động áp dụng plan.

## Bước 29. Graphify — Knowledge Graph của codebase (Project MCP)

Repository: <https://github.com/Graphify-Labs/graphify>  
Package: <https://pypi.org/project/graphifyy/>  

### Bước 29.1. Phạm vi và vai trò

Graphify lập chỉ mục cấu trúc code và tài liệu; MemoryGraph lưu kinh nghiệm, quyết định và các phát hiện qua nhiều phiên làm việc. Hai công cụ bổ sung cho nhau.

| Thành phần | Phạm vi |
|---|---|
| Graphify CLI và MCP executable | Global, môi trường riêng của `uv tool` |
| Cursor integration / Skill / Rule | Project |
| Graph và cache `graphify-out/` | Project |
| `.cursor/mcp.json` | Project |
| Watcher / Git hooks | Project, tùy chọn |

Không cần `uv add`, `uv init` hoặc tạo project demo. MCP truy vấn graph cục bộ; bước semantic extraction qua Agent có thể gửi nội dung được chọn tới model của Cursor. Không coi toàn bộ quy trình là offline tuyệt đối.

### Bước 29.2. Cài executable một lần

Trong Terminal Ubuntu:

```bash
uv tool install --python 3.12 'graphifyy[mcp,watch]'
```

Tên package là `graphifyy` (hai chữ y). Extra `mcp` bổ sung server, `watch` bổ sung theo dõi thay đổi file. Nếu không cần watcher, chỉ cần `graphifyy[mcp]`.

```bash
uv tool list
graphify --help
command -v graphify
command -v graphify-mcp
```

Nếu executable không nằm trong PATH:

```bash
uv tool update-shell
export PATH="$HOME/.local/bin:$PATH"
```

Kiểm tra phiên bản thực tế bằng `uv tool list`. Nếu đã cài bản thiếu extra, có thể cài lại bằng `uv tool install --force --python 3.12 'graphifyy[mcp,watch]'`. Không cài lại nếu công cụ đang hoạt động. Không tự áp dụng pin `mcp<2` của MemoryGraph cho Graphify; chỉ xử lý nếu log và metadata dependency chứng minh cần thiết.

### Bước 29.3. Mở dự án cần lập graph

Mở Terminal tích hợp tại thư mục gốc workspace trong Cursor:

```bash
pwd
ls -a
```

Xác nhận đây là project muốn phân tích, không phải thư mục Home. Các bước tiếp theo tạo file cấu hình và artifact trong project; chỉ thực hiện khi đang được phép thiết lập công cụ, không thực hiện trong một audit chỉ đọc.

### Bước 29.4. Cách ly dữ liệu và thư mục không cần phân tích

Mở hoặc tạo file `.graphifyignore` tại root:

```bash
cursor .graphifyignore
```

Bổ sung các dòng sau (giữ các quy tắc đang có):

```gitignore
# External reference projects (giữ nếu có hoặc có thể xuất hiện lại)
Reference-System/
Reference-System-md/
Docs/ACE_API__Gold_/
# Tool environments and generated artifacts
.venv/
.git/
.cursor/
.agents/
.brain/
__pycache__/
.pytest_cache/
.python-checkup-cache/
.mypy_cache/
.ruff_cache/
.hypothesis/
node_modules/
mutants/
graphify-out/
# Secrets, databases and bulky data
.env
.env.*
*.pem
*.key
*.db
*.sqlite
*.sqlite3
*.npz
*.npy
*.parquet
*.log
```

Nếu `Reference-System/` đã bị xóa thì không bắt buộc có dòng này; giữ lại để phòng khi thư mục xuất hiện lại. Các thư mục như `.brain/` và `.cursor/` được loại trừ ở đây để tránh đưa bộ nhớ và cấu hình Agent vào graph; nếu muốn phân tích tài liệu dự án trong đó, chỉ nới phạm vi có chủ đích. Bổ sung đường dẫn dataset, CSV lớn, kết quả backtest và dữ liệu nhạy cảm thực tế của project. Không coi ignore patterns là cơ chế bảo mật tuyệt đối; kiểm tra danh sách file được chọn trước khi giao cho Agent. Graphify cũng có thể tôn trọng `.gitignore` tùy phiên bản.

### Bước 29.5. Cài tích hợp Cursor

Trong Terminal tại root dự án:

```bash
graphify cursor install
```

Kiểm tra kết quả lệnh và những file tích hợp đã tạo:

```bash
ls -la .cursor/rules/ .cursor/skills/ .agents/skills/ 2>/dev/null
git status --short
```

Không cần cả ba thư mục đều tồn tại. Vị trí Rule/Skill tùy phiên bản; xem output của installer. Nếu Cursor chưa nhận diện, chạy `Developer: Reload Window` từ Command Palette (`Ctrl+Shift+P`), kiểm tra Customize → Skills/Rules. Không ghi đè rule có sẵn.

### Bước 29.6. Xây dựng graph lần đầu — chạy trong Agent Chat, KHÔNG phải Terminal

Trong Cursor Agent Mode, nhập:

```text
/graphify .
```

Dấu `/` là slash command của Agent. Nếu nhập vào Bash sẽ gặp `bash: /graphify: No such file or directory`. Đây không phải lỗi cài CLI.

Nếu không có slash command, yêu cầu Agent dùng skill đã cài:

```text
Use the installed Graphify skill to build the current project's knowledge graph. First inspect .graphifyignore and verify the permitted input scope. Exclude all reference projects, virtual environments, generated outputs, secrets and private datasets. Generate graphify-out/graph.json, graph.html and GRAPH_REPORT.md where supported. Do not change existing source code, dependencies or Git history. Do not use a cloud graph service. Report any failed extraction steps.
```

Đối với project lớn, có thể giới hạn thư mục nguồn thực tế thay vì toàn root, sau khi xác định đúng cấu trúc. Bước phân tích AST và semantic có thể tiêu tốn CPU, context và hạn mức Agent; không chạy nhiều lần song song.

### Bước 29.7. Kiểm tra đầu ra và khôi phục khi bị gián đoạn

```bash
ls -lah graphify-out/
ls -lh graphify-out/graph.json graphify-out/graph.html graphify-out/GRAPH_REPORT.md
```

| File | Ý nghĩa |
|---|---|
| `graph.json` | Graph để CLI/MCP truy vấn |
| `graph.html` | Giao diện xem graph, nếu được tạo |
| `GRAPH_REPORT.md` | Báo cáo phân tích graph |
| `cache/` và `.graphify_*` | Cache và dữ liệu trung gian |

Trong quá trình cài đặt thực tế đã thấy `.graphify_ast.json`, `.graphify_chunk_06.json`, `.graphify_chunks.txt`, `.graphify_detect.json`, `.graphify_python`, `.graphify_root` và `.graphify_uncached.txt`, nhưng chưa thấy `graph.json`. Đây là dấu hiệu đầu ra chưa hoàn chỉnh, không đủ để kết luận Agent còn đang chạy hay đã dừng.

Nếu Agent đã dừng, kiểm tra:

```bash
ls -lah graphify-out/
find graphify-out -maxdepth 1 -name '.graphify_chunk_*.json' -print
wc -l graphify-out/.graphify_uncached.txt
```

Lệnh cuối chỉ dùng nếu file tồn tại; số dòng không nhất thiết là số tác vụ còn lại. Yêu cầu Agent:

```text
Resume the interrupted Graphify extraction using the installed skill. Inspect intermediate files and validate cached results before reusing them. Complete missing extraction and merge steps, then generate and validate the final graph. Do not restart the full build unless necessary. Do not modify existing source code. Report incomplete or failed steps and respect .graphifyignore.
```

Không xóa `graphify-out/` khi chưa kiểm tra khả năng tận dụng cache. Chỉ chuyển sang MCP sau khi có graph hợp lệ:

```bash
test -s graphify-out/graph.json && python3 -m json.tool graphify-out/graph.json >/dev/null
```

Nếu có HTML, mở trên Ubuntu:

```bash
xdg-open graphify-out/graph.html
```

### Bước 29.8. Kiểm tra MCP độc lập

Tại root project:

```bash
graphify-mcp --help
graphify-mcp "$PWD/graphify-out/graph.json"
```

Server stdio thường chờ input; nhấn `Ctrl+C` để dừng trước khi Cursor tự khởi động. Việc chờ không chứng minh handshake thành công.

Nếu phiên bản không cung cấp executable `graphify-mcp`, kiểm tra đường dẫn môi trường riêng của UV bằng `uv tool dir`, rồi dùng Python trong môi trường Graphify, ví dụ với đường dẫn mặc định Linux:

```bash
"$(uv tool dir)/graphifyy/bin/python" -m graphify.serve "$PWD/graphify-out/graph.json"
```

Không dùng Python của project để chạy module khi Graphify chỉ được cài global. Có thể dùng `uvx --from 'graphifyy[mcp]' graphify-mcp ...` nếu phiên bản hỗ trợ entry point đó, nhưng ưu tiên executable đã cài để không thay đổi phiên bản ngoài ý muốn.

### Bước 29.9. Đăng ký MCP cục bộ bằng đường dẫn generic

Mở `.cursor/mcp.json` tại root (không dùng `~/.cursor/mcp.json`). Sao lưu file hiện có ra ngoài project nếu cần. Thêm một mục bên trong `mcpServers`, không xóa các server khác:

```json
"graphify": {
  "command": "${userHome}/.local/bin/graphify-mcp",
  "args": ["${workspaceFolder}/graphify-out/graph.json"]
}
```

Ví dụ file đầy đủ khi chỉ có MemoryGraph và Graphify:

```json
{
  "mcpServers": {
    "memorygraph": {
      "command": "${userHome}/.local/bin/memorygraph",
      "args": ["--backend", "sqlite", "--profile", "extended"],
      "env": {
        "MEMORY_SQLITE_PATH": "${workspaceFolder}/.cursor/memory.db"
      }
    },
    "graphify": {
      "command": "${userHome}/.local/bin/graphify-mcp",
      "args": ["${workspaceFolder}/graphify-out/graph.json"]
    }
  }
}
```

Nếu đã có Rope MCP hoặc MCP khác, giữ nguyên. `${userHome}` và `${workspaceFolder}` là biến Cursor thay thế khi chạy, không phải cú pháp Bash. Nếu executable ở nơi khác, dùng đường dẫn thật hoặc biến phù hợp. Nếu phải dùng module thay vì executable, cấu hình `command` trỏ tới Python của môi trường Graphify và `args` gồm `-m`, `graphify.serve`, `${workspaceFolder}/graphify-out/graph.json`.

Kiểm tra JSON và tên các server ngang cấp:

```bash
python3 -m json.tool .cursor/mcp.json > /dev/null
python3 -c 'import json; print(list(json.load(open(".cursor/mcp.json"))["mcpServers"]))'
```

Reload Window rồi vào Customize → MCPs. Bật Graphify nếu Disabled; chấm xanh xác nhận kết nối, không phải xác nhận mọi tool chạy được. Nếu lỗi `Connection closed`, kiểm tra log MCP, đường dẫn graph, quyền đọc và lệnh khởi động thủ công. Không đoán nguyên nhân hoặc cài lại hàng loạt dependency.

### Bước 29.10. Ignore graph và cache

Bổ sung vào `.gitignore`:

```gitignore
# Local Graphify artifacts
graphify-out/
```

Trong `.graphifyignore` cũng giữ `graphify-out/` để tránh lập chỉ mục đệ quy. Với nhu cầu cá nhân, không commit graph vì chứa cấu trúc dự án và có thể chứa nội dung nhạy cảm. Nếu đã track, kiểm tra `git ls-files graphify-out/`; chỉ khi muốn bỏ track, chạy `git rm -r --cached -- graphify-out/` (giữ file trên đĩa nhưng thay đổi Git index, cần được phép). `.gitignore` không tự bỏ track file cũ.

Không bắt buộc thêm vào `.cursorignore`: để Agent đọc trực tiếp report khi cần, có thể giữ nguyên. Nếu cần giảm indexing, cân nhắc `.cursorindexingignore` theo phiên bản Cursor; MCP đọc graph trực tiếp từ filesystem, nhưng các ignore của Cursor không phải sandbox cho MCP. Không xóa cache chỉ để dọn Git status.

### Bước 29.11. Kiểm thử và sử dụng

```bash
graphify query --help
graphify query "show the main execution flow"
```

Trong Cursor Agent:

```text
Use actual Graphify MCP tools to inspect the current project. Retrieve available graph statistics, identify core modules and relationships, trace a main execution path, and cross-check the findings against original source files. Verify excluded paths are absent from the graph. Distinguish extracted edges from inferred relationships. Do not modify source code, graph artifacts, memory databases or Git history. Report tool calls and limitations in Vietnamese.
```

Các tool thường gặp: `query_graph`, `get_node`, `get_neighbors`, `shortest_path`; danh sách cụ thể phụ thuộc phiên bản. Graph không chứng minh thuật toán đúng; dùng Analyzer, CrossHair, Hypothesis và các công cụ audit để xác minh. Trong audit chỉ đọc, chỉ truy vấn graph có sẵn; không rebuild graph trong project gốc.

### Bước 29.12. Cập nhật graph sau khi code thay đổi

Chạy tại root khi được phép cập nhật artifact:

```bash
graphify update .
```

Nếu docs hoặc paper cần semantic extraction lại, dùng `/graphify --update` trong Agent nếu skill hỗ trợ. Kiểm tra `graphify update --help` và `graphify watch --help` của phiên bản cài thực tế.

Tùy chọn theo dõi liên tục:

```bash
graphify watch .
```

Tùy chọn Git hook:

```bash
graphify hook install
```

Chưa bật watcher hoặc hook nếu chưa xác nhận graph ổn định. Hook thay đổi cấu hình/hook của Git; kiểm tra ảnh hưởng tới hook hiện có và quyền của người dùng trước khi cài. Sau pull/merge, kiểm tra graph có cập nhật; có thể cần chạy update thủ công. Nếu MCP vẫn trả dữ liệu cũ sau rebuild, reload server và kiểm tra lại. Không chạy watcher trong audit chỉ đọc.

### Bước 29.13. Project Rule tùy chọn

Nếu installer chưa cung cấp rule tương đương, có thể thêm `.cursor/rules/graphify.mdc` khi được phép cấu hình:

```markdown
---
description: Use Graphify for project architecture and dependency investigation
alwaysApply: true
---
# Graphify usage
- For architecture, dependency and impact-analysis tasks, query Graphify first when a valid graph exists.
- Verify relevant graph findings against current source code; distinguish extracted and inferred edges.
- Respect .graphifyignore and never analyze Reference-System/, Reference-System-md/, Docs/ACE_API__Gold_/ or secrets.
- If graph data is stale or missing, report it. Do not rebuild during read-only audits.
- Do not modify source code or project settings without user authorization.
- Use MemoryGraph for persistent decisions and lessons, not as a substitute for code structure.
```

Rule chỉ hướng dẫn Agent, không bảo đảm tự động gọi MCP trong mọi phiên. Không bắt buộc dùng Graphify cho câu hỏi không liên quan kiến trúc.

**Trạng thái xác minh:** Người dùng đã bắt đầu xây dựng graph và thấy dữ liệu trung gian. Chưa có xác nhận `graph.json` hoàn chỉnh hoặc Graphify MCP kết nối xanh. Không đánh dấu hoàn thành cho đến khi test truy vấn thực tế thành công.

### Bước 29.14. Phối hợp với bộ công cụ kiến trúc hiện tại

| Công cụ | Nhiệm vụ | Ràng buộc |
|---|---|---|
| Graphify | Truy vấn graph cấu trúc, quan hệ và luồng code | Graph phải hiện hành; không rebuild trong audit |
| MemoryGraph | Truy xuất quyết định, kinh nghiệm và kết quả đã lưu | Chỉ đọc trong audit |
| PySCN + MCP Architect | Kiểm tra cấu trúc, coupling và impact độc lập | Đối chiếu với source hiện tại |
| Rope MCP | Đề xuất di chuyển module và kiểm tra imports | Chỉ thực thi ghi sau approval theo Bước 28 |

Khi điều tra kiến trúc, ưu tiên graph có sẵn, đối chiếu với PySCN/MCP Architect và source; không coi các cạnh suy luận là call graph đã chứng minh. Nếu graph thiếu hoặc cũ, báo rõ giới hạn. Quy tắc audit Bước 9–10 và approval gate Bước 28 vẫn được ưu tiên hơn mọi rule cập nhật tự động. Tạm dừng watcher/hook có khả năng ghi artifact trong audit nghiêm ngặt. Không thay đổi code gốc.

### Bước 29.15. Chuyển máy, cập nhật và gỡ cài đặt

Ghi lại phiên bản `graphifyy` từ `uv tool list`, sao lưu cấu hình đã loại secret. Trên máy mới cài executable theo Bước 29.2, kiểm tra biến `${userHome}` / `${workspaceFolder}`, tái tạo graph nếu cần. Không chia sẻ graph/cache chứa code nội bộ khi chưa được phép. Nếu muốn cập nhật, kiểm tra release notes và dùng `uv tool upgrade graphifyy` trong giai đoạn setup; kiểm tra lại CLI, graph schema và MCP. Nếu muốn gỡ, trước tiên dừng watcher, bỏ riêng mục `graphify` khỏi `.cursor/mcp.json`, kiểm tra các hook/rule do installer tạo rồi mới chạy `uv tool uninstall graphifyy`. Giữ graph/cache trừ khi chủ động quyết định xóa; không xóa MemoryGraph hoặc cấu hình MCP khác.


## Bước 30. RTK (Rust Token Killer) — giảm token đầu ra Terminal bằng Cursor Hooks

Repository: <https://github.com/rtk-ai/rtk>  
**Phạm vi:** cài CLI toàn hệ thống theo user (không cần sudo), tích hợp Cursor bằng global hook. Không phải MCP, không phải Skill, không cài bằng `uv add`. Không thêm RTK vào `mcp.json`.

RTK lọc/rút gọn output của các lệnh được hỗ trợ trước khi Agent đọc kết quả, ví dụ Git status/log. Nó không thay thế công cụ kiểm thử, MemoryGraph hay Graphify. Không bảo đảm tiết kiệm một tỷ lệ cố định cho mọi command hay toàn bộ gói Cursor.

### Bước 30.1. Cài executable và kiểm tra

Nếu đã có `rtk`, kiểm tra trước để tránh cài lại nhầm package cùng tên:

```bash
rtk --version
command -v rtk
rtk gain
```

Nếu chưa cài, dùng installer chính thức; đọc nội dung script từ repo trước khi chạy nếu cần kiểm tra nguồn và bản phát hành:

```bash
curl -fsSL https://raw.githubusercontent.com/rtk-ai/rtk/master/install.sh | sh
```

Nếu chưa nhận lệnh, mở Terminal mới hoặc `export PATH="$HOME/.local/bin:$PATH"`. Sau đó chạy lại ba lệnh kiểm tra. Lưu phiên bản thực tế để tái lập trên máy khác. RTK không phụ thuộc `.venv` của Brain-Alpha-API.

### Bước 30.2. Kiểm tra dashboard ban đầu

```bash
rtk gain
```

Trong lần cài thực tế, người dùng thấy:

```text
[warn] No hook installed — run `rtk init -g` for automatic token savings
No tracking data yet.
Run some rtk commands to start tracking savings.
```

Đây không phải lỗi cài đặt. CLI đã chạy, nhưng chưa có hook và chưa có dữ liệu. Không dùng lệnh init mặc định dành cho agent khác; chỉ định Cursor rõ ràng.

### Bước 30.3. Dry-run trước khi thay đổi cấu hình Cursor

```bash
rtk init --global --agent cursor --dry-run
```

Kết quả thực tế trên máy người dùng:

```text
[dry-run] would patch Cursor hooks.json: /home/namduy1012/.cursor/hooks.json
[dry-run] Nothing written.
```

Như vậy, vị trí hook được xác định đúng. Không cần sửa code project hay thêm MCP. Đường dẫn trên chỉ là ví dụ đã quan sát, trên máy khác sẽ là `$HOME/.cursor/hooks.json`.

### Bước 30.4. Sao lưu, tích hợp và chọn telemetry

Nếu file hook đã tồn tại, sao lưu trước (không in nội dung có thể nhạy cảm):

```bash
if [ -f "$HOME/.cursor/hooks.json" ]; then
  (umask 077; cp "$HOME/.cursor/hooks.json" "$HOME/.cursor/hooks.json.bak.$(date +%Y%m%d-%H%M%S)")
fi
rtk init --global --agent cursor
```

Nếu được hỏi `Enable anonymous telemetry?`:

- Yes: đồng ý gửi thống kê sử dụng theo chính sách RTK, không đồng nghĩa cần đăng ký dịch vụ AI bổ sung.
- No: không đồng ý gửi thống kê; ưu tiên lựa chọn này nếu muốn hạn chế thu thập dữ liệu. Không phải điều kiện để dùng hook.

Người dùng đã chọn Yes trong lần cài ngày 27/12/2026. Có thể đổi ý:

```bash
rtk telemetry disable
```

Nếu muốn yêu cầu xóa dữ liệu telemetry đã gửi, xem trợ giúp/chính sách rồi dùng `rtk telemetry forget` nếu phiên bản hỗ trợ. Chưa có xác nhận người dùng đã tắt telemetry. Thống kê RTK local (`rtk gain`) không đồng nghĩa với công bố số liệu online. Không chạy lệnh share/publish nếu không có nhu cầu.

### Bước 30.5. Kiểm tra hook và reload Cursor

Mở bằng Cursor thay vì Nano:

```bash
cursor "$HOME/.cursor/hooks.json"
```

Nếu muốn mở trong cửa sổ Cursor đang dùng, thêm `-r`. Kiểm tra entry đã được installer đăng ký. Phần liên quan đã quan sát trên máy người dùng:

```json
{
  "version": 1,
  "hooks": {
    "preToolUse": [
      {
        "matcher": "Shell",
        "command": "rtk hook cursor"
      }
    ]
  }
}
```

Đây là ví dụ khi chỉ có RTK. Không chép đè toàn bộ file nếu có hook khác; giữ nguyên các entry hiện hữu. Kiểm tra JSON bằng `python3 -m json.tool "$HOME/.cursor/hooks.json" > /dev/null`. Nếu `rtk init --show` chỉ hiện Usage như đã gặp, kiểm tra file hook trực tiếp; không coi Usage là lỗi kết nối. Trong Cursor, mở Command Palette (`Ctrl+Shift+P`) → `Developer: Reload Window` (hoặc khởi động lại Cursor).

### Bước 30.6. Thử tự động trong Agent Chat và đo thực tế

Mở một Git project được phép phân tích. Gửi prompt:

```text
Run git status, git log -10 and git diff --stat using the normal Shell tool. Do not manually prefix commands with rtk. Do not change project files, Git state or configuration. Report the commands and results.
```

Sau khi Agent hoàn thành, chạy trong Terminal:

```bash
rtk gain
```

Kết quả người dùng đã gửi ngày 27/12/2026 (global scope, 3 commands):

| Chỉ số | Kết quả |
|---|---:|
| Input tokens | 707 |
| Output tokens | 440 |
| Token tiết kiệm | 267 (37,8%) |
| `rtk git log -10` | 166 token (35,7%) |
| `rtk git status` | 101 token (64,3%) |
| Git diff passthrough | 0 token (0%) |
| Tổng thời gian thực thi báo cáo | 5 ms |

Kết quả cho thấy hook rewrite đã hoạt động trong lần thử và có command được passthrough. Đây là số đo output của RTK, không phải 37,8% tổng số token mà Cursor tính tiền hay giảm 37,8% toàn bộ context window. Có thể dùng `rtk gain --history` nếu có trong `rtk gain --help` để xem lịch sử. Không cần cố nén các lệnh vốn đã ngắn.

### Bước 30.7. Sử dụng, troubleshooting, cập nhật và gỡ

- Agent chạy Shell thông thường; hook tự rewrite command phù hợp. Dùng `rtk git status` thủ công trong Terminal nếu cần kiểm tra CLI độc lập, nhưng thử thủ công không chứng minh hook đang hoạt động.
- Không có dấu tích xanh MCP đối với RTK. Nếu `rtk gain` không tăng, kiểm tra hook ở đúng user/host Cursor, PATH của Cursor, matcher thực tế, reload, rồi thử command được hỗ trợ. Chạy `rtk hook --help`/`rtk init --help` khi cần; không sửa cấu hình của các agent khác. Với Cursor Remote SSH, xác định host thực thi Shell và hook trước khi cài hoặc sửa.
- Nếu audit cần traceback đầy đủ, diff chính xác, log lỗi hoặc số liệu nghiên cứu, lấy output nguyên bản bằng cách được phiên bản RTK hỗ trợ (kiểm tra `rtk --help`) hoặc tạm vô hiệu hóa riêng RTK hook có chủ đích. Không dùng output rút gọn làm chứng cứ duy nhất. Không chạy command nhạy cảm qua bộ lọc để tìm cách che lỗi hay vượt quyền.
- Không thêm hook RTK lần thứ hai vào `.cursor/hooks.json` của project khi global hook đã đảm nhiệm. Backup config trước cập nhật, sau đó kiểm tra hook, version và dashboard. Khi gỡ, xem `rtk init --help` để chọn đúng tùy chọn uninstall theo agent Cursor; chỉ xóa entry RTK nếu cần gỡ thủ công, giữ hook khác. Sau khi bỏ hook và reload thành công mới gỡ binary bằng phương thức đã cài.

## Bước 31. Headroom — nén và truy xuất ngữ cảnh theo yêu cầu (Global MCP)

Repository: <https://github.com/headroomlabs-ai/headroom>  
**Phạm vi:** cài executable toàn hệ thống theo user bằng UV tool; đăng ký MCP global của Cursor. Chạy local stdio; không đưa dependency vào dự án. Cấu hình trong phần này không định tuyến API Cursor qua proxy, không đổi endpoint/model và không yêu cầu API key mới để nén local.

RTK nhắm vào output Shell; Headroom MCP nhắm vào việc nén dữ liệu/context lớn theo yêu cầu của agent và hỗ trợ lấy lại bản gốc. Headroom MCP-only không phải cơ chế nén tự động toàn bộ context trước khi Cursor gửi model. Không cần chạy proxy chỉ để gọi các tool local.

### Bước 31.1. Cài đặt

```bash
uv tool install --python 3.12 'headroom-ai[mcp]'
```

Không dùng `uv add` hoặc cài `[all]` khi chỉ cần MCP. Nếu đã cài, kiểm tra `uv tool list` trước khi cài lại.

### Bước 31.2. Kiểm tra executable và MCP stdio

```bash
headroom --version
command -v headroom
headroom mcp --help
headroom mcp serve
```

Server stdio có thể đứng chờ client gửi dữ liệu; không cần gõ lệnh khác vào stdin. Nếu không có traceback, nhấn `Ctrl+C` để dừng phiên thủ công trước khi Cursor khởi chạy server. Việc server đứng chờ chưa chứng minh handshake thành công. Nếu version option khác ở bản đang cài, dùng `headroom --help` và `uv tool list`.

### Bước 31.3. Thêm Headroom vào `~/.cursor/mcp.json` (generic)

Mở file bằng Cursor:

```bash
cursor "$HOME/.cursor/mcp.json"
```

Nếu file đã có, sao lưu riêng với quyền truy cập phù hợp; có thể chứa API key. Không gửi toàn bộ file cấu hình vào chat hoặc log. Thêm mục sau **bên trong** `mcpServers` và kiểm tra dấu phẩy giữa các server:

```json
"headroom": {
  "command": "${userHome}/.local/bin/headroom",
  "args": ["mcp", "serve"]
}
```

Ví dụ hoàn chỉnh nếu chỉ cài Headroom:

```json
{
  "mcpServers": {
    "headroom": {
      "command": "${userHome}/.local/bin/headroom",
      "args": ["mcp", "serve"]
    }
  }
}
```

Không chép đè file hiện hữu bằng ví dụ trên. Giữ toàn bộ MCP đã cài như python-checkup, analyzer, semgrep, research MCP, Stitch, fast-anything, shrink-anything, rust-anything, cursor-rules-generator và rulesync. Graphify và MemoryGraph giữ cấu hình project riêng (Bước 11, 29). RTK vẫn ở hooks.json. Không chạy `headroom mcp install` để đăng ký Cursor vì lệnh đó dành cho Claude Code.

Nếu `command -v headroom` trả về vị trí khác, sử dụng executable phù hợp trên máy đó. `${userHome}` là biến của Cursor, không phải biến Bash. Nếu không nội suy được, dùng đường dẫn tuyệt đối thực tế. Không dùng đường dẫn `/home/namduy1012/` cố định khi chuyển máy.

### Bước 31.4. Xác thực cấu hình và kết nối

```bash
python3 -m json.tool "$HOME/.cursor/mcp.json" > /dev/null
python3 -c 'import json, pathlib; print(list(json.loads((pathlib.Path.home()/".cursor/mcp.json").read_text())["mcpServers"]))'
```

Lệnh thứ hai chỉ in tên server, không in key. Reload Cursor → Settings/Customize → MCPs (vị trí có thể đổi theo bản Cursor), bật Headroom và xác nhận Connected. Công cụ dự kiến:

| Tool | Vai trò |
|---|---|
| `headroom_compress` | Nén nội dung theo yêu cầu, lấy kết quả rút gọn và hash nếu có |
| `headroom_retrieve` | Dùng hash để lấy lại nội dung gốc còn lưu, hoặc tra cứu trong dữ liệu gốc |
| `headroom_stats` | Thống kê compression/retrieval; có thể bị ẩn tùy cấu hình |

Tìm tên và schema thực tế qua Cursor thay vì giả định tên đầy đủ. Nếu lỗi Connection closed, kiểm tra launcher, PATH, extra `[mcp]`, log stdio và JSON. Không tự pin MCP SDK từ một tool khác nếu chưa thấy bằng chứng lỗi tương thích. Nếu retrieval báo proxy không chạy, phân biệt hash local với hash proxy, không bật proxy tùy tiện.

**Trạng thái 27/12/2026:** người dùng đã xác nhận cài Headroom và đăng ký MCP xong. Chưa có log `tools/list` và kết quả compress/retrieve độc lập; không ghi nhận số liệu tiết kiệm giả định.

### Bước 31.5. Smoke test không đụng mã nguồn

Gửi Agent Chat:

```text
Use the actual Headroom MCP tools. Create a small synthetic repetitive JSON/log dataset in memory (no project files, secrets or personal data), call headroom_compress, retrieve the original using the returned hash, and compare it to the input. Call headroom_stats if available. Report observed compression and any lost details or errors; do not claim savings without evidence. Do not modify the project or enable a proxy.
```

Ghi nhận token trước/sau do tool báo, các trường bị loại, khả năng khôi phục và overhead. Nếu không có hash hoặc tool không nén nội dung mẫu, ghi nhận đúng thực tế và thử mẫu tổng hợp phù hợp hơn. Không coi bản nén là bản sao chính xác nếu chưa đối chiếu khi cần. Theo tài liệu, MCP-only lưu bản gốc local trong CompressionStore với TTL khoảng một giờ; hash có thể hết hạn hoặc mất sau restart. Không dùng làm bộ nhớ lâu dài hay cơ chế backup. Không nén secrets, dữ liệu cá nhân, log chứa credentials hoặc kết quả cần giữ nguyên độ chính xác.

### Bước 31.6. Khi nào nên sử dụng?

- Dùng khi output thực sự dài, lặp lại, cần giữ bản tóm lược để làm bước tiếp theo; không nén lại một output RTK đã rút gọn nếu không có bằng chứng lợi ích.
- Nếu toàn bộ payload đã vào context của Cursor trước khi gọi MCP, không thể thu hồi token đã tiêu thụ; đưa payload lớn vào tool lại có thể còn tốn thêm token. Chỉ sử dụng khi thực sự có lợi ở các bước tiếp theo hoặc có cơ chế truyền dữ liệu phù hợp đã được xác minh.
- Thống kê Headroom là thống kê của công cụ, không đồng nghĩa tiết kiệm ròng của Cursor. Không cộng trực tiếp tỷ lệ RTK và Headroom. Không ép dùng Headroom trên mọi command, mọi phản hồi MCP hay mọi phiên chat.
- Khi nâng phiên bản, xem `uv tool list` và `uv tool upgrade headroom-ai` nếu muốn; kiểm tra lại tools và smoke test. Gỡ bằng cách bỏ riêng mục headroom trong đúng MCP config, reload Cursor rồi `uv tool uninstall headroom-ai`. Không xóa hàng loạt cache/bộ nhớ của công cụ khác.

### Bước 31.7. Lưu ý về cấu hình generic khi chuyển máy

Dùng `${userHome}/.local/bin/...` cho executable UV nằm đúng vị trí đó, `${workspaceFolder}/...` cho dữ liệu riêng project và `${env:PATH}` khi cần nối PATH trong MCP config. Với các package NVM, phải kiểm tra vị trí Node và package thực tế như Phụ lục A; không giả định máy mới cũng dùng Node v24.22.1. Với Google Stitch, nếu chọn header `"X-Goog-Api-Key": "${env:STITCH_API_KEY}"` thì process Cursor phải thực sự có biến đó. Nếu chưa có, chọn cách cấu hình key riêng đã thành công ở Bước 17 hoặc thiết lập biến môi trường đúng host. Không ghi giá trị thật trong tài liệu, Git, memory hay log. Thay key đã từng chia sẻ trong chat/cấu hình không an toàn. Không đổi các server đang hoạt động chỉ để đồng nhất hình thức.

## Bước 32. Quy trình phối hợp Graphify + MemoryGraph + RTK + Headroom (tùy chọn theo dự án)

Không có yêu cầu cả bốn phải chạy tự động trên mỗi lượt. Mục tiêu là dùng đúng công cụ tại đúng nơi, không tạo thêm hệ thống điều phối nếu dự án không cần.

| Công cụ | Nhiệm vụ chính | Vị trí | Khi cần gọi |
|---|---|---|---|
| Graphify | Hiểu dependency và cấu trúc codebase hiện tại | Project MCP, graphify-out/ | Điều tra kiến trúc, xác định phạm vi liên quan |
| MemoryGraph | Lưu tri thức/decision đã được xác minh giữa các phiên | Project MCP, SQLite riêng `.cursor/memory.db` | Truy xuất tri thức có liên quan; chỉ lưu khi được phép |
| RTK | Rút gọn output Shell | Global `~/.cursor/hooks.json` | Tự xử lý command phù hợp qua hook |
| Headroom | Nén context dài theo yêu cầu, truy xuất bản gốc còn lưu | Global `~/.cursor/mcp.json` | Chỉ khi có lợi ích đo được; không nén hai lần |

### Bước 32.1. Phạm vi cấu hình và kiểm tra có điều kiện

- Cursor dùng file `hooks.json` (global `~/.cursor/hooks.json`, project `.cursor/hooks.json`). Nếu cần script riêng, Agent có thể đề xuất vị trí theo chuẩn project; không tự tạo thêm file `.cursor/hook` hoặc hook trùng. RTK global hook đã hoạt động thì ưu tiên giữ nguyên.
- Dùng project rules (`.cursor/rules/`) để hướng dẫn Agent chọn MCP theo task. Việc tạo hook mới phải dựa trên event/schema của bản Cursor hiện tại và phải có lý do rõ ràng. Hook không mặc nhiên gọi được MCP; không mô phỏng bridge hoặc tự dựng proxy nếu không có hỗ trợ xác minh được.
- Khi bắt đầu task, chỉ truy xuất memory liên quan nếu được phép; kiểm tra độ mới, đối chiếu Graphify với source thực tế. Graph không phải bằng chứng duy nhất cho dynamic imports, logic runtime hoặc state. Không sao chép toàn bộ graph vào database memory; chỉ lưu kết luận ngắn, nguồn/file và phiên bản nếu cần, tránh ký ức trùng hoặc lỗi thời.
- Khi chạy shell, RTK xử lý output phù hợp. Khi có payload lớn khác, cân nhắc Headroom. Nếu cần thông tin đầy đủ, truy xuất raw output hoặc hash còn hiệu lực. Không dùng hash ngắn hạn làm tham chiếu duy nhất trong MemoryGraph.
- Giữ `.graphifyignore`, `.gitignore`, quy tắc loại trừ và quyền truy cập đã có. Bảo vệ `.env`, secrets, `Reference-System/`, `Reference-System-md/`, `Docs/ACE_API__Gold_/`, `.cursor/mcp-tools/`, `.venv`, dữ liệu và artifacts nhạy cảm. Không gửi chúng qua MCP, nén hoặc đưa vào knowledge graph. Không coi ignore/rules là sandbox.
- Nếu đang chạy audit chỉ đọc ở Bước 9–10, **không rebuild graph, ghi memory, sửa hook/rule hay ghi bất kỳ file nào trong project gốc**; chỉ dùng graph/memory đã có nếu phạm vi được phép. Việc cài đặt và cấu hình là một task riêng có approval.

### Bước 32.2. Prompt ngắn cho Cursor Agent (đánh giá trước, có quyền từ chối)

```text
Evaluate whether Graphify, MemoryGraph, RTK and Headroom should cooperate in this project using supported Cursor Hooks (.cursor/hooks.json) and Project Rules. Graphify handles codebase structure; MemoryGraph handles verified long-term project knowledge; RTK handles Shell output; Headroom handles selective context compression and retrieval.

Inspect the existing project and tool configuration first. Verify compatibility, project isolation, permissions, overhead and actual benefits. You may reject, simplify or partially adopt this integration if it is unnecessary, redundant, unsupported or harmful; explain why. Do not implement blindly. Preserve existing global RTK hooks, MCP configuration, exclusions and secret boundaries. Avoid duplicate hooks, recursive calls, duplicate memory, double compression and loss of critical evidence. No application code changes. Propose a minimal plan, ask approval before changing hooks/rules, then test actual behavior if approved. Report evidence, trade-offs and decisions in Vietnamese.
```

### Bước 32.3. Kiểm tra chấp nhận nếu Agent đề xuất triển khai

1. Kiểm tra scope global/project, schema tool/event đúng, các cấu hình cũ còn nguyên và không có hook trùng.
2. Dùng truy vấn Graphify và MemoryGraph được phép để chứng minh vai trò riêng; không tự ghi dữ liệu trong audit.
3. Chạy lệnh Shell nhỏ, kiểm tra `rtk gain`; chỉ thử Headroom bằng dữ liệu giả, kiểm tra retrieve và overhead nếu được phép.
4. Kết quả raw/chứng cứ quan trọng còn truy xuất được. Project không đổi mã nguồn, test, dependency hay lockfile. Nếu không đạt, hoàn nguyên đúng phần config mới theo bản sao lưu hoặc bỏ tích hợp.

Đây chỉ là workflow và prompt đề xuất; chưa có xác nhận đã triển khai hoặc đo lường tích hợp bốn công cụ trên project người dùng. Agent có thể kết luận giữ cấu hình hiện tại hoặc chỉ sử dụng một phần là tốt hơn.

## Phụ lục A. Fast-anything MCP — cài đặt, khắc phục lỗi NVM/PATH và kiểm chứng

**Phạm vi:** tùy chọn, ngoài quy trình audit chỉ đọc ở Bước 9–10. Cài executable bằng npm trong môi trường Node.js của user; đăng ký MCP global (khuyến nghị) hoặc theo từng project, không đăng ký cả hai.

- Repository: <https://github.com/EL4CTEO/fast-anything>
- npm: <https://www.npmjs.com/package/@el4cteo/fast-anything>
- NVM: <https://github.com/nvm-sh/nvm>
- MCP Inspector: <https://github.com/modelcontextprotocol/inspector>
- Rust toolchain: <https://rustup.rs/>

Fast-anything đo hiệu năng để tìm các hàm chậm, hỗ trợ Agent chuyển những hàm phù hợp sang Rust, chạy kiểm chứng và benchmark trước khi kích hoạt. Không phải công cụ tự động triển khai mọi kỹ thuật cache, đa luồng hay giới hạn CPU/RAM. Những kỹ thuật đó cần được đánh giá và triển khai riêng.

**Bằng chứng từ máy cũ:** `realpath "$(which fast-anything)"` trả về `/home/namduy1012/.nvm/versions/node/v24.22.1/lib/node_modules/@el4cteo/fast-anything/bin/fast-anything.js`. Cursor hiển thị cấu hình User và Local — Connected nhưng người dùng chưa thấy danh sách tools. Chưa có kết quả `tools/list` hoặc xác nhận Cursor nhận đủ tool sau khi đổi đường dẫn. NVM/PATH là giả thuyết cần kiểm tra, không phải nguyên nhân đã được xác minh. Phiên bản Fast-anything thực tế trên máy đó chưa được ghi nhận bằng `--version`.

### A.1. Chuẩn bị máy Ubuntu mới (chỉ làm phần còn thiếu)

Mở Terminal Bash, chạy:

```bash
uname -m
command -v git curl python3 file
node --version
npm --version
command -v nvm
```

Nếu thiếu các tiện ích hệ thống:

```bash
sudo apt update
sudo apt install -y git curl ca-certificates python3 file
```

Nếu Node.js/npm hiện có đã tương thích với package và Inspector, không cần đổi. Nếu chưa có Node hoặc muốn dùng NVM như máy cũ, cài NVM theo hướng dẫn chính thức (ví dụ phiên bản 0.41.0 được nêu trong README khi rà soát):

```bash
NVM_INSTALLER="$(mktemp)"
curl -fL https://raw.githubusercontent.com/nvm-sh/nvm/v0.41.0/install.sh -o "$NVM_INSTALLER"
```

Đọc script trước khi thực thi (`less "$NVM_INSTALLER"`, nhấn `q` để thoát). Nếu tin cậy nguồn và tải thành công:

```bash
bash "$NVM_INSTALLER"
rm -f "$NVM_INSTALLER"
```

Mở terminal mới, hoặc nạp NVM thủ công:

```bash
export NVM_DIR="${NVM_DIR:-$([ -z "${XDG_CONFIG_HOME:-}" ] && printf %s "$HOME/.nvm" || printf %s "$XDG_CONFIG_HOME/nvm")}"
[ -s "$NVM_DIR/nvm.sh" ] && . "$NVM_DIR/nvm.sh"
command -v nvm
```

Nếu `command -v nvm` không in `nvm`, dừng và kiểm tra vị trí script / shell profile (`~/.bashrc` hoặc `~/.zshrc`). NVM là shell function nên không dùng `which nvm` để xác minh.

Cài Node dòng 24, dùng phiên bản vá mới nhất trong dòng này:

```bash
nvm install 24
nvm use 24
node --version
npm --version
npx --version
npm prefix -g
```

Nếu muốn tái lập chính xác môi trường Node đã ghi nhận, dùng `nvm install 24.22.1` và `nvm use 24.22.1` thay cho hai lệnh đầu (kiểm tra bản vá bảo mật trước khi chọn phiên bản cũ). Có thể đặt `nvm alias default 24` nếu muốn terminal mới mặc định dùng Node 24. Không dùng `sudo npm install -g` với NVM; mỗi phiên bản Node có tập package global riêng.

### A.2. Cài Fast-anything bằng npm

Kiểm tra metadata trước khi cài:

```bash
npm view @el4cteo/fast-anything version engines bin
```

Nếu package tồn tại và runtime đáp ứng yêu cầu:

```bash
npm install -g @el4cteo/fast-anything
fast-anything --version
fast-anything --help
npm list -g @el4cteo/fast-anything --depth=0
```

Nếu muốn cố định phiên bản: chạy `npm view @el4cteo/fast-anything versions --json`, chọn phiên bản đã kiểm chứng rồi dùng `npm install -g @el4cteo/fast-anything@VERSION` (thay `VERSION` bằng số thật). Không suy ra version từ phiên bản Node hoặc số tool.

Nếu đã cài, chỉ kiểm tra trước; không cần cài lại. Cách Cargo (`cargo install fast-anything`) là lựa chọn thay thế theo upstream, không bắt buộc. Hướng dẫn phía dưới tập trung vào bản npm có launcher JavaScript; nếu cài bản binary Cargo, dùng đường dẫn binary trực tiếp, không truyền binary đó cho Node.

### A.3. Kiểm tra runtime và Rust (chưa chạy workload)

```bash
fast-anything doctor
fast-anything scan --help
```

Theo README, profiling chỉ cần runtime của chương trình cần đo (Python 3.10+ đối với Python); chuyển và build hàm Rust cần Rust toolchain. Không cần cài Rust chỉ để nhận danh sách tool MCP.

Khi thực sự cần build Rust, kiểm tra:

```bash
rustc --version
cargo --version
cc --version
```

Nếu chưa có, cài compiler/linker và Rust theo <https://rustup.rs/>:

```bash
sudo apt install -y build-essential
RUST_INSTALLER="$(mktemp)"
curl --proto '=https' --tlsv1.2 -fLsS https://sh.rustup.rs -o "$RUST_INSTALLER"
```

Đọc script trước (`less "$RUST_INSTALLER"`). Nếu đồng ý, chạy:

```bash
sh "$RUST_INSTALLER"
rm -f "$RUST_INSTALLER"
[ -f "$HOME/.cargo/env" ] && . "$HOME/.cargo/env"
rustc --version
cargo --version
fast-anything doctor
```

Nếu thiếu runtime của ngôn ngữ không sử dụng, không cài hàng loạt chỉ để xoá mọi warning. Dùng môi trường Python/UV của project thật cho workload sau này.

### A.4. Tìm đường dẫn đúng trên máy hiện tại (bước quan trọng nhất)

Trong terminal đã kích hoạt đúng Node:

```bash
command -v node
command -v fast-anything
which fast-anything
realpath "$(which fast-anything)"
node -p 'process.execPath'
npm root -g
```

Đường dẫn trên máy cũ chỉ là ví dụ; không sao chép username, thư mục `.nvm` hay phiên bản Node sang máy mới. Nếu không tìm thấy lệnh, kiểm tra `nvm current`, `npm list -g --depth=0` và cài vào đúng phiên bản Node đang dùng.

Lấy hai đường dẫn tuyệt đối, kiểm tra file và thử chạy bằng đúng Node (Bash):

```bash
NODE_BIN="$(node -p 'process.execPath')"
FAST_BIN="$(command -v fast-anything)"
FAST_JS="$(realpath "$FAST_BIN")"
printf 'NODE_BIN=%s\nFAST_JS=%s\n' "$NODE_BIN" "$FAST_JS"
ls -l "$NODE_BIN" "$FAST_JS"
file "$FAST_JS"
```

Chỉ tiếp tục với mẫu launcher JavaScript nếu kết quả đúng là file `.js` của package npm. Nếu không, xem `npm view ... bin` và xác định launcher thực tế. Không thực thi đường dẫn trống hoặc file không rõ nguồn.

```bash
"$NODE_BIN" "$FAST_JS" --version
"$NODE_BIN" "$FAST_JS" mcp
```

Nếu lệnh thứ hai đứng chờ, nhấn Ctrl+C. Đây chỉ là kiểm tra server không thoát ngay, chưa phải MCP handshake. Nếu có lỗi, sửa lỗi đó trước khi cấu hình Cursor.

### A.5. Đăng ký MCP vào Cursor (global hoặc local)

**Chọn đúng một phạm vi:**

| Phạm vi | File cấu hình | Khi dùng |
|---|---|---|
| Global (khuyến nghị) | `~/.cursor/mcp.json` | Dùng cho nhiều project |
| Project | `<project>/.cursor/mcp.json` | Chỉ dùng trong project đang mở |

Mở Terminal ở thư mục gốc project nếu chọn local. Ví dụ global:

```bash
CFG="$HOME/.cursor/mcp.json"
```

Hoặc chọn local thay thế (không chạy cả hai):

```bash
pwd
CFG="$PWD/.cursor/mcp.json"
```

Sao lưu file hiện có bằng tên riêng theo thời điểm, giữ quyền truy cập hạn chế vì file có thể chứa secret:

```bash
umask 077
mkdir -p "$(dirname "$CFG")"
if [ -f "$CFG" ]; then
  cp -- "$CFG" "$CFG.bak.$(date +%Y%m%d-%H%M%S-%N)"
else
  printf '%s\n' '{"mcpServers":{}}' > "$CFG"
fi
python3 -m json.tool "$CFG" > /dev/null
cursor "$CFG"
```

Nếu chỉ có một MCP và PATH hệ thống đã ổn, cấu hình tối giản của upstream là `"command": "fast-anything", "args": ["mcp"]`. Tuy nhiên với NVM, Cursor mở từ biểu tượng desktop có thể không nạp shell profile. Vì vậy khuyến nghị dùng **Node và launcher JavaScript tuyệt đối**, ngay từ lần đầu nếu dùng NVM.

Ví dụ đầy đủ cho file mới (hai đường dẫn `/home/YOUR_USER/...` chỉ minh hoạ, **phải thay** bằng kết quả A.4):

```json
{
  "mcpServers": {
"fast-anything": {
      "command": "/home/YOUR_USER/.nvm/versions/node/v24.22.1/bin/node",
      "args": [
        "/home/YOUR_USER/.nvm/versions/node/v24.22.1/lib/node_modules/@el4cteo/fast-anything/bin/fast-anything.js",
        "mcp"
      ],
      "env": {
        "PATH": "/home/YOUR_USER/.nvm/versions/node/v24.22.1/bin:/home/YOUR_USER/.local/bin:/home/YOUR_USER/.cargo/bin:/usr/local/bin:/usr/bin:/bin"
      }
    }
  }
}
```

Nếu file đã có MemoryGraph, Stitch hoặc MCP khác, **chỉ thêm hoặc thay mục `fast-anything` bên trong `mcpServers`**, giữ nguyên các mục còn lại. PATH trên đây có chủ đích không phụ thuộc `${env:PATH}` để tránh lỗi nội suy; thêm thư mục runtime cần thiết nếu project dùng công cụ ở vị trí khác. Không ghi nguyên PATH từ một terminal đang kích hoạt `.venv`/Conda nếu muốn cấu hình global.

**Cách tránh gõ sai đường dẫn khi chuyển máy:** chạy đoạn sau tại terminal đã kích hoạt Node đúng phiên bản. Đoạn này chỉ in JSON cho mục Fast-anything, không sửa bất kỳ file nào và không đọc/hiển thị secret của các server khác.

```bash
NODE_BIN="$(node -p 'process.execPath')"
FAST_JS="$(realpath "$(command -v fast-anything)")"
python3 - "$NODE_BIN" "$FAST_JS" <<'PY'
import json, os, pathlib, sys
node, launcher = map(pathlib.Path, sys.argv[1:])
if not node.is_absolute() or not node.is_file() or not os.access(node, os.X_OK):
    raise SystemExit('Invalid Node executable; stop.')
if not launcher.is_absolute() or not launcher.is_file() or launcher.suffix != '.js':
    raise SystemExit('Invalid npm JS launcher; stop and inspect the installation.')
paths = [str(node.parent), str(pathlib.Path.home()/'.local/bin'),
         str(pathlib.Path.home()/'.cargo/bin'), '/usr/local/bin', '/usr/bin', '/bin']
print(json.dumps({'fast-anything': {
    'command': str(node), 'args': [str(launcher), 'mcp'],
    'env': {'PATH': ':'.join(dict.fromkeys(paths))}
}}, indent=2))
PY
```

Sao chép cặp key/value `fast-anything` (bỏ cặp ngoặc bao ngoài của đoạn in nếu ghép vào `mcpServers` đã tồn tại). Thêm dấu phẩy giữa các server, không đặt dấu phẩy sau mục cuối. Lưu Nano bằng Ctrl+O → Enter → Ctrl+X.

### A.6. Xác minh JSON và đường dẫn sau khi lưu

Trong cùng terminal có biến `CFG` (nếu mở terminal mới, đặt lại như A.5):

```bash
python3 -m json.tool "$CFG" > /dev/null
python3 - "$CFG" <<'PY'
import json, pathlib, os, sys

def unique_pairs(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f'Duplicate JSON key: {key}')
        obj[key] = value
    return obj

cfg = pathlib.Path(sys.argv[1])
servers = json.loads(cfg.read_text(), object_pairs_hook=unique_pairs)['mcpServers']
entry = servers['fast-anything']
assert pathlib.Path(entry['command']).is_absolute(), 'Node path must be absolute'
assert os.access(entry['command'], os.X_OK), 'Node is not executable'
assert len(entry['args']) == 2 and entry['args'][1] == 'mcp', 'Invalid MCP args'
assert pathlib.Path(entry['args'][0]).is_file(), 'Launcher missing'
print('Fast-anything configuration: OK')
print('MCP server names:', ', '.join(servers))
PY
```

Kiểm tra này dùng mẫu Node tuyệt đối ở A.5; nếu dùng binary trực tiếp thì không áp dụng script assert này. Đừng in toàn bộ `mcp.json` để tránh lộ Google Stitch API key. Không ghi đè backup trước khi xác nhận cấu hình mới hoạt động.

### A.7. Kiểm tra MCP protocol bằng Inspector (không chạy tối ưu)

MCP stdio cần client gửi `initialize` và sau đó `tools/list`; việc CLI đứng chờ hoặc báo Connected không chứng minh bước này thành công. Inspector là client kiểm thử, không cần đăng ký làm MCP trong Cursor. Kiểm tra yêu cầu Node của phiên bản Inspector:

```bash
npm view @modelcontextprotocol/inspector version engines
```

Thử cấu hình vừa lưu từ chính file đó, nếu Inspector hỗ trợ `--config` và `--server` theo tài liệu phiên bản đang cài:

```bash
npx -y @modelcontextprotocol/inspector --cli \
  --config "$CFG" --server fast-anything --method tools/list
```

Nếu CLI báo tùy chọn không hỗ trợ hoặc vướng nội suy ở các cấu hình khác, dùng command trực tiếp (đặt lại `NODE_BIN`, `FAST_JS` từ A.4 nếu terminal mới):

```bash
npx -y @modelcontextprotocol/inspector --cli \
  "$NODE_BIN" "$FAST_JS" mcp --method tools/list
```

Đây là cú pháp CLI `tools/list` được tài liệu Inspector hỗ trợ. Lệnh `npx` có thể tải package; chỉ chạy từ npm registry tin cậy và có thể ghim version sau khi kiểm tra. Lệnh không gọi `fast_scan`, `fast_port` hay bất kỳ thao tác tối ưu nào. Không gửi log chưa che secret ra ngoài.

Kỳ vọng theo README: danh sách chứa tám tool sau (phiên bản mới có thể thay đổi):

| Tool | Mục đích |
|---|---|
| `fast_scan` | Profile workload, tìm hàm chậm |
| `fast_port` | Chuẩn bị port, ghi dữ liệu đầu vào và tạo khung Rust |
| `fast_verify` | Build và đối chiếu kết quả của port với hàm gốc |
| `fast_enable` | Kích hoạt port |
| `fast_disable` | Tắt port |
| `fast_bench` | Đo hiệu năng |
| `fast_report` | Báo cáo |
| `fast_status` | Kiểm tra trạng thái |

**Tiêu chí đạt:** Inspector trả `tools` có tên và schema thực tế. Không coi ví dụ trên là output đã chạy. Nếu dùng `--config`, đây là kiểm tra gần cấu hình Cursor hơn; nếu chỉ command trực tiếp thành công thì vẫn cần kiểm tra môi trường Cursor và các biến `env` riêng.

### A.8. Reload Cursor và xử lý lỗi không thấy tools

1. Mở Cursor đúng project nếu dùng local. Settings → Tools & MCP (hoặc Customize → MCP tuỳ phiên bản).
2. Bật `fast-anything`, bấm Reload trong cửa sổ MCP nếu có; sau đó Ctrl+Shift+P → `Developer: Reload Window`. Nếu vẫn lỗi, đóng hoàn toàn Cursor và mở lại.
3. Quay lại danh sách MCP, mở server để xem tools; cửa sổ Configure chỉ cho biết nguồn User/Project và môi trường, không phải danh sách tools. Xác nhận số tool và tên so với Inspector.
4. Mở Output (Ctrl+Shift+U), chọn log MCP/fast-anything nếu có; ghi lại lỗi thực tế, không gửi API key. Kiểm tra không có hai khai báo trùng global/project.
5. Trong Agent Mode yêu cầu gọi `fast_status` nếu schema thật và phạm vi an toàn cho phép; kiểm tra tool call thực tế. Chỉ sau bước này mới coi kết nối và một thao tác MCP đã được kiểm thử. Không chạy profiling để chứng minh kết nối.

| Triệu chứng | Red-team: kiểm tra / xử lý |
|---|---|
| Connected nhưng không thấy tools | Đóng Configure, kiểm tra danh sách tool và chạy A.7. Connected không chứng minh discovery thành công. |
| `spawn ... ENOENT` / `command not found` | Kiểm tra `command -v`, `realpath`, `ls -l` và Node tuyệt đối ở A.4–A.6. |
| `/usr/bin/env: node: No such file or directory` | Launcher cần Node nhưng PATH của Cursor không có NVM; dùng `command` là Node tuyệt đối. |
| `Cannot find module` / launcher missing | Kiểm tra `npm root -g`, `nvm current`; NVM đổi version có thể làm đường dẫn cũ mất. |
| `EACCES` | Kiểm tra quyền executable/owner; không dùng sudo để sửa bừa môi trường NVM. |
| `Connection closed`, timeout hoặc JSON-RPC parse error | Thử A.4 và A.7; đọc stderr. Không chèn `echo`/log vào stdout của MCP; stdout dành cho protocol. |
| Inspector có tools, Cursor không có | Kiểm tra cấu hình đúng phạm vi, Node/PATH, MCP bị disabled, log và reload. Không kết luận package hỏng. |
| Inspector cũng không có tools | Xác minh đúng package/version, lệnh `mcp`, lỗi handshake. Chưa đạt; không cho Agent chạy tối ưu. |
| `cargo` hoặc `uv` không tìm thấy khi chạy tool | Kiểm tra PATH được truyền cho MCP và runtime của project. Không liên quan trực tiếp đến discovery nếu server đã trả tools. |
| Sau nâng Node, MCP mất kết nối | Chọn Node đúng, cài package trong phiên bản Node mới nếu cần, chạy lại A.4–A.8. |

### A.9. Sử dụng an toàn sau khi cài (không bắt buộc)

Không giả định `main.py` tồn tại. Chọn một workload xác định, không kết nối production, không đặt lệnh giao dịch, không gửi credentials. Chạy trong bản sao cô lập như Bước 9; profiling thực sự thực thi code và có thể tạo artifacts. Nếu chỉ muốn xem hướng dẫn: `fast-anything scan --help`. README hiện có tuỳ chọn `--explain` để xem thiết lập mà không chạy workload; xác nhận lại bằng `--help` trước khi dùng.

Ví dụ chỉ khi `main.py` là entry point thật và workload đã cô lập, dependencies đã có:

```bash
fast-anything scan -- uv run --locked --no-sync python main.py
```

Nếu dùng `uv` wrapper gây lỗi nhận diện runtime, xem `scan --help` và thử interpreter tuyệt đối của môi trường đã đồng bộ (ví dụ `uv run --locked --no-sync python -c 'import sys; print(sys.executable)'` để xác định); không chuyển sang Python hệ thống tuỳ tiện.

Prompt Agent (chỉ lập kế hoạch trước khi được duyệt):

```text
Use fast-anything MCP to identify measured performance bottlenecks in the main project, excluding Reference-System/, third-party MCP implementations, caches and virtual environments. Discover actual tool schemas first. Run profiling and tests only in an isolated copy without secrets or production access; skip and disclose if isolation is impossible. Establish a reproducible baseline. Evaluate vectorization, algorithmic complexity, caching with correct invalidation, batching, I/O concurrency, CPU multiprocessing and Rust only for justified hot paths. Default target budgets: up to 70% of logical CPUs, reserve two where feasible, and up to 60% total RAM while preserving current available memory; configure real worker/BLAS limits, avoid nested parallelism and oversubscription. These are targets, not guaranteed OS limits. Preserve numerical results, reproducibility, chronological data boundaries and test coverage. Report measured evidence, proposed file/function changes, resource limits, expected benefits, risks and verification plan. Do not modify the original project, port, build, enable, disable, or write reports into it before explicit approval. STOP after the plan. After approval, checkpoint Git, implement incrementally, verify equivalence, benchmark under equal resource conditions and roll back failed changes. Never fabricate results.
```

Theo upstream, `FAST_ANYTHING_DISABLE=1` cho phép chạy phiên bản gốc; kiểm tra phiên bản đang dùng. Không coi đó là rollback toàn bộ source code. `verify`/`bench` không chứng minh tương đương cho mọi input; cần thêm regression và kiểm thử độc lập.

### A.10. Cập nhật, gỡ cài đặt và chuyển máy

Trước khi update, ghi lại version, đường dẫn, schema tools và sao lưu config như A.5. Cập nhật có chủ đích trong đúng phiên bản Node:

```bash
npm view @el4cteo/fast-anything version
npm update -g @el4cteo/fast-anything
fast-anything --version
```

Chạy lại A.4–A.8. Nếu lỗi sau update, có thể cài lại phiên bản cũ đã ghi nhận bằng `npm install -g @el4cteo/fast-anything@VERSION` (thay số thật); không mặc định phiên bản cũ an toàn. Nếu cần khôi phục config, kiểm tra backup trước, chỉ phục hồi mục Fast-anything nếu các mục khác đã thay đổi.

Gỡ: tắt server trong Cursor, sao lưu rồi xóa riêng key `fast-anything` trong file cấu hình đã chọn, xác minh JSON, Reload Window, sau đó:

```bash
npm uninstall -g @el4cteo/fast-anything
```

Nếu cài bằng Cargo, dùng `cargo uninstall fast-anything` thay cho npm. Gỡ CLI không tự hoàn tác các port từng kích hoạt; kiểm tra/hoàn tác các thay đổi đã duyệt riêng trước khi gỡ. Không xóa `.cursor/`, NVM hoặc các MCP khác.

Khi sang máy khác, thực hiện A.1–A.8 từ đầu; không copy `node_modules`, đường dẫn `/home/...` hoặc toàn bộ `mcp.json` có secret. Ghi lại version Node/npm/Fast-anything/Inspector, scope, kết quả `tools/list` và kiểm thử Cursor mới. Chưa có bằng chứng tất cả các bước chạy thành công trên máy Ubuntu sạch trong phiên chỉnh tài liệu này.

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

## Phụ lục C. Checklist chuyển sang máy Ubuntu khác và kết quả Red Team V4–V8

### C.1. Trình tự tái lập môi trường

Đây là thứ tự đề xuất cho máy mới, không phải yêu cầu cài tất cả MCP nếu không cần. Bản cài global và bản đăng ký MCP global là hai việc khác nhau. Luôn dùng user thường cho npm/UV; chỉ dùng sudo cho dependency hệ thống cần thiết.

| Thứ tự | Việc cần làm | Kiểm tra trước khi sang bước tiếp |
|---|---|---|
| 1 | Cài Cursor, Git, curl, Python hệ thống; mở đúng project | `pwd`, `git --version`, `python3 --version`, phiên bản Cursor |
| 2 | UV (Bước 2), Node/npm/NVM (A.1) | `uv --version`, `node --version`, `npm --version`, `command -v node` |
| 3 | Global Python MCP (Bước 3–6), research MCP (12–14, 16) nếu cần | Executable đúng, config hợp lệ, handshake và tool discovery từng server |
| 4 | Đồng bộ project với manifest/lockfile hiện có; chỉ cài dev tools thiếu (Bước 7–8) | `uv sync --locked` trong giai đoạn setup, sau đó kiểm tra phiên bản dev tool |
| 5 | MemoryGraph (Bước 11) | Database mới riêng project hoặc backup được phục hồi có chủ đích; không dùng chung DB giữa các project |
| 6 | Scientific Skills (15), Stitch (17) nếu cần | Đọc skill, xác thực Stitch bằng secret riêng, smoke test chỉ đọc |
| 7 | Fast-anything (A), shrink-anything (18), rust-anything (19) nếu cần | Runtime đúng, Inspector/handshake và tools; Rust-anything chạy setup --agent cursor + doctor sau nâng version (19.9); chưa chạy tối ưu |
| 8 | Handbook local (20), Cursor Rules Generator (21), Rulesync (22) | Build/audit sạch theo điều kiện, kiểm tra đường dẫn và tools, chưa sinh/đồng bộ rule |
| 9 | PySCN (25) nếu cần audit kiến trúc | UV tool, executable, tools/list, config scope và smoke test trên phạm vi được phép |
| 10 | MCP Architect (26) và Rope MCP (27) | Architect: Python 3.12 + mcp<2, import OK; Rope: môi trường độc lập, schema và quyền ghi được kiểm tra; local registration |
| 11 | Graphify (29) nếu cần Knowledge Graph codebase | Exclude dữ liệu nhạy cảm, graph JSON hợp lệ, project MCP và truy vấn thật |
| 12 | RTK (30) nếu muốn giảm output Shell | Dry-run đúng hook Cursor, kiểm tra telemetry, reload, Agent chạy lệnh thường và đo rtk gain |
| 13 | Headroom (31) nếu cần nén context | UV tool, global MCP, tools/list, thử compress/retrieve bằng dữ liệu giả |
| 14 | Đánh giá phối hợp bốn công cụ (32), kiểm tra tổng hợp (24), scope global/local và rules (23), structural audit (28) | Không bắt buộc hook mới; không trùng server, không lộ secrets, không thay đổi rules/source ngoài kế hoạch |

Với mọi MCP stdio, ghi nhận bốn mức riêng biệt: (1) executable chạy được, (2) MCP initialize/tools/list thành công, (3) Cursor hiển thị tool thật, (4) một thao tác chỉ đọc đã được gọi thành công. Không dùng trạng thái Connected thay cho các mức còn lại.

Các thông tin cần lưu ở nơi an toàn để tái lập: Ubuntu/CPU architecture, phiên bản Cursor, Node/npm/NVM, UV/Python, package version hoặc Git commit, package-lock/uv.lock, patch local Handbook, cấu hình MCP đã loại secret, phạm vi global/project, danh sách tool thật và log lỗi đã che secret. `node_modules`, `.venv`, database chứa ký ức và API key không phải file cấu hình di động; không copy máy móc. Với MemoryGraph, nếu cần chuyển dữ liệu, đóng server trước và backup SQLite nhất quán; không sao chép riêng file DB đang ghi WAL.

Có thể lấy danh sách package đang cài mà không in toàn bộ môi trường hoặc API key:

```bash
uv tool list
npm list -g --depth=0
node -p 'process.execPath'
```

Trong project đã đồng bộ:

```bash
uv run --locked --no-sync python --version
```

Nếu có bất kỳ MCP npm nào không khởi động khi mở Cursor từ desktop, dùng chẩn đoán A.4–A.8. Chọn mẫu launcher tương ứng: JavaScript chạy với Node tuyệt đối, binary native chạy trực tiếp; không áp dụng cùng một JSON cho tất cả. Cấu hình có `${workspaceFolder}` và `${userHome}` vẫn cần kiểm tra khả năng nội suy trong bản Cursor thực tế.

### C.2. Red Team — phát hiện và biện pháp sửa

Phạm vi: rà soát tĩnh toàn bộ tài liệu, tập trung xác minh bên ngoài vào Fast-anything, NVM, Inspector và phần cài/di chuyển liên quan. Không phải kiểm định bảo mật toàn bộ các package MCP hoặc kiểm thử cài đặt end-to-end trên Ubuntu sạch.

| Mức độ | Vấn đề phát hiện | Điều chỉnh V4 |
|---|---|---|
| Cao | Cấu hình Fast-anything chỉ gọi tên lệnh, có thể không nhận NVM PATH | A.4–A.6: xác định Node và launcher tuyệt đối, tạo mẫu theo máy hiện tại |
| Cao | Connected hoặc process đứng chờ bị hiểu nhầm là tools đã hoạt động | A.7–A.8: handshake, `tools/list`, log và gọi tool thật |
| Cao | JSON hợp lệ nhưng trùng key, hoặc ghi đè cấu hình hiện có | Backup theo thời điểm, giữ nguyên server khác, kiểm tra duplicate key tại A.6 |
| Cao | Lệnh in toàn bộ `mcp.json` có thể lộ secret Stitch | Chuyển các kiểm tra cú pháp sang `> /dev/null`; chỉ liệt kê tên server |
| Cao | Handbook Bước 20.2 → 20.3 có thể `cd` sai do đường dẫn tương đối | Dùng `HANDBOOK_ROOT`, chỉ rõ thư mục hiện tại |
| Cao | Bản vá Handbook chưa có lệnh đầy đủ; lockfile có thể không được bảo toàn | Bước 20.4, 20.11: audit, backup, ghim SDK có điều kiện, build, kiểm tra lại, giữ lockfile |
| Cao | Sao chép toàn bộ Handbook skills có thể ghi đè skill của user hoặc gặp symlink | Bước 20.8: chỉ copy skill chưa tồn tại, bỏ qua cả symlink |
| Cao | Mermaid sinh rule trước cổng duyệt, mâu thuẫn quy trình | Bước 23: đặt approval trước generate/import/merge; duyệt diff trước generate thật |
| Trung bình | `npx` không luôn tải mới; 3.4.0 không phải phiên bản Rules Generator đã chạy | Sửa cách mô tả cache và phân biệt 3.3.0 đã ghi nhận với 3.4.0 trên registry |
| Trung bình | Nhầm yêu cầu Rust khi cài CLI với khi build port | Bước 19 và A.3: phân biệt runtime cài/scan và toolchain biên dịch |
| Trung bình | Test Google Stitch tạo project/screen dù chỉ cần kiểm tra kết nối | Bước 17.4: list-only, mọi test ghi cloud cần duyệt |
| Trung bình | `.gitignore` cả thư mục clone không tương thích quy trình submodule; có thể mất patch khi xóa | Bước 20.10–20.12: chọn một cách quản lý, giữ cả manifest/lockfile, xóa có kiểm tra |
| Trung bình | Đường dẫn và phiên bản trên máy cũ bị nhầm thành cấu hình dùng chung | A.1–A.10: phát hiện lại đường dẫn, ghi version, không copy NVM/node_modules |
| Trung bình | Profiling và tối ưu có thể thực thi workload, sửa code, tạo artifacts hoặc sử dụng dữ liệu nhạy cảm | A.9: cô lập, kiểm soát tài nguyên, cổng phê duyệt và benchmark thật |

**Giới hạn:** Kết quả lịch sử của các MCP khác được giữ theo hồ sơ V3; chúng không phải phép đo mới của V4. Các phiên bản/CLI tương lai có thể đổi. Kiểm tra `--help`, schema `tools/list`, audit và khả năng chạy thực tế sau mỗi bước. Chưa xác minh nguyên nhân cụ thể của sự cố Fast-anything trên máy cũ hoặc kết quả sau khi chỉnh cấu hình NVM.

### C.3. Red Team V5 — Rust-anything và PySCN

| Mức độ | Vấn đề | Điều chỉnh |
|---|---|---|
| Cao | Rust-anything 5.2.0 có server hoạt động nhưng Cursor trỏ binary cũ | Bước 19.9: doctor, setup có scope Cursor, kiểm tra binary mới, reload; người dùng xác nhận thành công |
| Cao | Tự đăng ký lại tất cả agent sau upgrade có thể sửa cấu hình ngoài yêu cầu | Bước 19.3, 19.8: chỉ `--agent cursor`; không ép sửa các agent khác |
| Cao | Đồng nhất lỗi progress token với lỗi SDK hoặc API key | Phân biệt triệu chứng, bằng chứng executable outdated và giả thuyết race condition |
| Cao | `profile` được xếp vào chỉ đọc dù thực thi workload; sandbox bwrap lỗi | Sửa phân loại, không vô hiệu hóa AppArmor, cô lập hoặc bỏ qua tác vụ thực thi |
| Cao | PySCN exclusion/config discovery không đồng nhất mọi tool | Bước 25.6: scope được duyệt, bản sao cô lập, không coi glob là sandbox |
| Trung bình | PySCN số tool thay đổi giữa tài liệu và phiên bản, mặc định HTML ghi file | Bước 25.5–25.7: discovery thực tế, JSON stdout, kiểm tra diagnostics/failures |
| Trung bình | PySCN community/score có thể bị diễn giải như bằng chứng tái cấu trúc đúng | Bước 25.8: kiểm tra ranh giới nghiệp vụ, hợp đồng runtime và test trước/sau |
| Trung bình | Copy đường dẫn npm NVM/x86_64 hay UV user cũ sang máy mới | Phát hiện lại đường dẫn, pin bản đã ghi nhận, không copy environment |

V5 rà soát có trọng tâm hai phần mới và các tham chiếu liên quan; không phải chạy lại mọi bước V4 hoặc cài thật trên máy Ubuntu sạch. Chỉ Rust-anything đã được người dùng xác nhận khắc phục kết nối; PySCN chưa có log xác nhận cài đặt. Tại thời điểm V5, MCP Architect/Rope MCP chưa được cài; V6 bổ sung hai công cụ và xác nhận thành công của người dùng (Bước 26–27).

### C.4. Red Team V6 — MCP Architect, Rope và structural refactoring

| Mức độ | Vấn đề | Điều chỉnh V6 |
|---|---|---|
| Cao | Architect khai báo MCP >=1.2.0 nhưng import API v1; resolver chọn SDK 2.x | Pin `mcp<2` cho bản v1; kiểm tra import trực tiếp; gỡ/cài lại đã thành công (26.6) |
| Cao | Retry Connection closed có thể chỉ lặp log cũ | Kiểm tra timestamp mới, launcher, env thật và handshake; không mặc định lỗi Python 3.14 |
| Cao | Áp dụng pin SDK của Architect sang Rope | Phân biệt fastmcp độc lập, UV env riêng; chỉ pin theo traceback thực tế |
| Cao | Architect không có exclude tùy chỉnh, root mặc định không phải sandbox | Phạm vi source được duyệt hoặc bản sao cô lập; ghi nhận dependency thiếu (26.5) |
| Cao | Rope có thể ghi metadata và refactor nhiều file ngoài module đích | Không chạy write tool trước duyệt, không giả định list/close read-only tuyệt đối; rehearsal và diff (27.5–27.6) |
| Cao | Di chuyển file làm hỏng runtime dù imports tĩnh đúng | Red Team dynamic imports, config, cache, checkpoints, Rust, tests; rollback có phạm vi (28) |
| Cao | Duyệt audit bị hiểu thành duyệt thực thi | Approval riêng cho từng batch, không tự mở rộng scope; STOP sau plan (28) |
| Trung bình | Trùng đăng ký global/local hoặc in config có secret | Chọn một scope, backup, JSON validation, discovery từ đúng launcher |
| Trung bình | Điểm kiến trúc ước tính bị coi là đo lường thật | Cùng scope/settings khi đo lại; đánh dấu score đề xuất là ước tính |

V6 rà soát có trọng tâm các phần mới và tham chiếu liên quan; không chạy lại toàn bộ V5. Người dùng xác nhận Architect và Rope cài thành công; chưa có log phiên bản cuối, tool count thực tế, smoke test phân tích hay refactor đã thực thi. Không coi cài thành công là xác nhận an toàn cho mọi tool.

### C.5. Kiểm tra bổ sung V7 — Graphify

- Không nhầm slash command `/graphify .` trong Agent Chat với lệnh Bash.
- Không đăng ký MCP trước khi graph JSON hợp lệ; file trung gian không chứng minh build hoàn tất.
- Giữ các MCP cũ khi thêm mục Graphify; dùng đường dẫn generic và kiểm tra nội suy thực tế.
- Graph/cache được ignore khỏi Git và graph input; không tự động xóa hoặc bỏ track file.
- Graph semantic có thể dùng model từ xa; không coi quy trình là hoàn toàn offline.
- Watcher/hook có thể ghi file; không bật trong audit chỉ đọc.
- Chưa xác nhận Graphify MCP kết nối hoặc truy vấn thành công trên máy người dùng.

### C.6. Kiểm tra bổ sung V8 — RTK, Headroom, phối hợp có điều kiện

| Rủi ro | Cách xử lý |
|---|---|
| Cài nhầm RTK hoặc chỉnh nhầm agent | `rtk gain`, init chỉ định Cursor, dry-run, backup và kiểm tra đúng global hook |
| Thêm RTK vào MCP hoặc đăng ký hook hai lần | RTK không phải MCP; không sao chép hook global xuống project nếu không có lý do |
| Nhầm tỷ lệ tiết kiệm output với toàn bộ chi phí Cursor | Số đo cục bộ, không cộng tỷ lệ hai công cụ, phân biệt passthrough và overhead thực |
| Dùng Headroom như proxy tự động hoặc lưu memory lâu dài | MCP-only theo yêu cầu; hash/TTL tạm thời, không sửa API endpoint |
| Nén lại kết quả RTK hoặc mất lỗi/traces | Chỉ nén khi phù hợp, kiểm chứng raw/retrieve, bảo toàn chứng cứ |
| Tự tạo hook điều phối không được hỗ trợ hoặc ghi file trong audit | Đánh giá tính khả thi, quyền từ chối, kế hoạch và approval riêng; giữ audit chỉ đọc |
| Lộ key/secret khi kiểm tra config, graph hoặc memory | Chỉ in tên server, loại trừ dữ liệu nhạy cảm, không đưa key vào tài liệu |

V8 đã bổ sung quy trình cài đặt thực tế RTK và Headroom theo trao đổi ngày 27/12/2026. RTK có số đo 3 lệnh, Headroom mới được xác nhận setup; workflow bốn công cụ chưa được triển khai. Không chạy lại toàn bộ V7.

## Tài liệu tham khảo

- RTK: <https://github.com/rtk-ai/rtk>
- RTK installation: <https://github.com/rtk-ai/rtk/blob/develop/docs/guide/getting-started/installation.md>
- RTK supported agents: <https://github.com/rtk-ai/rtk/blob/develop/docs/guide/getting-started/supported-agents.md>
- RTK telemetry: <https://github.com/rtk-ai/rtk/blob/master/docs/TELEMETRY.md>
- Headroom: <https://github.com/headroomlabs-ai/headroom>
- Headroom MCP: <https://github.com/headroomlabs-ai/headroom/blob/main/docs/content/docs/mcp.mdx>
- Headroom MCP registry descriptor: <https://github.com/headroomlabs-ai/headroom/blob/main/server.json>

- Graphify: <https://github.com/Graphify-Labs/graphify>
- Graphify PyPI: <https://pypi.org/project/graphifyy/>
- Graphify MCP: <https://github.com/Graphify-Labs/docs/blob/main/open-source/mcp-server.mdx>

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
- Fast-anything (npm): <https://www.npmjs.com/package/@el4cteo/fast-anything>
- NVM: <https://github.com/nvm-sh/nvm>
- MCP Inspector CLI: <https://github.com/modelcontextprotocol/inspector/blob/main/clients/cli/README.md>
- Rustup: <https://rustup.rs/>
- Shrink-anything: <https://github.com/EL4CTEO/shrink-anything>
- Shrink-anything (npm): <https://www.npmjs.com/package/@el4cteo/shrink-anything>
- rust-anything: <https://github.com/erkamyaman/rust-anything>
- rust-anything (npm): <https://www.npmjs.com/package/rust-anything>
- rust-anything (crates.io): <https://crates.io/crates/rust-anything>
- rust-anything Quick start: <https://rustanything.ai/docs/introduction/quick-start>
- rust-anything Install: <https://rustanything.ai/docs/introduction/install>
- rust-anything Set up your agent: <https://rustanything.ai/docs/introduction/agents>
- rust-anything MCP tools: <https://rustanything.ai/docs/reference/mcp-tools>
- rust-anything CLI reference: <https://rustanything.ai/docs/reference/cli>
- rust-anything Doctor: <https://rustanything.ai/docs/introduction/doctor>
- MCP progress token issue (tham khảo, không phải root cause đã chứng minh): <https://github.com/modelcontextprotocol/typescript-sdk/issues/2580>
- PySCN: <https://github.com/ludo-technologies/pyscn>
- PySCN installation: <https://docs.codescan.dev/pyscn/getting-started/installation/>
- PySCN MCP: <https://docs.codescan.dev/pyscn/integrations/mcp/>
- PySCN MCP README: <https://github.com/ludo-technologies/pyscn/blob/main/mcp/README.md>
- PySCN configuration: <https://docs.codescan.dev/pyscn/configuration/reference/>
- PySCN analyze CLI: <https://docs.codescan.dev/pyscn/cli/analyze/>
- PySCN module communities: <https://docs.codescan.dev/pyscn/guides/module-community-detection/>
- PySCN output schemas: <https://docs.codescan.dev/pyscn/output/schemas/>
- MCP Architect: <https://github.com/kannajune/mcp-architect>
- MCP Architect PyPI: <https://pypi.org/project/mcp-architect/>
- MCP Architect manifest: <https://github.com/kannajune/mcp-architect/blob/main/pyproject.toml>
- MCP Architect server: <https://github.com/kannajune/mcp-architect/blob/main/src/mcp_architect/server.py>
- MCP Python SDK migration: <https://py.sdk.modelcontextprotocol.io/v2/migration/#fastmcp-renamed-to-mcpserver>
- Rope MCP: <https://github.com/krystofbe/rope-mcp-server>
- Rope MCP PyPI: <https://pypi.org/project/rope-mcp-server/>
- Rope MCP manifest: <https://github.com/krystofbe/rope-mcp-server/blob/main/pyproject.toml>
- Rope MCP server: <https://github.com/krystofbe/rope-mcp-server/blob/main/src/rope_mcp_server/server.py>
- Rope library: <https://github.com/python-rope/rope>
- Google Stitch MCP: <https://stitch.withgoogle.com/docs/mcp/setup/>
- Google Stitch Skills (tham khảo cấu hình MCP): <https://github.com/google-labs-code/stitch-skills>
- Agent Engineering Handbook: <https://github.com/d-padmanabhan/agent-engineering-handbook>
- Agent Engineering Handbook MCP server: <https://github.com/d-padmanabhan/agent-engineering-handbook/tree/main/mcp/cursor-rules-mcp>
- Agent Engineering Handbook Installation guide: <https://github.com/d-padmanabhan/agent-engineering-handbook/blob/main/mcp/cursor-rules-mcp/INSTALLATION.md>
- Agent Engineering Handbook New repo checklist: <https://github.com/d-padmanabhan/agent-engineering-handbook/blob/main/NEW_REPO_CHECKLIST.md>
- MCP SDK (TypeScript): <https://github.com/modelcontextprotocol/typescript-sdk>
- MCP specification: <https://modelcontextprotocol.io>
- Cursor Rules Generator: <https://github.com/ankitpro/cursor-rules-generator>
- Cursor Rules Generator (npm): <https://www.npmjs.com/package/cursor-rules-generator-mcp>
- Rulesync: <https://github.com/dyoshikawa/rulesync>
- Rulesync (npm): <https://www.npmjs.com/package/rulesync>
- Rulesync docs: <https://rulesync.dyoshikawa.com>
- Rulesync MCP server doc: <https://rulesync.dyoshikawa.com/reference/mcp-server>

- alphaXiv MCP: <https://www.alphaxiv.org/docs/mcp>
- Scholar MCP: <https://github.com/Liyux3/scholar-mcp>
- ArxSource: <https://github.com/nicolaiprodromov/arxsource>
- Scientific Agent Skills: <https://github.com/K-Dense-AI/scientific-agent-skills>
- Skills CLI: <https://github.com/vercel-labs/skills/blob/main/docs/commands.md>
- SymPy MCP (commit cố định): <https://github.com/sdiehl/sympy-mcp/tree/59ac6f9ae03e6b2eaa31676f45239ed8a5ad3975>

**Giới hạn xác minh:** Cấu hình MCP và cách xử lý lỗi được tổng hợp từ quá trình cài đặt đã trao đổi và tài liệu công khai. Các lệnh chưa được chạy lại trên một máy Ubuntu sạch trong phiên tạo tài liệu này. Phiên bản công cụ có thể thay đổi cú pháp; ưu tiên `--help` của phiên bản thực tế và kiểm tra từng công cụ trước khi tiếp tục.

Bước 17 (Google Stitch) và Bước 18 (Shrink-anything) được đối chiếu với tài liệu chính thức và với server đang chạy trên máy người dùng ngày 06/12/2026: Google Stitch 18 tool chức năng trên remote `https://stitch.googleapis.com/mcp`, shrink-anything 0.1.3 với 8 tool stdio qua `shrink-anything mcp`. Cả hai server đã có trong `~/.cursor/mcp.json`. Cách xác thực OAuth của Stitch **chưa** được kiểm thử; hướng dẫn dùng API key đã được dùng thực tế.

Bước 19 (rust-anything) được đối chiếu với tài liệu chính thức trên `rustanything.ai` và với server đang chạy trên máy người dùng ngày 06/12/2026: rust-anything 5.1.1 với **31 tool stdio** qua `rust-anything mcp`, đã có trong `~/.cursor/mcp.json` (đường dẫn tuyệt đối tới binary của npm). `rust-anything doctor` trên máy đó báo `ok` cho `cargo`, `node`, `python3`, `cc` và `java`; các runtime còn lại bị báo `missing` và đánh dấu optional. Các cách cài bằng npm, cargo và `.deb` của release trên Ubuntu được lấy từ tài liệu chính thức; **cách cài `.deb` chưa được chạy thử** trên máy này (bản đang chạy cài qua npm). Không có lệnh nào trong Bước 19 được chạy để sửa mã nguồn của bất kỳ project nào.

Bước 20 (Agent Engineering Handbook) mô tả **cài đặt đã tồn tại thật** trong project này, không phải quy trình giả định. Đã đối chiếu trực tiếp với bản cài: repo clone tại `.cursor/mcp-tools/agent-engineering-handbook/` (origin `https://github.com/d-padmanabhan/agent-engineering-handbook.git`, HEAD `b4346e0`), MCP SDK đã nâng lên **1.32.2** (bản gốc khai báo `^0.6.0`) bằng bản vá cục bộ trong `mcp/cursor-rules-mcp/package.json`, Zod **4.6.7**, TypeScript **5.9.3**, `zod-to-json-schema` **3.25.2**; `npm audit` báo **0 lỗ hổng** (`{"info":0,"low":0,"moderate":0,"high":0,"critical":0,"total":0}`); `npm run build` thành công; smoke test stdio trả về `cursor-engineering-rules-mcp` 1.0.0 với **3 tool** (`fetch_workflow_guide`, `fetch_rule`, `list_available_rules`) — khớp với `src/server/mcp-server.ts`. Mục `memorygraph` trong `.cursor/mcp.json` được giữ nguyên, cả hai dùng `${workspaceFolder}`/`${userHome}`. Quy trình cài **Agent Skills** cục bộ không ghi đè skill đã có lấy từ phần merge-safe trong README của repo; phần này **chưa** được chạy trong project này (`.cursor/skills/` hiện chưa có skill từ handbook) — nên nó là hướng dẫn, không phải kết quả đã kiểm chứng.

Bước 21 (Cursor Rules Generator) và Bước 22 (Rulesync) được đối chiếu với server đang chạy trên máy người dùng ngày 07/12/2026: cursor-rules-generator **3.3.0** với **4 tool** (`analyze_project`, `list_templates`, `suggest_templates`, `generate_cursor_rules`) qua `npx -y cursor-rules-generator-mcp@latest`; rulesync **43.20.1** với **1 tool** (`rulesyncTool`) qua `rulesync mcp`. Cả hai đã có trong `~/.cursor/mcp.json`. `npm view cursor-rules-generator-mcp` báo phiên bản mới nhất **3.4.0** — chênh lệch với bản server đang chạy do `npx` dùng bản đã tải trước đó; hướng dẫn khuyến nghị ghim phiên bản cụ thể. Quy trình `generate_cursor_rules`, `rulesync generate/import/convert` **chưa** được chạy trong project này vì chúng ghi file; các lệnh ghi file trong Bước 20–23 được ghi theo tài liệu chính thức và `--help` của phiên bản thực tế, không phải kết quả đã kiểm chứng trên máy này.


**Bổ sung V5:** Ngày 07/12/2026, rust-anything 5.2.0 doctor xác nhận 31 tools nhưng Cursor mcp outdated. Người dùng xác nhận khắc phục thành công sau quy trình `rust-anything setup --agent cursor` và reload (Bước 19.9). Chưa có log doctor sau sửa hay kết quả port thực tế. PySCN được bổ sung ở Bước 25 dựa trên tài liệu chính thức, chưa có xác nhận cài đặt trên máy người dùng. Không coi hướng dẫn này là kết quả kiểm thử end-to-end.


**Bổ sung V6:** Ngày 08/12/2026, MCP Architect ban đầu lỗi SDK 2.x do `mcp.server.fastmcp` không còn tương thích. Người dùng xác nhận thành công sau gỡ UV tool và cài lại Python 3.12 + `mcp<2`; không cần đổi launcher sang Python trực tiếp. Rope MCP cũng được người dùng xác nhận cài thành công sau hướng dẫn 0.1.2. Chưa có log dependency cuối hoặc kết quả thực thi refactor. PySCN giữ hướng dẫn V5; chưa có xác nhận riêng bằng log. Bước 28 bổ sung prompt và workflow chỉ phân tích trước approval. Các phần mới được đối chiếu với manifest/server công khai; chưa cài lại toàn bộ trên Ubuntu sạch.


**Bổ sung V7:** Ngày 15/12/2026, người dùng đã gặp lỗi nhập `/graphify .` vào Bash và đã thấy các artifact trung gian trong `graphify-out/`. Chưa có xác nhận graph hoàn chỉnh hoặc MCP online. Bước 29 tổng hợp quy trình cài đặt và khôi phục từ cuộc trao đổi, chưa chạy lại trên máy Ubuntu sạch. Giữ nguyên các phần V6, chỉ bổ sung mục Graphify và liên kết trong bảng tổng hợp/checklist.


**Bổ sung V8:** Ngày 27/12/2026, RTK được cài và tích hợp global Cursor hook thành công theo log người dùng: 707 token đầu vào, 440 đầu ra, tiết kiệm 267 (37,8%) trên 3 command. Headroom cài và cấu hình MCP xong theo người dùng, chưa có dữ liệu xác minh compression/retrieval. Bước 32 là prompt đánh giá tùy project, không phải kết quả tích hợp đã chạy. Các lệnh cài và API MCP được đối chiếu với tài liệu upstream; không tái cài trên máy người dùng trong phiên biên soạn này. V8 giữ các phần V7, đổi ví dụ mở file sang Cursor, hạn chế in JSON config và cập nhật bảng/checklist/tham khảo.
