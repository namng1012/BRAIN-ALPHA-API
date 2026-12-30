# Chưa chốt: lấy mẫu ngẫu nhiên Data Field

> **Tài liệu này đã được tách.** Phần **đo thật** (số đo trên API, kết quả cache) nằm ở `research/results/data-field-sampling-measurements.md`. Phần **cách làm đã chốt** (pipeline đang chạy, eligibility, reproducibility) nằm ở `research/methodology/data-field-sampling.md`. Phần **chưa chốt** (bias hai chiều, phân phối mẫu, quyết định còn mở) nằm ở `research/concept/data-field-sampling-open-questions.md`.

Ngữ cảnh: [platform/data-description.md](../../../platform/catalog/data-description.md) mô tả cấu trúc catalog của BRAIN.

Phạm vi: **chỉ về data**. Chưa đụng tới cách dựng alpha expression hay cách simulate.

---
## 1. Bias hai chiều của "field chưa ai dùng" — quyết định nghiên cứu, chưa chốt

25 549 field có `userCount = alphaCount = 0`. **Code hiện tại giữ tất cả.**

- **Giữ** → không gian khám phá tối đa; tránh chọn field *đã biết là tốt* → selection bias theo hướng ngược (có thể thiên về field *tệ*).
- **Bỏ** → field đã từng được compile & backtest thành công → tỉ lệ lỗi thấp hơn, **nhưng** field được dùng nhiều thường là field tốt → bias *tăng* khả năng thành công (giống survivorship bias).

Không có lựa chọn nào "đúng" — phải nêu rõ trong paper và báo cáo cả hai chế độ nếu chạy.

---



## 2. Phân phối mẫu: 4 phương án (chưa chốt)

**Hiện tượng lệch — đã đo:**


| Mức tập trung                                    | Kết quả                                   |
| ------------------------------------------------ | ----------------------------------------- |
| Dataset lớn nhất (`pv87` — "Aggregated dataset") | 6 666 field = **8.8 %**                   |
| Top 5 dataset                                    | 22.6 %                                    |
| Top 10 dataset                                   | 35.0 %                                    |
| Top 20 dataset                                   | 52.3 %                                    |
| Top 50 dataset                                   | 77.0 %                                    |
| Top 100 dataset                                  | 92.3 %                                    |
| HHI theo dataset                                 | 0.0216 → **hiệu dụng 46.3 / 286** dataset |
| HHI theo category                                | 0.1799 → **hiệu dụng 5.56 / 16** category |


**Bẫy family.** 1 278 id prefix, nhưng top 5 prefix đã chiếm 12 972 field: `pv87` 6 666 · `anl15` 2 538 · `fnd28` 2 209 · `anl10` 2 148 · `mdl264` 2 038. Field cùng prefix là **biến thể của cùng một khái niệm** (`anl10`/`anl15` = analyst forecast các kỳ khác nhau; `pv87` = 6 666 field cùng họ Price Volume).

Nếu uniform trên field, 3 field có thể ra 3 thành viên cùng họ → thực chất chỉ **1 feature độc lập**, không phải 3. Đây là lỗi thiết kế reviewer rất dễ chỉ ra, nên phải xử lý tường minh chứ không hy vọng nó hiếm xảy ra.


|                                     | Cách làm                                              | Đặc tính                                                                                                                             | Khi nào dùng                                 |
| ----------------------------------- | ----------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------ | -------------------------------------------- |
| **A. Uniform field**                | `choice` trên N id eligible                           | Đơn giản; nhưng **Model + Analyst ≈ 47 %** → thực chất là *Model-heavy baseline*; P(cả 3 cùng dataset) ≤ 0.19 % (bound: max p × HHI) | null baseline trung thực — **luôn nên chạy** |
| **B. Stratified theo category**     | 16 nhóm, mỗi nhóm 1 field                             | Ép đa dạng ngữ nghĩa                                                                                                                 | baseline có kiểm soát                        |
| **C. Hai tầng: dataset → field**    | chọn dataset uniform (286) rồi field uniform trong đó | Mỗi dataset đóng góp 1 dataset; frame phẳng hơn A nhiều                                                                              | trả lời "dataset nào đáng khai thác"         |
| **D. Cluster-aware (1 per family)** | gom theo id prefix, mỗi family 1 field                | Đảm bảo 3 feature **thực sự khác nhau**                                                                                              | khi claim "3 independent features"           |


**Code hiện tại chỉ làm A** — `choice(n_rows, replace=False)` trên row của archive. B, C, D chưa có. Đề xuất vẫn là chạy **A (null) + D (có kiểm soát)** song song và luôn báo cáo phân phối category/dataset của các draw. Không thể gọi A là "random feature baseline" mà không nói rõ nó thiên về Model/Analyst.

---



## 3. Quyết định còn mở — CHƯA CHỐT


| #   | Câu hỏi                                                            | Hiện trạng trong code                                                                                                                                                                          |
| --- | ------------------------------------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 1   | Ngưỡng `coverage` bao nhiêu?                                       | `MIN_COVERAGE = 0.8`, dùng `>` cho cả `coverage` lẫn `dateCoverage`. Tài liệu cũ đề xuất `≥ 0.5` cho `coverage` và loại riêng record thiếu `dateCoverage`. **Chưa có lý do sinh học cho 0.8.** |
| 2   | Phương án lấy mẫu?                                                 | Chỉ A (§2). B / C / D chưa có.                                                                                                                                                                 |
| 3   | `type` nào được phép làm alpha input?                              | Cache cả 3. Không có policy type nào ở tầng data. GROUP không phải alpha input nhưng vẫn được lưu.                                                                                             |
| 4   | Field `userCount = alphaCount = 0`?                                | Giữ (§1). Chưa quyết.                                                                                                                                                                          |
| 5   | `MIN_COVERAGE` là 1 số hay tách riêng `coverage` / `dateCoverage`? | Đang dùng chung 1 số. Tác giả có thể muốn `dateCoverage` nghiêm hơn vì nó đo độ sâu lịch sử chứ không phải độ phủ.                                                                             |
| 6   | Bao nhiêu draw để ước lượng phân phối?                             | `main.py` hiện `FIELD_COUNTS = (2, 3)` ⇒ **2 batch** (n=2 và n=3), `ALPHA_COUNT = 45` ⇒ **90 alpha** một lần chạy. Mỗi batch là một lần draw của `n` field, một scope. Vẫn là smoke test, chưa phải nghiên cứu phân phối.                                                  |
| 7   | Cache cũ hơn `CATALOG_MAX_AGE_SECONDS` thì sao?                    | `refetch_stale` quyết định tải lại hay pin. Mặc định `True`. Xem `Functions/constants.py`.                                                                                                         |


---



## 4. Việc cần kiểm tra thêm

- [ ] Ngưỡng 0.8 có làm mất field dùng được không — so sánh tỉ lệ eligible ở 0.5 / 0.6 / 0.7 / 0.8 / 0.9, xem có nhóm nào bị cắt đột ngột. Số đo ở 0.8: MATRIX 400 772, VECTOR 90 299, GROUP 36 732 (xem `../methodology/data-field-sampling.md` §2.1).
- [ ] VECTOR mất 35 % dòng khi nâng ngưỡng 0.7 → 0.8, nhiều hơn MATRIX một nhiều. Cần biết là do `dateCoverage` thấp hay do `coverage` thấp.
- [ ] Mối quan hệ giữa `coverage` và `dateCoverage` (hiện `dateCoverage` thiếu 4.3 % — các record thiếu có tập trung ở category nào không?)
- [ ] 41 subcategory: có subcategory nào "rác" (chứa field không liên quan) không? Ví dụ `other-aiml-data` có 7 800 field — cần xem mẫu để biết đây là dữ liệu gì.
- [ ] Kiểm tra `themes` — có bao nhiêu theme, phân bố ra sao, dùng được làm nhóm ngữ nghĩa thay `category` không?
- [ ] `delay 0` vs `delay 1`: có field nào chỉ tồn tại ở delay 0 không? (đo: `USA/0 − USA/1` = 3 089 field → có). Nội dung có khác nhau không, hay chỉ là tập con?
- [ ] Các universe khác `TOPSP500` có universe nào khác lọc không? `../results/data-field-sampling-measurements.md` §2.2 mới chỉ dò `TOPSP500`.

---



