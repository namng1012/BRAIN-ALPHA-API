# Docs

Tài liệu của dự án, chia theo **miền** (domain) chứ không theo thứ tự thời gian. Mỗi thư mục một loại câu hỏi khác nhau, và câu trả lời của nó có mức chắc chắn khác nhau.

```
Docs/
├── platform/    # sự thật về BRAIN: API contract, operator, catalog
├── system/      # cách hệ thống đang chạy: notify, login, trigger
└── research/
    ├── methodology/  # cách làm đã chốt, có thể lặp lại
    ├── results/      # số đo thật, có con số và ngày đo
    └── concept/      # ý tưởng, đề xuất, quyết định chưa chốt
```

## platform/ — sự thật về nền tảng

Tài liệu **mô tả BRAIN**, không mô tả dự án. Nội dung ở đây là contract của API, bảng operator, cấu trúc catalog — những thứ đã đo và kiểm chứng trên platform thật.

| File | Nội dung |
|---|---|
| [ace-simulation.md](platform/ace-simulation.md) | endpoint simulation, payload, 429, cách đo một alpha |
| [all-operators.md](platform/all-operators.md) | bảng operator của platform |
| [categoryid.md](platform/categoryid.md) | categoryid và cách lọc theo theme field |
| [taxonomy.md](platform/taxonomy.md) | 3 tầng categoryid → subcategoryid → datasetid, độ phủ theo scope |
| [data-description.md](platform/data-description.md) | cấu trúc dữ liệu, scope, catalog |
| [Brain-Instruction-Code.md](platform/Brain-Instruction-Code.md) | đặc tả gốc của hệ thống tham khảo |

## system/ — cách hệ thống đang chạy

Tài liệu **mô tả dự án lúc này**: những gì code làm, và làm khác điều gì thì hỏng. Đọc file này trước khi sửa code.

| File | Nội dung |
|---|---|
| [notify.md](system/notify.md) | feature notify (email persona, watchdog, ngân sách login) + server trigger |
| [Login.md](system/Login.md) | đăng nhập BRAIN, persona, cache session, ngưỡng re-login |
| [email-template.md](system/email-template.md) | mẫu mail và các lỗi mà operator gặp |
| [submit-pipeline.md](system/submit-pipeline.md) | slot của platform, 429, và mọi nhánh bỏ rơi một simulation |

Ngoài `system/`, có một tài liệu ở gốc `Docs/`:

| File | Nội dung |
|---|---|
| [Tool-Install.md](Tool-Install.md) | cài đặt môi trường, dependency, systemd unit, trigger |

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
| [evolve-field-attribution.md](research/concept/evolve-field-attribution.md) | **evolve**: ghi công field theo kết quả đo, hồi quy phân cấp, draw 3 tầng, chống lỗi mòn bằng Thompson sampling + discount. **§11 = đặc tả vận hành**: thứ tự chấm điểm, ledger, arm đều, cache điểm, bộ đếm. **Đã hiện thực bước 1–3** (ledger, arm đều, draw có trọng số — cơ chế **đã bật** nhưng còn yếu vì ledger mới có 24 alpha; tỷ lệ arm đều **phụ thuộc mode**: `theme` = 0.0 và **không ghi** `weights.csv`, hai mode thu thập = `UNIFORM_ARM_PROBABILITY` = 1.0) |
| [data-field-sampling-open-questions.md](research/concept/data-field-sampling-open-questions.md) | bias field chưa ai dùng, phân phối mẫu, quyết định còn mở |
| [notify-open-questions.md](research/concept/notify-open-questions.md) | các đề xuất của notify chưa làm |
| [problem-pa-silent-run.md](research/concept/problem-pa-silent-run.md) | **P.A** — run chết im lặng khi knob hẹp: ba mức im lặng, số đo, và cách xử lý đã áp dụng |
| [multi-simulation-open-questions.md](research/concept/multi-simulation-open-questions.md) | có dùng multi-simulation không, và đổi thiết kế gì |
| [session-renewal-ladder.md](research/concept/session-renewal-ladder.md) | ý tưởng của operator về thang gia hạn session, đối chiếu với code |

## Quy tắc khi viết

> Quy tắc đầy đủ: `.cursor/rules/10-docs.mdc`.

Một tài liệu thuộc loại nào được quyết định bởi **mức chắc chắn của nội dung**, không phải bởi chủ đề:

- Đã đo, có con số và ngày → `results/`.
- Cách làm đã chốt, ai cũng lặp lại được → `methodology/`.
- Còn đang suy nghĩ, chưa có đo → `concept/`.
- Mô tả BRAIN, không mô tả dự án → `platform/`.
- Mô tả dự án lúc này → `system/`.

Tài liệu nào vừa có phần đã đo vừa có phần chưa chốt thì **tách**, không trộn: xem `data-field-sampling.md` và `notify.md` làm ví dụ.
