# Ubuntu / Ollama --- Báo cáo điều tra lỗi và quy trình khắc phục

**Ngày:** 30/12/2026 · **Phạm vi:** Ubuntu, SSH, PCIe/GPU, NVIDIA CUDA, Ollama, RAM/VRAM.

## 1. Kết luận và trạng thái

Server thường xuyên mất SSH, có lúc phải khởi động lại thủ công. Điều tra phát hiện hai vấn đề khác nhau: Wi-Fi mất xác thực và kernel panic do lỗi PCIe fatal liên quan đến thiết bị AMD. Đồng thời driver NVIDIA không phù hợp kernel đang chạy. Hướng xử lý là chuyển sang Ethernet, khôi phục NVIDIA driver, giới hạn Ollama dùng CUDA và quản lý vòng đời model.

  -------------------------------------------------------------------------------------------------------------------------------------------------
  Hạng mục                                                             Trạng thái
  -------------------------------------------------------------------- ----------------------------------------------------------------------------
  Wi-Fi handshake timeout                                              Đã phát hiện; chuyển Ethernet theo trao đổi

  Kernel panic GHES/PCIe                                               Đã xác nhận bằng pstore

  AMD compute timeout khi llama-server chạy                            Đã xác nhận bằng pstore

  Nguyên nhân vật lý chính xác (card, slot, nguồn, firmware, driver)   Chưa xác định

  NVIDIA driver/CUDA                                                   Đã khôi phục theo kết quả người dùng báo

  Ollama NVIDIA-only, Flash Attention, q4_0                            Đã thấy cấu hình trên đĩa; chưa có kết quả kiểm tra môi trường runtime mới

  Inference và giải phóng VRAM sau thay đổi                            Chưa có kết quả đo thực tế

  Ổn định dài hạn                                                      Chưa xác nhận

  Nâng cấp ollama_maintenance.sh                                       Đề xuất, chưa sửa script
  -------------------------------------------------------------------------------------------------------------------------------------------------

## 2. Môi trường của sự cố

-   Ubuntu 24.04, kernel `7.0.0-44-generic`, dual Xeon Platinum 8171M (104 logical CPUs).
-   NVIDIA Tesla V100-SXM2-16GB, PCI `86:00.0`, compute capability 7.0; AMD Radeon Polaris12, PCI `3b:00.0` và audio function `3b:00.1`.
-   Client LAN `192.168.1.22`; server Wi-Fi cũ `192.168.1.23`; Ethernet mới `192.168.1.24`.
-   Ollama chạy qua systemd, model store `/home/ollama-models`.
-   Các giá trị này chỉ mô tả máy gặp sự cố. Khi áp dụng cho máy khác phải tự phát hiện phần cứng, kernel, interface, model và service.

## 3. Bước 1 --- Phân biệt mất mạng với treo hệ điều hành

Từ client, kiểm tra kết nối có giới hạn:

``` bash
ping -c 4 192.168.1.24
nc -vz -w 3 192.168.1.24 22
ssh -o ConnectTimeout=5 -o ConnectionAttempts=1 USER@192.168.1.24
```

Nếu SSH không vào được, kiểm tra trực tiếp console hoặc BMC nếu có. Ping thất bại không tự chứng minh kernel panic; ping thành công cũng không chứng minh SSH hoạt động. Không spam SSH, không tự động reboot khi chưa thu thập bằng chứng.

Trên server:

``` bash
ip -br addr
ip route
nmcli device status
systemctl status ssh --no-pager
sudo ss -ltnp 'sport = :22'
sudo journalctl -u ssh -b -n 100 --no-pager
sudo journalctl -k -b --no-pager | grep -Ei 'wlp|handshake|deauth|link.*down'
```

Log cũ có `Reason: 15=4WAY_HANDSHAKE_TIMEOUT` trên `wlp94s0`. Đây là lỗi xác thực Wi-Fi, có thể làm mất SSH mà không cần hệ điều hành treo.

### Khắc phục mạng

Cắm Ethernet, kiểm tra IP và kết nối SSH qua IP mới trước khi tắt Wi-Fi. Thực hiện từ console hoặc phiên Ethernet đã kiểm tra, tránh tự cắt phiên SSH duy nhất.

``` bash
nmcli device status
ip route
sudo nmcli radio wifi off
ip route
```

Kết quả đã ghi nhận: `default via 192.168.1.1 dev eno1np0 src 192.168.1.24`. Kết nối lại qua IP mới. Có thể bật lại Wi-Fi bằng `sudo nmcli radio wifi on` nếu cần rollback. Nên dùng DHCP reservation nếu muốn IP ổn định.

## 4. Bước 2 --- Kiểm tra lịch sử boot và tài nguyên

``` bash
sudo journalctl --list-boots
sudo journalctl -b -1 -n 80 --no-pager
sudo journalctl -k -b -1 --no-pager | grep -Ei 'panic|oom|watchdog|hardware error|amdgpu|nvrm|xid|nvme'
last -x | head -30
free -h
df -h
lsblk
```

Journal cho thấy nhiều phiên boot kết thúc bất thường trong 23--29/12. Journal cuối phiên có thể chỉ chứa tác vụ định kỳ vì kernel chết trước khi flush log.

### Kiểm tra sysstat tại thời điểm sự cố 29/12

``` bash
ls -lh /var/log/sysstat/
sar -u -f /var/log/sysstat/sa29 -s 14:00:00 -e 14:40:00
sar -r -f /var/log/sysstat/sa29 -s 14:00:00 -e 14:40:00
sar -W -f /var/log/sysstat/sa29 -s 14:00:00 -e 14:40:00
sar -q -f /var/log/sysstat/sa29 -s 14:00:00 -e 14:40:00
sar -d -p -f /var/log/sysstat/sa29 -s 14:00:00 -e 14:40:00
```

  Chỉ số                         Kết quả ghi nhận
  ------------------------------ -----------------------------
  CPU idle trung bình            82.98%
  RAM used trung bình            15.66%
  Swap in/out                    0
  Load average 1 phút            18.50 trên 104 logical CPUs
  Blocked tasks                  0
  NVMe utilization tại các mẫu   Khoảng 0.12%

Không thấy dấu hiệu quá tải CPU, RAM, swap hoặc I/O tại các mẫu thu được. Không loại trừ spike giữa hai mẫu hoặc lỗi phần cứng đột ngột. Trên máy khác thay file ngày và khung giờ tương ứng; nếu sysstat chưa thu thập trước sự cố thì không thể tái tạo lịch sử.

### Kiểm tra ổ đĩa

``` bash
sudo smartctl --scan
sudo smartctl -a /dev/nvme0n1
```

Theo kết quả đã trao đổi, Toshiba XG4 512GB SMART passed, media errors 0, error log entries 0, nhiệt độ 50°C, percentage used 20%, unsafe shutdowns 762 và từng có 601 phút ở ngưỡng nhiệt critical. Không có bằng chứng ổ đĩa là nguyên nhân trực tiếp; cần backup và theo dõi nhiệt. SMART passed không bảo đảm ổ hoàn toàn khỏe. Không chạy sửa filesystem trên phân vùng đang mount.

## 5. Bước 3 --- Tìm bằng chứng kernel panic trong pstore

Đây là bước quyết định. pstore có thể lưu dữ liệu kernel panic qua reboot ngay cả khi journald không kịp ghi.

``` bash
sudo ls -la /sys/fs/pstore
sudo find /var/lib/systemd/pstore -type f -ls
sudo grep -aRinE 'panic|lockup|Oops|BUG:|Call Trace|watchdog|amdgpu|timeout|hardware error|nvme|hung task|general protection' /var/lib/systemd/pstore/
```

Nếu có log, lưu bản sao trước khi dọn log hệ thống. Không xóa pstore trong giai đoạn điều tra.

Bốn nhóm pstore khác nhau được ghi nhận (không đếm trùng các fragment và `dmesg.txt` tổng hợp):

  Nhóm                  Ngày fragment
  --------------------- ---------------
  7722215283967918083   23/12
  7722527266097332229   23/12
  7724434746972831749   29/12
  7724627006888869892   29/12

Các nhóm đều chứa fatal GHES panic. Nhiều nhóm có chuỗi lỗi AMD compute timeout trước panic. Ví dụ nhóm cuối:

``` text
amdgpu 0000:3b:00.0: ring comp_1.1.0 timeout
Process llama-server pid 19813 thread llama-server pid 19813
GPU reset begin!
VRAM is lost due to GPU reset!
GPU reset(1) succeeded!
Hardware error from APEI Generic Hardware Error Source: 1
 event severity: fatal
 section_type: PCIe error
Kernel panic - not syncing: GHES: Fatal hardware error
```

Ở các nhóm khác, PCIe report chỉ rõ `0000:3b:00.0`, vendor `0x1002`, device `0x699f`, và function `3b:00.1` vendor `0x1002`, device `0xaae0`.

### Phân tích nguyên nhân

``` text
LLM compute trên AMD (đã thấy llama-server trong log)
  -> AMD compute ring timeout
  -> driver reset GPU, mất VRAM
  -> firmware báo PCIe fatal qua APEI/GHES
  -> kernel panic
  -> hệ điều hành không phục vụ SSH
```

Đây là chuỗi quan sát ở nhiều sự cố, không phải chứng minh card AMD hỏng vật lý hoặc Ollama là tiến trình cha của mọi llama-server. GHES là cơ chế firmware báo lỗi phần cứng cho hệ điều hành. Không nên vô hiệu hóa GHES/AER hoặc panic để che lỗi. Wi-Fi là vấn đề riêng.

## 6. Bước 4 --- Kiểm tra GPU và NVIDIA driver

``` bash
uname -r
lspci -nnk | grep -A3 -Ei 'VGA|3D controller|Display controller|Audio device'
nvidia-smi
lsmod | grep -E 'nvidia|amdgpu'
dkms status
modinfo -F version nvidia
apt-cache policy nvidia-driver-580-server nvidia-dkms-580-server
```

Trước sửa: driver NVIDIA 570 có module cho kernel 6.17 nhưng không có module phù hợp kernel 7.0 đang chạy theo trao đổi. Vì vậy cần sửa driver trước khi ép Ollama dùng NVIDIA.

### Kiểm tra phương án cài trước khi thực hiện

``` bash
sudo apt update
apt-cache policy nvidia-driver-580-server nvidia-dkms-580-server linux-headers-$(uname -r)
apt-get -s install nvidia-driver-580-server nvidia-dkms-580-server linux-headers-$(uname -r)
```

Các mô phỏng đã thực hiện với `linux-modules-nvidia-580-server-$(uname -r)` cho thấy dependency phức tạp. Một mô phỏng loại bỏ DKMS còn kéo thêm kernel Oracle/VMware ngoài nhu cầu (31 gói mới, 16 gói bị loại bỏ). Vì vậy không áp dụng mù quáng lệnh mô phỏng đó. `apt-get -s` không cài gì.

### Phương án đã dùng trên server cụ thể

``` bash
sudo apt install nvidia-driver-580-server nvidia-dkms-580-server linux-headers-$(uname -r)
dkms status
```

Theo trao đổi, các gói 570 xung đột được thay thế và DKMS build thành công cho hai kernel. Reboot đã được thực hiện để nạp driver mới. Chỉ reboot trong maintenance window sau khi dừng workload, có console/đường truy cập dự phòng.

``` bash
sudo reboot
# Sau khi kết nối lại:
uname -r
nvidia-smi
dkms status
nvcc --version
```

Kết quả đã báo: NVIDIA 580.196.11, V100 16GB, 44°C, 28W, ECC uncorrected 0, Xorg khoảng 4 MiB; CUDA Toolkit 12.8.93. CUDA Version hiển thị bởi `nvidia-smi` là mức tương thích driver, không phải phiên bản toolkit đã cài. V100 là Volta/sm70; ưu tiên runtime hỗ trợ sm70, không mặc định CUDA 13 toolkit phù hợp. Ollama thường mang runtime riêng, không nhất thiết cần nvcc.

**Máy khác:** không hardcode driver 580 hoặc dùng driver open kernel module cho V100. Chọn driver tương thích GPU/kernel, xem `ubuntu-drivers devices` và mô phỏng apt trước. Nếu DKMS lỗi, kiểm tra headers, build log, Secure Boot/MOK; không purge hàng loạt hoặc đổi kernel tùy tiện.

## 7. Bước 5 --- Cấu hình Ollama chỉ dùng NVIDIA

Mục tiêu là ngăn Ollama chọn AMD ROCm/Vulkan, không vô hiệu hóa AMD toàn hệ thống. Kiểm tra service trước:

``` bash
ollama --version
nvidia-smi -L
systemctl cat ollama.service
systemctl show ollama.service -p MainPID -p DropInPaths -p NeedDaemonReload
```

Các biến cấu hình:

  ------------------------------------------------------------------------------------------------------
  Biến                                Mục đích
  ----------------------------------- ------------------------------------------------------------------
  CUDA_VISIBLE_DEVICES=0              Chỉ cho CUDA thấy GPU index 0

  ROCR_VISIBLE_DEVICES=-1             Yêu cầu ẩn ROCm GPU; kiểm tra hỗ trợ phiên bản

  OLLAMA_VULKAN=0                     Tắt Vulkan trong Ollama

  GGML_VK_VISIBLE_DEVICES=-1          Yêu cầu ẩn thiết bị Vulkan của GGML; phụ thuộc backend/phiên bản
  ------------------------------------------------------------------------------------------------------

Với nhiều NVIDIA GPU, dùng danh sách index hoặc UUID phù hợp; UUID ổn định hơn qua reboot. Các biến không bảo đảm CPU fallback bị cấm và không ngăn tiến trình ngoài Ollama sử dụng AMD. Cần kiểm tra runtime.

### Cách cấu hình từ đầu (systemd)

Kiểm tra các drop-in hiện có, sao lưu file cần sửa và tránh tạo cấu hình trùng. Nếu đã có `override.conf` chứa đúng bốn biến thì không cần tạo thêm. Ví dụ trên máy chưa cấu hình:

``` bash
sudo mkdir -p /etc/systemd/system/ollama.service.d
sudoedit /etc/systemd/system/ollama.service.d/90-nvidia-only.conf
```

Nội dung file:

``` ini
[Service]
Environment="CUDA_VISIBLE_DEVICES=0"
Environment="ROCR_VISIBLE_DEVICES=-1"
Environment="OLLAMA_VULKAN=0"
Environment="GGML_VK_VISIBLE_DEVICES=-1"
```

Dừng/pause client và workload trước khi restart:

``` bash
sudo systemctl daemon-reload
sudo systemctl restart ollama
systemctl is-active ollama
```

Nếu thất bại, khôi phục đúng bản sao file đã sửa hoặc xóa riêng drop-in vừa tạo nếu trước đó không tồn tại, daemon-reload và restart lại. Không xóa toàn bộ thư mục drop-in.

## 8. Bước 6 --- Flash Attention và KV Cache

File hiện có `zz-kv-cache.conf`:

``` ini
[Service]
Environment="OLLAMA_FLASH_ATTENTION=1"
Environment="OLLAMA_KV_CACHE_TYPE=q4_0"
```

Flash Attention có thể giảm chi phí bộ nhớ attention; KV cache quantization giảm VRAM khi context dài. `q8_0` là phương án cân bằng chất lượng/bộ nhớ; `q4_0` tiết kiệm hơn nhưng có thể giảm chất lượng. Giữ q4_0 theo cấu hình người dùng. Không mặc định mọi model/backend/GPU đều hỗ trợ. Chỉ thay đổi khi cần, benchmark chất lượng và kiểm tra inference. KV cache khác quantization trọng số model.

## 9. Bước 7 --- Xác minh không cần bật logging

Log Ollama thu được chỉ từ 20/12, có `OLLAMA_FLASH_ATTENTION:false`, `OLLAMA_VULKAN:true`, và CUDA V100. Đây là log cũ, không phản ánh cấu hình mới. `systemctl cat` ngày 30/12 cho thấy `override.conf`, `zz-kv-cache.conf`, `zz-models-path.conf` và `zz-no-logging.conf` đã tồn tại. File logging chứa:

``` ini
[Service]
Environment="OLLAMA_DEBUG=0"
StandardOutput=null
StandardError=null
```

Giữ nguyên logging off theo yêu cầu. Lưu ý stdout/stderr bị bỏ, bao gồm lỗi ứng dụng. Kernel journal/pstore độc lập với thiết lập này, nhưng khả năng lưu còn phụ thuộc cấu hình hệ thống.

Kiểm tra trực tiếp môi trường tiến trình (chỉ in biến cần thiết):

``` bash
pid=$(systemctl show -p MainPID --value ollama.service)
if [[ $pid =~ ^[1-9][0-9]*$ ]]; then
  sudo cat "/proc/$pid/environ" | tr '\0' '\n' | grep -E '^(CUDA_VISIBLE_DEVICES|ROCR_VISIBLE_DEVICES|OLLAMA_VULKAN|GGML_VK_VISIBLE_DEVICES|OLLAMA_FLASH_ATTENTION|OLLAMA_KV_CACHE_TYPE|OLLAMA_KEEP_ALIVE)='
fi
systemctl show ollama.service -p MainPID -p StandardOutput -p StandardError
```

Kiểm tra PID không đổi trong lúc đọc. Giá trị kỳ vọng: bốn biến NVIDIA-only như trên, Flash Attention=1, KV Cache=q4_0. Không in toàn bộ environment vì có thể chứa bí mật. Môi trường đúng mới chỉ xác nhận cấu hình, không xác nhận backend đã thực thi.

### Test inference

``` bash
ollama list
# Thay MODEL bằng tên chính xác của model nhỏ đã có sẵn:
ollama run MODEL "Reply with OK."
ollama ps
nvidia-smi
nvidia-smi --query-compute-apps=pid,process_name,used_memory --format=csv
```

Kỳ vọng: inference thành công, `ollama ps` có GPU offload, tiến trình runner NVIDIA xuất hiện và VRAM tăng. `100% GPU` nghĩa là model được offload hoàn toàn theo báo cáo Ollama, không có nghĩa GPU utilization luôn 100%. Nếu model chạy CPU hoặc partial offload, kiểm tra VRAM, context, backend và driver. Không tự tải model lớn để test. Chưa có kết quả test mới được cung cấp nên không đánh dấu đã pass.

## 10. Bước 8 --- Giải phóng RAM và VRAM an toàn

Ollama có thể giữ model trong bộ nhớ sau request để tăng tốc request tiếp theo. Đây không nhất thiết là memory leak. Không nhầm VRAM GPU với RAM hệ thống, page cache hay dung lượng model trên ổ đĩa.

``` bash
ollama ps
free -h
nvidia-smi
# Chỉ khi đã xác nhận không có request phụ thuộc model:
ollama stop MODEL
ollama ps
free -h
nvidia-smi
```

`ollama stop` unload model, không xóa model khỏi disk. Không dùng `ollama rm` để giải phóng VRAM. `ollama ps` liệt kê model loaded, không chứng minh model idle; cần pause request mới và xác nhận client/workload đã kết thúc.

Nếu gọi API, có thể yêu cầu unload sau request bằng `keep_alive: 0`, hoặc unload model đã idle bằng request generate với prompt rỗng và `keep_alive: 0`:

``` bash
curl -fsS --max-time 30 http://127.0.0.1:11434/api/generate \
  -H 'Content-Type: application/json' \
  -d '{"model":"MODEL","prompt":"","keep_alive":0,"stream":false}'
```

Có thể thiết lập `OLLAMA_KEEP_ALIVE=5m` hoặc thời gian khác tùy workload; không ép unload mỗi request nếu đang chạy batch. Nếu cần giải phóng toàn bộ model, thực hiện tuần tự trên các model đã xác nhận idle. VRAM không nhất thiết về 0 vì display/driver và ứng dụng khác. Linux page cache được kernel tự thu hồi khi cần; không dùng `drop_caches`, `swapoff`, GPU reset hoặc kill -9 như quy trình thường xuyên. Restart Ollama chỉ là phương án cuối khi unload thất bại và đã xác nhận maintenance window.

## 11. Theo dõi và tiêu chí xác nhận đã fix

Theo dõi trong ít nhất 48--72 giờ và qua các workload đại diện (đề xuất, chưa thực hiện). Kiểm tra thủ công, không polling SSH liên tục:

``` bash
uptime
systemctl is-active ollama
nvidia-smi
ollama ps
free -h
sudo journalctl -k -b --no-pager | grep -Ei 'amdgpu|hardware error|GHES|AER|NVRM|Xid|panic|oom'
sudo find /var/lib/systemd/pstore -type f -ls
```

-   Không phát sinh kernel panic/pstore mới hoặc PCIe fatal.
-   SSH qua Ethernet ổn định trong workload thực tế.
-   NVIDIA inference thành công; không có AMD compute timeout mới.
-   Model unload thành công, VRAM giảm tương ứng, không ảnh hưởng client khác.
-   Không thay đổi model store hoặc logging ngoài yêu cầu.

Nếu vẫn panic sau khi cô lập Ollama, kiểm tra tiến trình khác dùng AMD, PCIe link, nguồn, nhiệt, firmware/BIOS, BMC SEL nếu có. Cân nhắc cô lập vật lý AMD hoặc driver ở maintenance window có console dự phòng, sau khi xác nhận AMD không cần cho display/boot. Không blacklist hoặc tháo GPU khi đang chạy. Cấu hình NVIDIA-only là giảm rủi ro, chưa phải chứng minh đã sửa lỗi phần cứng.

## 12. Tích hợp vào ollama_maintenance.sh (đề xuất)

Script V4 hiện có menu kiểm tra disk/log, dọn log, tắt/bật logging, migrate model store. Nó source `brain_server.sh` ngay đầu file, phụ thuộc các hàm readiness/BRAIN và có đường dẫn model cố định. Chưa có menu GPU isolation hoặc unload model riêng. Không sửa script trong báo cáo này.

Đề xuất bổ sung:

1.  Menu NVIDIA-only: phát hiện GPU bằng nvidia-smi, chọn index/UUID, kiểm tra xung đột drop-in, backup, apply, verify runtime, rollback nếu lỗi.
2.  Menu memory cleanup: hiển thị loaded model, RAM/VRAM trước và sau, xác nhận idle, unload từng model qua CLI/API; không restart mặc định.
3.  Mở rộng inspect: GPU/driver, nhiệt, VRAM, RAM/swap, effective environment, model list; logging off không được coi là lỗi.
4.  Tách tính năng GPU/memory khỏi BRAIN nếu BRAIN không có. Giữ nguyên cơ chế pause/restore BRAIN khi có và cần thiết. Không tự khởi động BRAIN vốn đang dừng chỉ vì thao tác GPU.
5.  Mở rộng `save_override()` để hỗ trợ file GPU riêng: hàm hiện tại chỉ nhận nội dung logging hoặc model path đã biết, không được tái sử dụng mù quáng cho GPU. Giữ rollback và không ghi đè file chứa thiết lập khác.
6.  Không dùng menu clean_logs trong điều tra panic: chức năng hiện tại truncate syslog và vacuum journal toàn hệ thống, có thể mất bằng chứng. Backup hiện tại chỉ lấy 5000 journal entries, không phải archive đầy đủ.
7.  Kiểm thử không phá hủy: `bash -n ollama_maintenance.sh`, mock systemctl/nvidia-smi/Ollama API, test single/multi GPU, thiếu driver, xung đột drop-in, rollback, model đang bận, BRAIN không tồn tại. Không thực hiện thao tác thật trong test tự động.

## 13. Nguồn và giới hạn

-   `Pasted text(1).txt`: lịch sử boot và journal cuối phiên.
-   `Pasted text(2).txt`: sysstat CPU/RAM/swap/load/disk.
-   `Pasted text(3).txt`: pstore, bốn nhóm kernel panic, AMD ring timeout và GHES PCIe fatal.
-   `Pasted text(4).txt`, `Pasted text(5).txt`: apt policy và mô phỏng dependency driver (không phải log cài đặt thực tế).
-   `ollama_maintenance.sh` V4: mã nguồn hiện tại, menu và cơ chế backup/rollback.
-   Kết quả SMART, Ethernet, cài driver thành công và cấu hình systemd lấy từ trao đổi trước đó; không có đầy đủ raw output cho tất cả các bước trong các file trên.

Báo cáo tái dựng quá trình điều tra từ dữ liệu được cung cấp, không phải biên bản kiểm thử trực tiếp trên server. Các lệnh bổ sung là runbook đề xuất cho lần sau; không khẳng định chúng đều đã chạy. Không có dữ liệu xác nhận uptime dài hạn, inference sau cấu hình mới hoặc VRAM sau unload.
