# Docs

Tài liệu của dự án, chia theo **miền** (domain) chứ không theo thứ tự thời gian. Mỗi thư mục một loại câu hỏi khác nhau, và câu trả lời của nó có mức chắc chắn khác nhau.

```
Docs/
├── platform/    # sự thật về BRAIN: API contract, operator, catalog
│   └── external/   # tài liệu BRAIN từ nguồn ngoài, chưa kiểm chứng trên account
├── system/      # cách hệ thống đang chạy: notify, login, trigger
├── research/
│   ├── methodology/  # cách làm đã chốt, có thể lặp lại
│   ├── results/      # số đo thật, có con số và ngày đo
│   └── concept/      # ý tưởng, đề xuất, quyết định chưa chốt
├── ACE_API__Gold_/   # code tham khảo read-only (API contract của platform)
├── LLM_example/      # script mẫu đọc FASTEXPR, bản tham khảo cho readable.py
├── Tool-Install.md   # cài đặt môi trường, dependency, MCP
├── matrix_head100.csv  # ảnh chụp catalog thô, 100 dòng
├── trial.py          # script thử blend hai SPA alpha (bản độc lập của mode spa-regular)
├── trial_temperature.py  # quét temperature trên một template
├── bench_readable.py # benchmark A/B/C của comment readable-alpha
├── kilo_trial.py     # thử model qua gateway Kilo
└── test_email.py     # script kiểm tra SMTP
```

`Docs/` là nơi chứa **mọi** tài liệu tham khảo, kể cả code tham khảo và script — không chỉ tài liệu viết bằng chữ.

## platform/ — sự thật về nền tảng

Tài liệu **mô tả BRAIN**, không mô tả dự án. Nội dung ở đây là contract của API, bảng operator, cấu trúc catalog — những thứ đã đo và kiểm chứng trên platform thật.

| File | Nội dung |
|---|---|
| [ace-simulation.md](platform/ace-simulation.md) | endpoint simulation, payload, 429, cách đo một alpha |
| [BRAIN_Consultant_Alpha_Validity.md](platform/BRAIN_Consultant_Alpha_Validity.md) | điều kiện submission theo route (Regular, Power Pool), ngoại lệ region/universe, phân loại metric eligibility vs submit |
| [all-operators.md](platform/all-operators.md) | bảng operator của platform |
| [categoryid.md](platform/categoryid.md) | categoryid và cách lọc theo theme field |
| [taxonomy.md](platform/taxonomy.md) | 3 tầng categoryid → subcategoryid → datasetid, độ phủ theo scope |
| [data-description.md](platform/data-description.md) | cấu trúc dữ liệu, scope, catalog |
| [Brain-Instruction-Code.md](platform/Brain-Instruction-Code.md) | đặc tả gốc của hệ thống tham khảo |

### platform/external/ — tài liệu từ nguồn ngoài

Tài liệu do người khác viết về BRAIN (handoff API, nghiên cứu cộng đồng). **Chưa được kiểm chứng trên account của project** — mỗi file tự nêu mức độ tin cậy của từng phép đo. Đọc cùng `platform/` để biết phần nào đã được project kiểm chứng lại.

| File | Nội dung |
|---|---|
| [WQ_BRAIN_SUBMISSION_API_AGENT_HANDOFF.md](platform/external/WQ_BRAIN_SUBMISSION_API_AGENT_HANDOFF.md) | đặc tả `POST /alphas/{id}/submit`, `/check`, `/correlations/self`; trạng thái submit và cách poll |
| [WQ_BRAIN_API_2026_LATEST_TIPS_ADDENDUM.md](platform/external/WQ_BRAIN_API_2026_LATEST_TIPS_ADDENDUM.md) | phát hiện API (schema, `Retry-After`, filter token) kèm hành động đề xuất cho agent |
| [WQ_BRAIN_REGULAR_ALPHA_MINING_COMMUNITY_RESEARCH_2026.md](platform/external/WQ_BRAIN_REGULAR_ALPHA_MINING_COMMUNITY_RESEARCH_2026.md) | cách các miner cộng đồng khai thác alpha, và chỗ workflow đó hỏng |

## system/ — cách hệ thống đang chạy

Tài liệu **mô tả dự án lúc này**: những gì code làm, và làm khác điều gì thì hỏng. Đọc file này trước khi sửa code.

| File | Nội dung |
|---|---|
| [notify.md](system/notify.md) | feature notify (email persona, watchdog, ngân sách login) + server trigger + vận hành `scripts/brain_server.sh` |
| [Login.md](system/Login.md) | đăng nhập BRAIN, persona, cache session, ngưỡng re-login |
| [email-template.md](system/email-template.md) | mẫu mail và các lỗi mà operator gặp |
| [submit-pipeline.md](system/submit-pipeline.md) | slot của platform, 429, mọi nhánh bỏ rơi một simulation, và đường multi-simulation của mọi mode |
| [spa-store.md](system/spa-store.md) | kho `SPAlphas/`: ngưỡng SPA, bảng theo `region_delay_universe`, định dạng mmap+txt, điểm gắn sau đo metrics |
| [spa-regular.md](system/spa-regular.md) | **mode thứ tư**: alpha thứ cấp trộn hai alpha đã đo của cùng một scope — sàn `SPA_MIN_LEGS`, pin scope, 20 template (5 hình dạng × 4 gia số), bốn cột recipe |
| [exploration.md](system/exploration.md) | **Shuffled Cycle**: vòng xáo không lặp và hai mode dùng nó — `regular` (20% alpha, `EXPLORATION_SHARE`) và `spa-regular` (vòng chọn leg và template) |
| [system-design.md](system/system-design.md) | **thiết kế hệ thống end-to-end**: các tầng của một run, invariant theo tầng, và đường đi của một alpha từ mail tới dòng CSV |
| [ui-context.md](system/ui-context.md) | **ngữ cảnh cho blind review / thiết kế UI NiceGUI**: hệ thống làm gì, vai trò webmail và thread mail, template config khởi tạo run, và khung xương hiển thị chốt trước khi tích hợp chức năng |

## research/ — nghiên cứu

### methodology/ — cách làm đã chốt

Quy trình có thể lặp lại: ai đọc cũng chạy lại được và ra cùng kết quả.

| File | Nội dung |
|---|---|
| [data-field-sampling.md](research/methodology/data-field-sampling.md) | pipeline lấy mẫu field, eligibility, reproducibility |
| [expression-builder.md](research/methodology/expression-builder.md) | sinh FASTEXPR, ngân sách operator, profile, replicate |
| [readable-alpha.md](research/methodology/readable-alpha.md) | dựng bản đọc được của expression |
| [alpha-description.md](research/methodology/alpha-description.md) | sinh description cho alpha |
| [candidate-gate.md](research/methodology/candidate-gate.md) | **gate ứng viên**: 3 phép của route Regular, thứ tự nhánh, cách kiểm chứng offline và online |

### results/ — số đo thật

Số đo trên API thật, kèm ngày đo. Mọi câu trong đây là **kết quả quan sát được**, không phải đề xuất.

| File | Nội dung |
|---|---|
| [data-field-sampling-measurements.md](research/results/data-field-sampling-measurements.md) | số đo nền về catalog, frame, coverage |
| [notify-http-lessons.md](research/results/notify-http-lessons.md) | khoảng trống giữa HTTP 200 và kết quả thật |
| [multi-simulation-measurements.md](research/results/multi-simulation-measurements.md) | đo multi vs single: giới hạn slot, điều kiện batch, throughput |
| [neutralization-weights.md](research/results/neutralization-weights.md) | trọng số neutralization cũ, số đo lệch, điều kiện LOW_FITNESS, lý do chuyển sang phân phối đều |

### concept/ — chưa chốt

Ý tưởng, đề xuất, câu hỏi còn mở. **Không** coi là đã quyết định — đây là nơi ghi ra trước khi có đo.

| File | Nội dung |
|---|---|
| [expression-search-experimental.md](research/concept/expression-search-experimental.md) | hướng tìm expression tốt (chưa triển khai) |
| [next-direction.md](research/concept/next-direction.md) | hướng tiếp theo của dự án |
| [evolve-field-attribution.md](research/concept/evolve-field-attribution.md) | **evolve**: ghi công field theo kết quả đo, hồi quy phân cấp, draw 3 tầng, chống lỗi mòn bằng Thompson sampling + discount. **§11 = đặc tả vận hành**: thứ tự chấm điểm, ledger, arm đều, cache điểm, bộ đếm. **Đã hiện thực bước 1–3** (ledger, arm đều, draw có trọng số — cơ chế **đã bật** nhưng còn yếu vì ledger mới có 24 alpha; tỷ lệ arm đều **phụ thuộc mode**: `theme` và `theme-regular` (`EXPLOIT_MODES`) = 0.0 và **không ghi** `weights.csv`; `regular` = 1.0 (thuần uniform)) |
| [data-field-sampling-open-questions.md](research/concept/data-field-sampling-open-questions.md) | bias field chưa ai dùng, phân phối mẫu, quyết định còn mở |
| [notify-open-questions.md](research/concept/notify-open-questions.md) | các đề xuất của notify chưa làm |
| [problem-pa-silent-run.md](research/concept/problem-pa-silent-run.md) | **P.A** — run chết im lặng khi knob hẹp: ba mức im lặng, số đo, và cách xử lý đã áp dụng |
| [multi-simulation-open-questions.md](research/concept/multi-simulation-open-questions.md) | multi đã là đường mặc định của mọi mode (kể cả `spa-regular`); còn mở: tỉ lệ child lỗi, đo phương án "cứu" child, throughput thật trên platform |
| [session-renewal-ladder.md](research/concept/session-renewal-ladder.md) | ý tưởng của operator về thang gia hạn session, đối chiếu với code |
| [local-llm-mail-intro.md](research/concept/local-llm-mail-intro.md) | **notify**: local LLM viết đoạn mở đầu mail persona — hiện tượng (model chép lại prompt), đường đi của text, 6 lần đo, nguyên nhân, ràng buộc, câu hỏi mở cần tư vấn |
| [local-llm-open-questions.md](research/concept/local-llm-open-questions.md) | **local LLM, toàn bộ**: bản đồ mọi chỗ dùng LLM (worker generation + mailer), 8 nhóm vấn đề (một model cho mọi việc, chép prompt, cổng hình thức, thiếu timeout, temperature cố định, comment lệch, không test chất lượng, GPU serialize), ràng buộc, câu hỏi mở |
| [persona-mail-composition-design.md](research/concept/persona-mail-composition-design.md) | **design review** (chưa code): đánh giá proposal "Constrained Sentence Composition" cho mail persona, phản biện 3×3, kiến trúc chi tiết của phương án enum một field, file bị ảnh hưởng, failure modes |
| [llm-email-reply-implementation.md](research/concept/llm-email-reply-implementation.md) | **implementation**: kiểm kê mọi đường mail, enum chọn đoạn cho mail persona, test và đo trên model local, hai test tích hợp đỏ có sẵn, lý do không restart được server |
| [server-startup-root-cause-investigation.md](research/concept/server-startup-root-cause-investigation.md) | **điều tra**: vì sao `brain-trigger.service` không khởi động (hai giai đoạn: bind cổng 8770 thất bại, rồi systemd spawn bị từ chối), phân bổ ổ `/` đầy, vòng restart 3491 lần, kế hoạch phục hồi |
| [server-lifecycle-disk-protection.md](research/concept/server-lifecycle-disk-protection.md) | **implementation**: script khởi động về một chủ sở hữu systemd, restart policy có giới hạn, nguồn log Ollama, retention rsyslog/journald đề xuất, quy trình phục hồi giữ log |
| [server-and-ollama-maintenance.md](research/concept/server-and-ollama-maintenance.md) | **implementation (bản trước, đã bị thay)**: readiness dùng chung, menu bảo trì 0–8 — bản script hiện tại là bản của Blind Reviewer, xem [linux-scripts-integration-review.md](research/concept/linux-scripts-integration-review.md) |
| [linux-scripts-integration-review.md](research/concept/linux-scripts-integration-review.md) | **review tích hợp**: ba script Linux bản Blind Reviewer đối chiếu với unit, models.py, health endpoint và cấu hình Ollama thật trên máy; lỗi đã sửa, lỗi chưa sửa, kết quả test, ACCEPT/BLOCK |
| [ollama-resource-protection.md](research/concept/ollama-resource-protection.md) | **Ollama**: phiên bản 0.40.13, nguồn log checkpoint (`--log-verbosity 4` của llama-server), đề xuất tắt debug, rsyslog filter, retention, model không dùng, số đo RAM/VRAM |

## Ở gốc Docs/

| File | Nội dung |
|---|---|
| [Tool-Install.md](Tool-Install.md) | cài đặt môi trường, dependency, MCP, systemd unit, trigger |
| [matrix_head100.csv](matrix_head100.csv) | ảnh chụp 100 dòng đầu của catalog, theo thứ tự alphabet `fieldid` — chỉ đại diện cho 5 categoryid, không phải toàn bộ |
| [trial.py](trial.py) | script thử blend hai SPA alpha của một scope: đọc `SPAlphas/`, render từng template, in operator count / settings / expression / mô tả. Không được import bởi production — code thật của mode `spa-regular` nằm ở `Functions/generation/secondary.py` |
| [trial_temperature.py](trial_temperature.py) | quét một dải temperature trên một template, in độ trễ và độ tương đồng giữa các lần sinh |
| [bench_readable.py](bench_readable.py) | so sánh ba đường viết comment readable-alpha (A free-form, B tất định không LLM, C tất định + một call chọn): validity, grounding, độ trễ, alpha/s. Chạy `uv run ./Docs/bench_readable.py [T1_A ...]` |
| [kilo_trial.py](kilo_trial.py) | gọi model qua gateway Kilo (`ChatOpenAI`, key `KILO_API_KEY` trong `.env`), in câu trả lời, độ trễ và token |
| [test_email.py](test_email.py) | script gửi một mail kiểm tra SMTP credential |

## ACE_API__Gold_/ — code tham khảo, chỉ đọc

Reference implementation của WorldQuant BRAIN Alpha Creation Engine. Là nguồn của **API contract** mà `platform/` mô tả lại.

**Chỉ được đọc.** Không sửa, không chạy, không tính vào coverage hay dependency analysis. Quy tắc đầy đủ: `.cursor/rules/09-docs-reference-git.mdc` §1.

| File | Nội dung |
|---|---|
| [ace_lib.py](ACE_API__Gold_/ace_lib.py) | client đầy đủ: login, simulate, poll, đọc alpha, submit |
| [helpful_functions.py](ACE_API__Gold_/helpful_functions.py) | helper flatten/parse response |
| [how_to_use.py](ACE_API__Gold_/how_to_use.py) | ví dụ dùng thư viện, endpoint nào trả gì |
| [requirements.txt](ACE_API__Gold_/requirements.txt) | dependency gốc của reference code |
| [README.md](ACE_API__Gold_/README.md) | hướng dẫn cài đặt gốc |

## LLM_example/ — script mẫu

Bản tham khảo của cơ chế dựng bản đọc được của FASTEXPR. Code **production** của cơ chế đó nằm ở `Functions/generation/llm/readable.py`; các file ở đây là ví dụ tham khảo, không được import bởi project.

| File | Nội dung |
|---|---|
| [readable_alpha_agent_v2.py](LLM_example/readable_alpha_agent_v2.py) | bản đầy đủ nhất: parse AST, chọn node, đặt tên, kiểm tra tương đương |
| [readable_alpha_ollama.py](LLM_example/readable_alpha_ollama.py) | bản chạy với Ollama |
| [example.py](LLM_example/example.py) | ví dụ tối thiểu |

## Quy tắc khi viết

> Quy tắc đầy đủ: `.cursor/rules/10-docs.mdc`.

Một tài liệu thuộc loại nào được quyết định bởi **mức chắc chắn của nội dung**, không phải bởi chủ đề:

- Đã đo, có con số và ngày → `results/`.
- Cách làm đã chốt, ai cũng lặp lại được → `methodology/`.
- Còn đang suy nghĩ, chưa có đo → `concept/`.
- Mô tả BRAIN, không mô tả dự án → `platform/`.
- Mô tả dự án lúc này → `system/`.
- Tài liệu do người ngoài viết, chưa kiểm chứng trên account → `platform/external/`.

Tài liệu nào vừa có phần đã đo vừa có phần chưa chốt thì **tách**, không trộn: xem `data-field-sampling.md` và `notify.md` làm ví dụ.

Một file mới phải có **một dòng trong index này** — index không có entry là tài liệu bị quên.
