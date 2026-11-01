# Research Diary

Research log for the Brain-Alpha-API project. Three files, one per category, append-only.

| File | Contains |
|---|---|
| `conversation-log.md` | chat summaries, requests, outcomes, files touched, open questions |
| `code-technique.md` | reusable coding patterns, non-trivial fixes, helper functions |
| `methodology.md` | data split policy, normalization, evaluation protocol, research decisions |

Each entry carries a 1–10 importance score. Every assistant turn writes at least one entry; the score is a label for later filtering, not a write gate.

## Tags

Every entry carries a `**Tags:**` line. Tags are lowercase, hyphenated, and reused across entries so a topic can be pulled up in one search.

Current tags:

| Tag | Chủ đề |
|---|---|
| `reform alpha with LLM` | Chuyển FASTEXPR thô thành bản dễ đọc bằng LLM |
| `multi vs single simulation` | Cơ chế Multi-Simulation và Single-Simulation của BRAIN API |
| `alpha description template` | Description ba dòng BRAIN yêu cầu khi submit alpha |
| `scope structure` | Cấu trúc `config/scopes.yaml` và cách draw scope |
| `ace-lib-docs` | Đọc hiểu `ACE_API__Gold_/` |
| `expression-profile` | Cấu trúc `profile` của một expression |
| `scale-fix` | Rank-wrap operand của operator nhạy scale |
| `scope-as-filter` | Dùng scope làm bộ lọc field |
| `parallel-generation` | Sinh alpha song song bằng process pool |
| `field-metadata` | Metadata của field từ catalog |
| `composition-layer` | Ranh giới giữa lớp ghép và primitive operator |
| `diary-tagging` | Chính quy trình ghi diary |
| `Expression-builder accelerate` | Tăng tốc bộ sinh |
| `docs-expression-builder` | Tài liệu bộ sinh |

## Tra cứu

```bash
# Mọi entry có một tag
rg -n "tag: multi vs single simulation" Diary/

# Chỉ một file, một tag
rg -n -A 12 "tag: multi vs single simulation" Diary/methodology.md

# Liệt kê các tag đang dùng và số lần dùng
rg -o "\*\*Tags:\*\* (.+)" -r '$1' Diary/*.md | sort | uniq -c | sort -rn
```

Một tag mới phải được thêm vào bảng trên khi được tạo lần đầu.
