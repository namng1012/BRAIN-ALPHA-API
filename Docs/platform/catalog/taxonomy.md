# Taxonomy của catalog WorldQuant BRAIN

Catalog BRAIN có **3 tầng lồng nhau**: `categoryid` → `subcategoryid` → `datasetid`, và mỗi tầng lồng chặt vào tầng trên.

Nguồn: đo trên **cache catalog của máy** (41 scope × 3 field type, 123 archive), ngày **2026-11-26**. Bản máy-đọc được nằm ở [`config/taxonomy.yaml`](../../../config/taxonomy.yaml) — đó là nơi code đọc, không phải file này.

---

## 1. Ba tầng và cách lồng nhau

| Tầng | Cột trong archive | Số giá trị | Quan hệ với tầng trên |
| --- | --- | --- | --- |
| 1 | `categoryid` | **16** | — |
| 2 | `subcategoryid` | **40** | 1 subcategory → **đúng 1** category |
| 3 | `datasetid` | **297** | 1 dataset → **đúng 1** subcategory |

Cả ba quan hệ được kiểm trên toàn bộ 123 archive:

- **0** dataset thuộc nhiều hơn 1 subcategory.
- **0** subcategory thuộc nhiều hơn 1 category.
- **100%** `subcategoryid` có tiền tố `<categoryid>-` — mã của tầng cha nằm ngay trong mã của tầng con, nên quan hệ cha–con **đọc được từ chuỗi mã** mà không cần tra bảng.

Hệ quả cho code: **lọc tầng sâu tự động lọc tầng nông**. Ép `DATASET=model109` tức là còn lại đúng một category (`model`) và một subcategory (`model-mlai-models`) — không cần kiểm tra giao rỗng giữa các tầng.

---

## 2. Độ phủ theo scope

Đây là con số quan trọng nhất khi dùng ba tầng làm knob: **một tầng sâu không có ở mọi scope**.

| Tầng | Số scope tối thiểu | Trung vị | Tối đa | Có ở **mọi** scope? |
| --- | --- | --- | --- | --- |
| `categoryid` | 10 | — | 41 | **4 / 16** (`analyst`, `model`, `news`, `other`) |
| `subcategoryid` | 6 | 25 | 41 | **1 / 40** |
| `datasetid` | 1 | 10 | 38 | **0 / 297** |

Chi tiết `categoryid` (số scope trên 41):

| category | scope | category | scope |
| --- | --- | --- | --- |
| `imbalance` | 10 | `sentiment` | 30 |
| `insiders` | 11 | `fundamental` | 38 |
| `option` | 12 | `pv` | 39 |
| `earnings` | 18 | `institutions` | 39 |
| `macro` | 18 | `risk` | 39 |
| `socialmedia` | 22 | `analyst` | 41 |
| `shortinterest` | 25 | `other` | 41 |
| | | `news` | 41 |
| | | `model` | 41 |

**19 dataset chỉ có ở đúng 1 scope.** Ép một dataset như vậy là hợp lệ với đúng một thị trường, và sẽ chết ở mọi scope còn lại.

---

## 3. GROUP field và ba tầng

Chỉ **8 dataset** mang GROUP field: `pv30`, `pv1`, `pv13`, `pv20`, `pv29`, `model10`, `other455`, `pv17`.

Hệ quả: **ép `DATASET` vào một dataset không thuộc tám này thì không còn group operator** trong expression sinh ra — nhánh group tắt hoàn toàn, chứ không phải "group rỗng". Đây là hành vi đúng, không phải rò rỉ: GROUP field là một field của catalog, nên nó chịu cùng bộ lọc với field khác.

Ba tầng có ảnh hưởng lên group khác nhau: `THEME_FIELD` lọc theo category (group lấy category của field expression đang đọc), `SUB_CATEGORY` và `DATASET` lọc trực tiếp trên cột của chính row group.

---

## 4. Cách sinh lại snapshot

```python
from collections import defaultdict
from pathlib import Path

from Functions.catalog.snapshot_cache import CatalogCache

root = Path("cache")
cat2sub = defaultdict(set)
sub2ds = defaultdict(set)
cache = CatalogCache(root=root)

for scope in sorted(p.name for p in root.iterdir() if p.is_dir()):
    for field_type in ("MATRIX", "VECTOR", "GROUP"):
        path = root / scope / field_type.lower() / "meta.json"
        if not path.exists():
            continue
        region, delay, universe = scope.split("_")
        snapshot = cache.open({"region": region, "delay": int(delay),
                               "universe": universe}, field_type)
        for col, sink in (("categoryid", cat2sub), ("subcategoryid", sub2ds)):
            for value in set(snapshot.column(col)):
                sink[value].add(value)
```

Script đầy đủ của dự án: `tests/_snapshot_draw.py` chụp phần numerics của draw; phần taxonomy sinh `config/taxonomy.yaml`.

Số liệu đổi khi cache được fetch lại (tối đa 15 ngày, xem `CATALOG_MAX_AGE_SECONDS` trong `Functions/constants.py`).

---

## 5. Liên quan

- [`categoryid.md`](categoryid.md) — bảng chi tiết 16 category, phân phối theo field type
- [`data-description.md`](data-description.md) — cấu trúc scope và archive
- [`config/taxonomy.yaml`](../../../config/taxonomy.yaml) — snapshot máy-đọc được, nơi code đọc
