# Server lifecycle và bảo vệ ổ đĩa

Trạng thái: **phần source đã xong và đã test; phần OS chờ operator duyệt**. Điều tra nền: [`server-startup-root-cause-investigation.md`](server-startup-root-cause-investigation.md). Từ 2026-12-18 01:15 server đã chạy lại dưới systemd sau khi operator đồng ý dừng instance thủ công (mục 2.1).

## 1. Source đã sửa

### A. Một chủ sở hữu duy nhất cho server

`scripts/start_server.sh` được viết lại:

- `start` / `stop` / `restart` / `status` đều gọi `systemctl --user ... brain-trigger.service`. Không còn fallback `nohup` khi unit inactive / failed / restarting.
- Chế độ thủ công chỉ còn khi gọi tên rõ: `scripts/start_server.sh --manual start`. Hai chế độ loại trừ nhau:
  - `--manual start` từ chối chạy khi `systemctl --user is-active brain-trigger.service` là active;
  - `--manual stop` từ chối chạy khi unit đang active (pid file không thuộc unit).
- Linger không bị chạm: `WantedBy=default.target` giữ nguyên, `scripts/install_autostart.sh` vẫn gọi `loginctl enable-linger`.
- Không còn đường nào dựng Uvicorn thứ hai khi unit đang chạy ⇒ không có mail watcher thứ hai.

`scripts/install_autostart.sh`:

- Thêm `systemctl --user reset-failed brain-trigger.service` trước `restart`, để unit ở trạng thái `failed` (do cạn tài nguyên) vẫn khởi động lại được.
- Entry XDG autostart giữ `Exec=.../start_server.sh start`; comment nói rõ nó khởi động unit chứ không dựng server thứ hai.

### B. Restart policy có giới hạn

`Functions/trigger/service.py` (`SYSTEMD_UNIT`):

```ini
[Unit]
StartLimitIntervalSec=300
StartLimitBurst=5

[Service]
Restart=on-failure
RestartSec=10
```

- `Restart=always` → `on-failure`: một server bị operator dừng thì không tự chạy lại.
- `StartLimitIntervalSec=300` / `StartLimitBurst=5`: tối đa 5 lần khởi động trong 5 phút.
- Tương thích systemd 255 (đã xác nhận `systemd --version` ở máy này). Các directive này đều có từ systemd 229–230.

`tests/test_service.py`:

- `test_the_unit_survives_a_reboot` đổi sang `Restart=on-failure`.
- Test mới `test_the_unit_gives_up_after_a_few_failures` kiểm hai dòng `StartLimit...`.

### C. Không đụng tới

Uvicorn app logic (`server.py`), API contract, mail trigger, login, persona verification, simulation, generation, Evolve, SPA, notification và run lifecycle.

## 2. Kết quả test

```
bash -n scripts/start_server.sh scripts/install_autostart.sh   → syntax ok
uv run pytest tests/test_service.py tests/test_notify_offline.py tests/test_mail_trigger.py \
  tests/test_mail_thread.py tests/test_mail_thread_integrity.py tests/test_mail_report_reply.py \
  tests/test_run_lifecycle_mail.py tests/test_stop_without_notify.py -q \
  --deselect tests/test_service.py::test_the_unit_is_valid_for_systemd
→ 219 passed, 1 deselected in 33.96s
```

`test_the_unit_is_valid_for_systemd` **không chạy được trên máy này**: `systemd-analyze verify` trả `Failed to setup working directory: No space left on device` vì `/` đầy. Không phải unit sai.

Kịch bản dispatch của script, chạy với `systemctl`/`curl` giả trong PATH:

| Kịch bản | Kết quả |
|---|---|
| `start`, unit inactive | gọi `systemctl --user start brain-trigger.service`; báo "did not answer after 30s" khi health giả tắt |
| `--manual start`, unit active | **từ chối**: "the manual server would be a second one on 8770" |
| `--manual stop`, unit active | **từ chối**: "it is not the manual server" |
| `stop` | gọi `systemctl --user stop brain-trigger.service` |
| `status`, server down | "the server is not answering on http://127.0.0.1:8770/health" |

Chưa kiểm được trên unit thật: `start/stop/restart` thật, cổng bị chiếm, failed startup, giới hạn restart. Lý do: `/` đầy và điều tra chỉ cho phép đọc; ta không được restart service hay kill tiến trình đang chạy mà không có phê duyệt. Đó là phần ở mục 6.

### 2.1 Kiểm thử trên unit thật (sau khi operator đồng ý, 2026-12-18 01:15)

Trước khi làm, đã kiểm lại: `/health` trả `running: false` (run cuối đã finished), pid file `.brain/server.pid` = 2894423 khớp tiến trình còn sống, cổng 8770 do instance thủ công giữ, unit inactive.

| Bước | Lệnh | Kết quả |
|---|---|---|
| Dừng instance thủ công | `scripts/start_server.sh --manual stop` | `[brain] the manual server was asked to stop`; cổng 8770 trống; hai tiến trình biến mất |
| Khởi động qua systemd | `scripts/start_server.sh start` | `[brain] the server is waiting on http://127.0.0.1:8770`; `active` trong 1.3 s |
| Sở hữu cổng | `ss -ltnp` | `127.0.0.1:8770` do `python3` của unit (MainPID=3195207) giữ; `Result=success` |
| Restart limit | unit tạm `probe-startlimit` (`/bin/false`, `Restart=on-failure`, `RestartSec=1`, `StartLimitIntervalSec=6`, `StartLimitBurst=2`) | dừng sau đúng **2** lần restart, `ActiveState=failed`; không lặp vô hạn. Unit tạm đã được `reset-failed` |

Vẫn chưa kiểm trên unit thật của dự án: cổng bị chiếm, failed startup. Hai trường hợp đó đã được chứng minh gián tiếp bằng unit tạm (restart limit) và bằng unit vừa khởi động thành công trên cổng trống.
## 3. Nguồn của Ollama debug (bằng chứng)

- Unit của Ollama (`/etc/systemd/system/ollama.service`) **không đặt** `OLLAMA_DEBUG`; environment chỉ có `PATH`.
- Nhưng syslog có **70.4M dòng** `ollama[...]`, chủ yếu là log của llama-server (mỗi prompt một dòng `update: ... checkpoints ... MiB`, cùng loại dòng đã thấy ở mục 1 của báo cáo điều tra). `/var/log/syslog` = 12.7 GB, `syslog.1` = 1.97 GB có 10.5M dòng `ollama[`.
- Nghĩa là mức log đang có là mức mặc định/INFO của Ollama cho mỗi request, và với hàng chục nghìn request của pipeline nó thành hàng chục GB.
- **Không** tắt bằng cách đổi model hay cấu hình inference. Chỉ giảm mức log.

Đề xuất OS (chờ duyệt): thêm vào unit `ollama.service` qua drop-in (không sửa unit gốc):

`/etc/systemd/system/ollama.service.d/10-log.conf`
```ini
[Service]
Environment=OLLAMA_DEBUG=0
```

Xác minh sau khi áp dụng: `journalctl -u ollama -n 5` không còn dòng `update: ... checkpoints`, và tốc độ tăng của `/var/log/syslog` giảm. Nếu Ollama vẫn log ở mức INFO cho mỗi request, bước tiếp theo là chặn nguồn bằng rsyslog filter (`:programname, isequal, "ollama" stop`), chứ không phải giới hạn toàn bộ log.

## 4. Retention: rsyslog và journald (đề xuất, chưa áp dụng)

Hiện tại:
- `/etc/logrotate.conf`: `weekly`, `rotate 4`; `/etc/logrotate.d/rsyslog` cũng `weekly`, `rotate 4`, không có `size`/`maxsize`.
- `journald.conf` không đặt `SystemMaxUse` → journal system hiện 2.9 GB.

Vấn đề: logrotate chạy theo lịch, nên chỉ có `size` cũng không chặn được đĩa đầy **giữa hai lần chạy**. Với syslog 12.7 GB trong ~5 ngày, một mốc `weekly` là quá lâu.

Đề xuất:

`/etc/logrotate.d/rsyslog` (giữ các dòng hiện có, thêm `maxsize` và `rotate` nhỏ hơn):
```
/var/log/syslog /var/log/mail.log /var/log/kern.log /var/log/auth.log /var/log/user.log /var/log/cron.log {
    rotate 3
    weekly
    maxsize 500M
    missingok
    notifempty
    compress
    delaycompress
    sharedscripts
    postrotate
        /usr/lib/rsyslog/rsyslog-rotate
    endscript
}
```
`maxsize` làm logrotate xoay **ngay ở lần chạy hourly** của `logrotate.timer` khi file vượt 500M, không đợi đến `weekly`.

Kiểm tra timer: `systemctl list-timers logrotate.timer` (cần xác nhận trên máy; thường là hàng ngày, không phải hourly → nếu vậy dùng `daily` + `maxsize`, và thêm timer hourly nếu cần chặt hơn).

`/etc/systemd/journald.conf.d/10-retention.conf`:
```ini
[Journal]
SystemMaxUse=1G
SystemMaxFileSize=100M
```
Áp dụng bằng `systemctl restart systemd-journald` sau khi có phê duyệt.

## 5. Quy trình phục hồi an toàn (chờ duyệt)

Mục tiêu: giải phóng `/` **mà vẫn giữ log cần chẩn đoán**, chép sang `/home` trước khi cắt.

Trước tiên, kiểm lại (đọc) rằng không có run nào đang chạy và ai giữ cổng 8770:

```bash
curl -fsS http://127.0.0.1:8770/health      # "running": false ?
ss -ltnp | rg ':8770'
ps -o pid,ppid,pgid,etime,cmd -p <pid từ ss>  # KHÔNG dùng pid trong báo cáo điều tra
```

Nếu `running` là `true` → dừng, chờ run kết thúc.

Sau đó (privileged, chờ duyệt từng bước):

```bash
# 1. Giữ log chẩn đoán trong /home trước khi cắt
mkdir -p /home/namduy1012/diagnostics-2026-12-18
sudo cp --sparse=always /var/log/syslog.1 /home/namduy1012/diagnostics-2026-12-18/
tail -c 200M /var/log/syslog > /home/namduy1012/diagnostics-2026-12-18/syslog.tail
journalctl --user -u brain-trigger.service --no-pager \
    > /home/namduy1012/diagnostics-2026-12-18/brain-trigger.journal.txt
journalctl -u ollama --no-pager -n 2000 \
    > /home/namduy1012/diagnostics-2026-12-18/ollama.journal.txt

# 2. Cắt syslog tại chỗ (giữ inode cho rsyslog)
sudo truncate -s 0 /var/log/syslog
sudo rm -f /var/log/syslog.1                 # bản .1 đã được chép ở bước 1

# 3. Thu journal
journalctl --vacuum-size=500M

# 4. Khởi động lại đúng một server (sau khi cổng 8770 đã trống)
systemctl --user reset-failed brain-trigger.service
systemctl --user start brain-trigger.service
curl -fsS http://127.0.0.1:8770/health
```

Không xóa model, không đổi kích thước phân vùng.

## 6. Việc còn chặn / cần operator

1. **Áp dụng OS config**: drop-in Ollama, logrotate, journald, và `systemctl --user daemon-reload` + cài lại unit bằng `scripts/install_autostart.sh` (unit hiện tại trên máy vẫn là bản `Restart=always`; bản mới chỉ có trong source). `sudo` trong phiên này cần mật khẩu nên không chạy được từ agent.
2. **Dọn đĩa**: `/` hiện còn 15G (80%), đã tốt hơn lúc điều tra (0 byte). `syslog` vẫn 12G và đang tăng, `syslog.1` 1.9G, journal system 2.9G. Quy trình giữ log ở mục 5 vẫn cần chạy khi muốn giải phóng thêm.
3. **Kiểm thử thật trên unit** (start/stop/restart, cổng bị chiếm, failed startup, giới hạn restart): đã làm được phần lớn ở mục 2.1 sau khi operator đồng ý.
4. **`/var/log/syslog` đang ghi 12G**: `.1` là 1.9G, journal system 2.9G. Đây là các mục lớn nhất có thể giải phóng; `/usr/share/ollama` (20G) là model, không được xóa.

Đề xuất: **ACCEPT** cho phần source (mục 1), **chờ duyệt** cho mục 5 và các cấu hình OS ở mục 3–4.
