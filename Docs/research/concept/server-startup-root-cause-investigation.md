# Điều tra: server Uvicorn không khởi động được và ổ `/` đầy

Trạng thái: **điều tra xong, không sửa gì**. Mọi lệnh đều chỉ đọc. Token trigger và thông tin đăng nhập đã được lược bỏ khỏi báo cáo.

Nhãn: **CONFIRMED** = có bằng chứng trực tiếp; **SUSPECTED** = có bằng chứng gián tiếp, chưa chứng minh; **UNKNOWN** = chưa có dữ liệu.

## 1. Kiến trúc khởi động thật của server

```
brain-trigger.service (systemd user unit)
  ExecStart=/home/namduy1012/.local/bin/uv run main.py --serve --mail
  WorkingDirectory=/home/namduy1012/Desktop/Brain-Alpha-API
        │
        └─ uv  ──►  python3 main.py --serve --mail        (main.py:1036-1037)
                      └─ TriggerServer().serve(mail=True)
                           ├─ thread daemon: MailTrigger.run_forever()   (server.py:99-105)
                           └─ uvicorn.run(build_app(), host="127.0.0.1", port=8770)
```

- **Chủ sở hữu tiến trình:** về thiết kế là systemd user unit (`Functions/trigger/service.py:15-47`, cài bằng `main.py --install-service`, `main.py:1038-1042`; bật bằng `scripts/install_autostart.sh:59-78`).
- **Đường thứ hai:** `scripts/start_server.sh` chạy `setsid nohup uv run main.py --serve --mail` và ghi `.brain/server.pid` (`start_server.sh:74-76`). Script biết hai nơi (`restart()` kiểm `systemctl --user is-active`, `:114-128`), nhưng `start()` thì **không** kiểm systemd trước khi dựng thêm tiến trình.
- **Hai instance có thể cùng tồn tại: có.** Đây chính là trạng thái hiện tại (mục 5): một instance thủ công đang giữ cổng 8770, unit systemd thì không bind được.
- **File PID cũ / tiến trình mồ côi:** `.brain/server.pid` không thuộc unit; tiến trình thủ công pid 2894423 (uv) / 2894429 (python) còn sống 6h39m, nằm trong scope `app-cursor-1263280.scope`, không phải `brain-trigger.service`.
- **Cổng 8770:** bị chiếm (mục 5). `/health` trả lời được vì instance cũ đang chạy.

## 2. Vì sao systemd báo `Permission denied` / `Result: resources`

Unit đã cài (`~/.config/systemd/user/brain-trigger.service`), đọc bằng `systemctl --user show`:

| Thuộc tính | Giá trị |
|---|---|
| `RestartUSec` | 10s |
| `StartLimitIntervalUSec` / `StartLimitBurst` | 10s / 5 |
| `NRestarts` | **3491** |
| `Result` | **resources** |
| `ExecMainStatus` | 0 (lần cuối; xem dưới) |
| `MemoryMax` | infinity |
| `TasksMax` | 34714 |
| `Delegate` | no |

Journal của unit cho thấy **hai giai đoạn khác nhau**:

**Giai đoạn 1 (CONFIRMED) — Uvicorn không bind được cổng.**

```
Started brain-trigger.service ...
uv[...]: INFO: Started server process [...]
uv[...]: ERROR: [Errno 98] error while attempting to bind on address ('127.0.0.1', 8770): address already in use
uv[...]: INFO: Waiting for application shutdown.
systemd[...]: brain-trigger.service: Main process exited, code=exited, status=3/NOTIMPLEMENTED
systemd[...]: brain-trigger.service: Failed with result 'exit-code'.
```

Đây là lỗi của **ứng dụng/Uvicorn**, không phải của systemd: process chạy được, app khởi động xong, rồi chết vì cổng bận. Lần cuối ghi nhận: `2026-12-17T23:12:46`.

**Giai đoạn 2 (CONFIRMED về hiện tượng, SUSPECTED về nguyên nhân) — systemd không spawn được.**

```
systemd[1899]: brain-trigger.service: Scheduled restart job, restart counter is at 3491.
systemd[1899]: brain-trigger.service: Failed to spawn 'start' task: Permission denied
systemd[1899]: brain-trigger.service: Failed with result 'resources'.
```

Đây là **spawn failure của systemd**, xảy ra *trước khi* `uv`/Uvicorn được exec: không có dòng nào của ứng dụng giữa hai dòng trên. Vì vậy nó khác hẳn giai đoạn 1 (exit-code 3 của Uvicorn), khác một exception của app, và khác `ENOSPC` bình thường (nếu hết đĩa khi fork thì thường là `No space left on device`, không phải `Permission denied`).

Bằng chứng tài nguyên tại thời điểm điều tra:

- `/` còn **0 byte** trống, inode 7% (CONFIRMED) → không dư đĩa.
- `memory.events` của `user@1000.service`: `sock_throttled 120205`, `oom 0`, `max 0` (CONFIRMED). `sock_throttled` tăng nghĩa là **áp lực bộ nhớ đã chạm hạn mức** nhiều lần.
- `free`: swap đã dùng ~26 GB / 30.5 GB (CONFIRMED), RAM hiện tại thoải mái.
- `systemd-run --user --scope true` **lúc điều tra lại thành công** → lỗi là **gián đoạn**, phụ thuộc thời điểm, đúng dấu hiệu của cạn tài nguyên chứ không phải quyền tĩnh.
- AppArmor: chỉ có bản ghi `AUDIT` cho `userns_create` và `DENIED capable sys_admin` trong profile `unprivileged_userns`, không có `DENIED` nào cho việc fork của unit; không kết luận được gì từ đó.

Kết luận: **hết đĩa (CONFIRMED) là một nguyên nhân tài nguyên đang tồn tại**; áp lực bộ nhớ/swap là giả thuyết cạnh tranh cho cùng thông điệp `Permission denied` + `resources`. Errno chính xác của kernel là **UNKNOWN** (không truy được vì dmesg không ghi lại lúc đó).

## 3. Vì sao đếm tới 3486 lần restart

- `Restart=always` + `RestartSec=10` (`service.py:24-25`) → cứ mỗi 10 s một lần thử, vô hạn.
- `StartLimitIntervalSec` mặc định là 10 s, và `RestartSec` cũng 10 s: mỗi lần restart nằm **ngoài** cửa sổ giới hạn, nên giới hạn khởi động **không bao giờ** kích hoạt (CONFIRMED từ cấu hình: 10s/5 lần, nhưng khoảng cách giữa hai lần = 10 s).
- 3486 × 10 s ≈ 9.7 giờ liên tục, khớp với journal bắt đầu từ `2026-12-17T18:27:29`.
- Vòng lặp này **không** phải nguyên nhân làm đầy đĩa: journal của unit chỉ có 18 620 dòng (vài MB), trong khi `/var/log/syslog` là 12.7 GB (mục 4). Nó cũng tiêu tốn CPU (~2 s/lần) và góp phần làm log phình, nhưng không đáng kể so với syslog.

## 4. Phân bổ ổ `/` (chỉ cùng filesystem, không lẫn `/home`)

`du -x`, `df`:

| Đường dẫn | Dung lượng | Ghi chú |
|---|---|---|
| `/` tổng | 70G / 73G, **0 avail** | inode 7% |
| `/usr` | 36G | |
| `/usr/share/ollama` | **20G** | model GGUF của Ollama |
| `/usr/local/cuda-12.8` | 6.7G | |
| `/var` | 28G | |
| `/var/log` | **17G** | |
| `/var/log/syslog` | **12.7G** | đang tăng, 70.4M dòng `ollama[...]` |
| `/var/log/syslog.1` | 1.97G | |
| `/var/log/journal` | 3.0G | journal system: 2.9G |
| `/var/lib/snapd` | 9.2G | |
| `/opt` | 3.5G | nvidia 2.1G, zoom 956M |
| `/tmp` | 963M | uitest 423M + 411M |
| `/var/crash` | 433M | chrome 360M |

Người tiêu thụ lớn nhất **có thể giải phóng**: `syslog` 12.7 GB. Nó đầy chủ yếu vì `llama-server` được Ollama chạy với `--log-verbosity 4` (mức debug), mỗi prompt in một dòng "update: ... checkpoints ... MiB". `logrotate` cho rsyslog là weekly, không giới hạn kích thước (`/etc/logrotate.d/rsyslog`, đọc được).

`/home` 321 GB trống **không** giúp gì cho `/` — đó là phân vùng khác (`nvme0n1p7`).

## 5. Sở hữu tiến trình và cổng

```
ss -ltnp → LISTEN 127.0.0.1:8770  users:(("python3",pid=2894429,fd=15))
ps       → 2894423  uv run main.py --serve --mail   (parent)
           2894429  python3 main.py --serve --mail
/proc/2894429/cgroup → /user.slice/.../app.slice/app-cursor-1263280.scope
```

- Cổng 8770 do **instance thủ công cũ** giữ, không phải unit (CONFIRMED).
- Vòng đời: tiến trình này được bật từ một terminal (scope của Cursor), chạy 6h39m, còn sống đến giờ.
- `/health` trả về trạng thái của run cuối (`state finished`, `exit_code 0`), kèm tail log của run.

## 6. Cấu hình Uvicorn

`Functions/trigger/server.py:91-107`:

```python
uvicorn.run(self.build_app(), host=host, port=port)
```

- Số worker: mặc định **1** (không truyền `workers`).
- `reload`: không bật.
- Access log: mặc định của Uvicorn (bật), ghi ra stdout → journald.
- Host/port: `127.0.0.1:8770`, chỉ loopback.
- Signal/shutdown: mặc định (SIGTERM → graceful shutdown).
- Quản lý tiến trình con: không có (không reloader, không worker con).

Uvicorn **không** tự sinh tiến trình trùng, không tự restart, không tự ghi log quá mức. Trùng tiến trình đến từ hai đường khởi động (systemd + script thủ công), không từ Uvicorn. Lỗi bind cổng là hệ quả của sự trùng đó.

## 7. Kết luận

Chuỗi nhân quả (CONFIRMED, trừ chỗ đánh dấu):

1. `scripts/start_server.sh` (hoặc một lệnh thủ công tương đương) đã dựng một server thủ công giữ cổng 8770.
2. Unit systemd được restart → Uvicorn `[Errno 98] address already in use` → exit 3 → `Restart=always` thử lại mỗi 10 s, không giới hạn → bộ đếm lên hàng nghìn.
3. Song song, ổ `/` đầy (0 byte), chủ yếu do `syslog` 12.7 GB và Ollama models 20 GB. Áp lực tài nguyên khiến systemd có lúc không spawn được tiến trình mới: `Failed to spawn 'start' task: Permission denied`, `Result: resources` (CONFIRMED về hiện tượng; **SUSPECTED** nguyên nhân là cạn tài nguyên — đĩa chắc chắn, bộ nhớ có dấu hiệu).

Script startup **có góp phần**: nó không phối hợp với systemd ở nhánh `start()`, nên tạo được instance thứ hai chiếm cổng. Thư mục `.brain/server.pid` của instance đó là thứ khiến `stop()` của script cũng có thể dừng nhầm/đúng tiến trình theo pgid.

## 8. Kế hoạch phục hồi an toàn (chưa chạy)

Mục tiêu: một chủ sở hữu duy nhất cho server, và chỗ trống trên `/`.

**Bước ngay (cần bạn quyết và chạy):**

```bash
# 1. Dừng instance thủ công đang giữ cổng (đang phục vụ run cũ, run đã finished)
kill -TERM -2894423           # cả process group, như start_server.sh stop làm
# hoặc: scripts/start_server.sh stop   (nếu .brain/server.pid còn đúng pid)

# 2. Giải phóng chỗ trên /
sudo truncate -s 0 /var/log/syslog          # giữ inode, rsyslog ghi tiếp
sudo rm -f /var/log/syslog.1                # 1.97G, chỉ đọc lại khi cần
journalctl --vacuum-size=500M               # từ 2.9G xuống 500M
sudo rm -f /var/crash/_opt_google_chrome_chrome.1000.crash   # 360M

# 3. Khởi động lại đúng một instance
systemctl --user reset-failed brain-trigger.service
systemctl --user start brain-trigger.service
curl -fsS http://127.0.0.1:8770/health
```

**Sửa tối thiểu lâu dài (đề xuất, chưa làm):**

- Giới hạn kích thước `syslog`: thêm `size 500M` và `rotate 4` vào `/etc/logrotate.d/rsyslog`, hoặc cấu hình `SystemMaxUse=` cho journald.
- Giảm mức log của Ollama (`OLLAMA_DEBUG=0`, không bật verbosity 4) để hết nguồn phát chính.
- Một chủ sở hữu: hoặc `start_server.sh start()` kiểm `systemctl --user is-active` trước khi `setsid nohup` (giống `restart()` đã làm), hoặc bỏ hẳn nhánh thủ công. Đây là thay đổi source duy nhất đề xuất:

```bash
# scripts/start_server.sh, đầu start()
if systemctl --user is-active --quiet "$UNIT" 2>/dev/null; then
    echo "[brain] the server is managed by systemd: systemctl --user restart $UNIT"
    return 0
fi
```

## 9. Điều còn chặn / chưa rõ

- **UNKNOWN**: errno chính xác của lần `Failed to spawn` (EPERM từ đâu: cgroup/giới hạn hay điều kiện tài nguyên khác). Bằng chứng hiện có không phân biệt được đĩa và bộ nhớ.
- **UNKNOWN**: thời điểm `/` chạm 100% lần đầu.
- **SUSPECTED**: instance thủ công được bật lúc ~18:18 ngày 2026-12-17 (suy từ `etime`); spawn denial đầu tiên có trong journal là 18:27:29, nhưng journal của unit chỉ giữ từ mốc đó nên không xác định được lần đầu tuyệt đối.
- Lưu ý vận hành: nếu bạn dừng instance pid 2894429, mail trigger sẽ im lặng cho tới khi unit chạy lại.
