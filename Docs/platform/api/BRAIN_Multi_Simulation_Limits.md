# WorldQuant BRAIN — Multi-Simulation Limits

> **Ngày tổng hợp:** 08/12/2026  
> **Phạm vi:** Regular Alpha, Multi-Simulation qua BRAIN API, tài khoản Consultant.  
> **Trạng thái:** Tổng hợp cuộc điều tra trước; chưa xác nhận trực tiếp trên tài khoản BRAIN hiện tại.

## 1. Kết luận nhanh

| Thông số | Giá trị được báo cáo | Mức xác nhận |
|---|---:|---|
| Multi-Simulation đồng thời | 8 batch | Bản mirror tài liệu BRAIN |
| Alpha tối đa mỗi batch | 10 | Bản mirror tài liệu BRAIN/API |
| Alpha tối thiểu mỗi multi-batch | 2 | Bản mirror tài liệu API |
| Alpha nằm trong 8 batch đầy đủ | 80 | Suy ra từ 8 × 10 |
| GLB — cấu hình thận trọng | 4 batch × 4 Alpha | Community implementation, không phải hard limit |
| GLB — kích thước batch được báo cáo hỗ trợ | 10 Alpha | Community implementation `wqb_cli` |

**Không đồng nhất số Alpha được gửi trong các batch với số Alpha được xử lý thực sự đồng thời.** Chưa xác nhận quota tài nguyên riêng theo Region hoặc quyền truy cập theo cấp tài khoản.

## 2. Bảng theo Region

Các giá trị dưới đây là **cấu hình tham khảo**, không phải bảng hard limit chính thức theo từng Region. Các dòng Non-GLB được suy ra từ giới hạn chung; chưa được kiểm thử độc lập.

| Region | Batch đồng thời tham khảo | Alpha/batch tham khảo | Tổng Alpha chứa trong batch | Hard limit riêng theo Region |
|---|---:|---:|---:|---|
| USA | 8 | 10 | 80 | UNKNOWN |
| EUR | 8 | 10 | 80 | UNKNOWN |
| ASI | 8 | 10 | 80 | UNKNOWN |
| CHN | 8 | 10 | 80 | UNKNOWN |
| IND | 8 | 10 | 80 | UNKNOWN |
| HKG | 8 | 10 | 80 | UNKNOWN |
| KOR | 8 | 10 | 80 | UNKNOWN |
| TWN | 8 | 10 | 80 | UNKNOWN |
| JPN | 8 | 10 | 80 | UNKNOWN |
| GBR | 8 | 10 | 80 | UNKNOWN |
| DEU | 8 | 10 | 80 | UNKNOWN |
| AMR | 8 | 10 | 80 | UNKNOWN |
| GLB | 4 | 4 | 16 | UNKNOWN |

Danh sách Region trên được giữ theo cuộc điều tra trước, không xác nhận tất cả đều khả dụng trên tài khoản hiện tại. Không cộng quota của các Region thành tổng quota tài khoản khi chưa có bằng chứng quota độc lập.

## 3. Trường hợp GLB

- `brain_agent`: cấu hình tham khảo 4 batch đồng thời, mỗi batch 4 Alpha.
- `wqb_cli`: cuộc điều tra trước ghi nhận hỗ trợ batch REGULAR tối đa 10 Alpha, bao gồm GLB.
- Hai thông tin không nhất thiết mâu thuẫn: cấu hình vận hành thận trọng khác với giới hạn kích thước request.
- Chưa chứng minh GLB có hard limit 4 batch hoặc 4 Alpha/batch; cũng chưa chứng minh GLB có thể chạy ổn định 8 × 10 trên mọi tài khoản.

## 4. Multi-Simulation mechanics

Theo các bản mirror được dẫn trong cuộc điều tra trước, một multi-batch là một request chứa nhiều simulation objects; các Alpha con được xử lý tuần tự trong batch. Chi tiết scheduling nội bộ hiện hành chưa được xác minh trực tiếp.

### Settings trong cùng batch

| Setting | Có thể khác nhau giữa các Alpha? |
|---|---|
| Region | Không |
| Delay | Không |
| Language | Không |
| Instrument Type | Không |
| Simulation Type | Không |
| Universe | Có |
| Neutralization | Có |
| Decay | Có |
| Truncation | Có |
| Expression | Có |

Nguồn: mirror tài liệu API được dẫn ở mục 8. Các ràng buộc trên cần đối chiếu lại với API hiện hành nếu sử dụng trong production. Multi-Simulation được báo cáo yêu cầu quyền `MULTI_SIMULATION`.

## 5. Cấu hình scheduler tham khảo

```python
# (concurrent_batches, alphas_per_batch)
# Community-derived defaults; NOT verified per-region hard limits.
MULTI_SIMULATION_CONFIG = {
    "USA": (8, 10),
    "EUR": (8, 10),
    "ASI": (8, 10),
    "CHN": (8, 10),
    "IND": (8, 10),
    "HKG": (8, 10),
    "KOR": (8, 10),
    "TWN": (8, 10),
    "JPN": (8, 10),
    "GBR": (8, 10),
    "DEU": (8, 10),
    "AMR": (8, 10),
    "GLB": (4, 4),
}
```

**Khuyến nghị:** đặt giới hạn đồng thời chung ở tầng scheduler; không mặc định mỗi Region có semaphore/quota độc lập. Giá trị cấu hình phải có thể thay đổi theo account, permissions và phản hồi server. Nếu cần kiểm chứng, bắt đầu nhỏ rồi tăng trong phạm vi được phép; dừng tăng khi gặp thông báo giới hạn và tuân thủ `Retry-After`.

## 6. Xử lý lỗi

| Phản hồi / lỗi | Hành động đề xuất |
|---|---|
| `CONCURRENT_SIMULATION_LIMIT_EXCEEDED` | Chờ batch hiện tại kết thúc; không gửi thêm ngay. |
| `The simulation requires more resources than are available` | Giảm batch size hoặc kiểm tra yêu cầu tài nguyên. |
| `TIMEOUT` | Kiểm tra độ phức tạp, trạng thái job và tài nguyên; không tự động gửi trùng. |
| HTTP 429 | Tuân thủ `Retry-After` nếu có; backoff. |
| HTTP 400 | Kiểm tra payload, settings và nội dung lỗi cụ thể. |

Đây là cách xử lý đề xuất, không phải cam kết rằng mọi Region trả về cùng mã lỗi hoặc thông báo.

## 7. Protocol xác minh thực nghiệm

Mục tiêu: phân biệt giới hạn batch size, concurrency và tài nguyên. Không dùng kết quả Sharpe cho phép thử này.

1. Kiểm tra quyền Multi-Simulation và các Region được cấp trên tài khoản.
2. Với một Region, giữ nguyên Delay, Universe và các settings; dùng các expression đơn giản hợp lệ đã có.
3. Thử một batch nhỏ, sau đó tăng kích thước trong phạm vi được tài liệu cho phép (tối đa 10 theo mirror hiện có).
4. Sau khi batch size được xác nhận, tăng số batch đang hoạt động một cách có kiểm soát, không vượt quota được công bố; ghi nhận phản hồi server.
5. Lặp lại cho GLB và các Region thực sự cần sử dụng. Không suy rộng kết quả từ một tài khoản hay thời điểm sang mọi tài khoản.

### Research log

| Date | Account tier | Region | Universe | Delay | Alpha/batch | Active batches | HTTP/status | Accepted? | Completed? | Notes |
|---|---|---|---|---:|---:|---:|---|---|---|---|
| — | — | — | — | — | — | — | — | — | — | — |

Phân biệt **accepted** (server nhận request) và **completed** (các child simulations hoàn tất). Một lần bị từ chối có thể phản ánh tài nguyên tức thời, không nhất thiết là hard limit cố định.

## 8. Nguồn tham khảo

Các URL sau được giữ từ cuộc điều tra trước; không được kiểm tra lại trong lần tạo file này.

| Nguồn | Loại | Vai trò |
|---|---|---|
| [BRAIN — Multi Alpha Simulation](https://platform.worldquantbrain.com/learn/documentation/consultant-information/multi-alpha-simulation) | Official, yêu cầu truy cập BRAIN | Nguồn ưu tiên để xác minh quota hiện hành |
| [Consultant Simulation Features — mirror](https://github.com/Lovevaishnav0820/brain-mcp-docs/blob/main/multi-alpha-simulation.md) | Public mirror | Giới hạn chung 8 batch, 10 Alpha/batch được báo cáo |
| [WQBrain API Documentation — mirror](https://github.com/farlos3/IQC-2026-Alpla-Research/blob/main/Docs/WQBrain_API.md) | Public mirror | Payload, permissions và các điều kiện multi-batch |
| [brain_agent](https://github.com/HE-Lingfeng/brain_agent) | Community implementation | Cấu hình GLB/Non-GLB tham khảo |
| [wqb_cli](https://github.com/untuitivist/wqb_cli) | Community implementation | Khả năng gửi batch REGULAR, bao gồm GLB |

## 9. Trạng thái evidence cuối cùng

- **MIRROR-SUPPORTED:** 8 Multi-Simulation đồng thời và 10 Alpha tối đa mỗi batch đối với Consultant, theo cuộc điều tra trước.
- **INFERENCE:** 80 Alpha có thể nằm trong 8 batch đầy đủ nếu cả hai giới hạn cùng áp dụng; đây không phải 80 tác vụ tính toán song song.
- **COMMUNITY DEFAULT:** Non-GLB 8 × 10; GLB 4 × 4.
- **UNKNOWN:** Hard limit theo từng Region, quota riêng hay dùng chung giữa các Region, khác biệt giữa các tier tài khoản, tác động của Universe và tải hệ thống.
- **BLOCKER:** Chưa truy cập được tài liệu official yêu cầu đăng nhập và chưa có log thử nghiệm trực tiếp trên tài khoản của người dùng.

**Không nâng cấu hình community thành CURRENT OFFICIAL BRAIN cho đến khi có tài liệu hiện hành hoặc bằng chứng kiểm thử phù hợp.**
