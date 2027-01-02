# Vị trí của SuperAlpha trong dự án này

Mục lục: [README.md](README.md) · [concepts.md](concepts.md) · [selection.md](selection.md) · [combo.md](combo.md) · [data-fields.md](data-fields.md) · [api-endpoints.md](api-endpoints.md) · [workflow.md](workflow.md) · [open-questions.md](open-questions.md)

Tài liệu này đối chiếu contract SuperAlpha trong [`../ACE_API__Gold_/`](../ACE_API__Gold_/) với mã nguồn đang chạy của dự án.

## 1. Trạng thái: dự án **không** sinh SuperAlpha

Không có file production nào dựng payload `type="SUPER"`, expression `selection`, hoặc expression `combo`:

- Payload simulation của dự án do `ExpressionBuilder.simulation_payload` dựng, top-level cố định `type = "REGULAR"` ([`../platform/api/ace-simulation.md:187-190`](../platform/api/ace-simulation.md#L187-L190)).
- Hai khoá `selectionHandling`/`selectionLimit` **cố tình không gửi** vì thuộc nhánh `SUPER`; payload `REGULAR` thiếu chúng vẫn nhận HTTP 201 (đã đo, [`../platform/api/ace-simulation.md:251-253`](../platform/api/ace-simulation.md#L251-L253)).
- `Functions/generation/expression_builder.py` chỉ dùng scope `REGULAR` ([`../research/methodology/expression-builder.md:1`](../research/methodology/expression-builder.md#L1)).
- `cache/operators.csv` chỉ chứa **84 operator `REGULAR`**; không có bản sao cục bộ của 27 `SELECTION` hay 101 `COMBO` ([`../platform/catalog/all-operators.md:3`, `:22-28`](../platform/catalog/all-operators.md#L3)).
- Tài liệu methodology đã chốt loại bỏ `SUPER`/`selection`/`combo` khỏi pipeline alpha thường ([`../Diary/methodology.md:1368`](../../Diary/methodology.md#L1368)).

## 2. Ba khái niệm dễ nhầm

| Khái niệm | Là gì | Nguồn |
|---|---|---|
| **`SUPER` (BRAIN)** | `type` của một alpha simulation, payload `selection` + `combo`, operator scope `SELECTION`/`COMBO` | [`../ACE_API__Gold_/ace_lib.py:294-304`](../ACE_API__Gold_/ace_lib.py#L294-L304) |
| **SPA của project** (`SPAlphas/`, `spa-regular`) | alpha thứ cấp do chính project trộn hai alpha đã đo của cùng scope, dùng template của project — **không phải** `type="SUPER"` | [`../system/submit/spa-store.md`](../system/submit/spa-store.md), [`../system/submit/spa-regular.md`](../system/submit/spa-regular.md) |
| **`COMBO` scope** | tập operator của platform dành cho combo expression của SuperAlpha | [`../ACE_API__Gold_/how_to_use.py:189`](../ACE_API__Gold_/how_to_use.py#L189-L190) |

`Docs/experiments/spa/` chứa `trial.py` thử blend hai SPA alpha; đây là thí nghiệm nội bộ, không gọi `SUPER`.

## 3. Cơ sở hạ tầng đã có, có thể tái dùng nếu sau này làm SuperAlpha

| Thành phần | Trạng thái | Ghi chú |
|---|---|---|
| `POST /simulations` single | **đã chạy production** | SuperAlpha bắt buộc đi đường single ([`../ACE_API__Gold_/ace_lib.py:976-980`](../ACE_API__Gold_/ace_lib.py#L976-L980)); xem [`../platform/api/ace-simulation.md`](../platform/api/ace-simulation.md) |
| Poll `Location` / `Retry-After` | **đã chạy production** | dùng chung cho mọi type |
| Đọc `is` stats / `is.checks` / `/check` / `/correlations/*` | **đã chạy production** | dùng chung cho mọi `alpha_id` ([`../platform/api/BRAIN_Consultant_Alpha_Validity.md`](../platform/api/BRAIN_Consultant_Alpha_Validity.md)) |
| `PATCH /alphas/{id}` (name, color, tags) | **đã có** | chưa dùng `selection_desc` / `combo_desc` |
| `GET /operators` | **đã có** | đang lọc `scope == "REGULAR"`; muốn SuperAlpha phải bỏ filter này |
| `OPTIONS /simulations` | **đã đo** | schema 21 setting / 16 required ([`../platform/api/ace-simulation.md:182-183`](../platform/api/ace-simulation.md#L182-L183)) |

Điểm cần lưu ý nếu mở rộng: `Docs/platform/external/WQ_BRAIN_REGULAR_ALPHA_MINING_COMMUNITY_RESEARCH_2026.md:3` và `:243` giới hạn rõ phạm vi nghiên cứu cộng đồng đó ở **regular alpha**, **loại trừ** Selection/Combo/SuperAlpha — không dùng nó làm cơ sở thiết kế SuperAlpha.

## 4. Chưa làm

Không có thay đổi code nào được thực hiện trong đợt research này. Các bước cần thiết trước khi thử một SuperAlpha thật nằm ở [open-questions.md](open-questions.md) §5.
