# Ollama: bảo vệ tài nguyên và log

Trạng thái: **PARTIALLY COMPLETED**. Đã đo và xác định được nguồn; các thay đổi cấu hình OS cần quyền root (`sudo` cần mật khẩu, agent không có) nên chưa áp dụng.

## 1. Phiên bản, cấu hình hiệu lực, nguồn log (CONFIRMED)

| Mục | Giá trị |
|---|---|
| Phiên bản | `ollama version is 0.40.13` (`/usr/local/bin/ollama`) |
| Unit | `/etc/systemd/system/ollama.service`, `ExecStart=/usr/local/bin/ollama serve`, `User=ollama` |
| Drop-in | không có (`/etc/systemd/system/ollama.service.d/` trống) |
| Environment hiệu lực | chỉ `PATH` — **không có `OLLAMA_DEBUG`** |
| MemoryMax | infinity |
| Tiến trình | pid 2257, RSS ~1.07 GB (`MemoryCurrent`) |

**Nguồn log checkpoint:** Ollama khởi động `llama-server` con với `--log-verbosity 4` (mức debug), cố định trong binary. Bằng chứng: dòng cmdline của pid con hiện tại:

```
/usr/local/lib/ollama/llama-server ... -c 8192 -np 1 --log-verbosity 4 --no-log-prefix ...
```

`llama-server` ở mức 4 in mỗi lần cập nhật cache KV:

```
ollama[2257]: srv        update:  - cache state: 1 prompts, 2.636 MiB (limits: 8192.000 MiB, 8192 tokens, ...)
ollama[2257]: srv        update:    - prompt 0x...:  606 tokens, checkpoints:  1,     7.234 MiB
```

Journal của Ollama từ 01:00 có **476 dòng `update:`** (`prompt 0x...`) và 515 dòng `update:` tổng, so với 18 dòng `level=INFO` và 4 dòng `level=WARN` của chính Ollama. Nghĩa là gần như toàn bộ khối lượng là log của llama-server, không phải log nghiệp vụ.

Một lần inference thật (gọi `_model_draft` trên `LFM2.5-230M`) làm `/var/log/syslog` tăng **12 738 byte**. Không có run nào đang chạy, nên ổ đĩa hiện gần như ổn định: `syslog` tăng ~2.4 KB trong 60 s.

## 2. Tắt debug: đề xuất, chưa áp dụng

- `OLLAMA_DEBUG=0` trong drop-in **không chứng minh được** là sẽ tắt `--log-verbosity 4`: tham số đó do binary của Ollama đặt, không đọc từ biến môi trường hiện có. Đây là **SUSPECTED**, cần thử.
- Đề xuất drop-in `/etc/systemd/system/ollama.service.d/10-log.conf`:

```ini
[Service]
Environment=OLLAMA_DEBUG=0
```

- Sau khi `sudo systemctl daemon-reload && sudo systemctl restart ollama`: chạy lại một inference và đếm `update:` mới trong `journalctl -u ollama`. Nếu vẫn còn → chuyển sang bước 3.

Không đổi model, `local_llm()`, `num_ctx`, `num_predict`, `temperature`, `keep_alive`, đường sinh alpha.

## 3. rsyslog filter (phương án dự phòng, đề xuất)

Nếu bước 2 không hiệu quả, chặn đúng loại dòng lặp lại, giữ mọi mức khác. Đề xuất `/etc/rsyslog.d/10-ollama-checkpoint.conf`:

```
# The KV-cache checkpoint lines of llama-server: thousands per run, no diagnostic value.
if $programname == 'ollama' and ($msg contains ' update: ' or $msg contains 'srv        update') then stop
```

Điều kiện `$programname == 'ollama'` + chuỗi `update:` giữ lại `level=WARN`, `level=ERROR`, `[GIN]` request lines và mọi log của chương trình khác. Kiểm tra bằng `sudo rsyslogd -N1`, rồi `sudo systemctl restart rsyslog`.

## 4. Retention (đề xuất, chưa áp dụng)

Hiện tại: `/etc/logrotate.conf` `weekly`, `rotate 4`; `/etc/logrotate.d/rsyslog` `weekly`, `rotate 4`, không `maxsize`. `journald.conf` không có `SystemMaxUse`.

Đề xuất `/etc/logrotate.d/rsyslog`:

```
/var/log/syslog /var/log/mail.log /var/log/kern.log /var/log/auth.log /var/log/user.log /var/log/cron.log {
    rotate 4
    weekly
    maxsize 200M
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

Đề xuất `/etc/systemd/journald.conf.d/10-retention.conf`:

```ini
[Journal]
SystemMaxUse=1G
SystemMaxFileSize=100M
```

**Logrotate hourly:** `logrotate.timer` hiện là `OnCalendar=daily` (CONFIRMED). Chỉ `maxsize` là không đủ vì logrotate chỉ xét kích thước khi được đánh thức. Đề xuất override `/etc/systemd/system/logrotate.timer.d/10-hourly.conf`:

```ini
[Timer]
OnCalendar=
OnCalendar=hourly
```

## 5. Giữ log chẩn đoán trước khi cắt (đề xuất)

`/home` còn 321 GB, `/` hiện còn ~15 GB (80%).

```bash
mkdir -p /home/namduy1012/diagnostics-2026-12-18
sudo cp --sparse=always /var/log/syslog.1 /home/namduy1012/diagnostics-2026-12-18/
tail -c 200M /var/log/syslog > /home/namduy1012/diagnostics-2026-12-18/syslog.tail
journalctl --user -u brain-trigger.service --no-pager \
    > /home/namduy1012/diagnostics-2026-12-18/brain-trigger.journal.txt
journalctl -u ollama --no-pager -n 5000 \
    > /home/namduy1012/diagnostics-2026-12-18/ollama.journal.txt
sudo truncate -s 0 /var/log/syslog
sudo rm -f /var/log/syslog.1
journalctl --vacuum-size=500M
```

`syslog` hiện ~12.8 GB, `syslog.1` 1.9 GB, journal system 2.9 GB.

## 6. Model không dùng (chờ duyệt, chưa xóa)

`ollama list` / `/api/tags`: 6 model, tổng 3.1 GB trên đĩa.

| Model | Kích thước | Sửa lần cuối |
|---|---|---|
| qwen3.5:0.8b | 1.32 GB | 2026-10-30 |
| LiquidAI/lfm2.5-1.2b-instruct:q4_0 | 0.70 GB | 2026-12-13 |
| qwen3:0.6b | 0.52 GB | 2026-10-30 |
| gemma3:270m | 0.29 GB | 2026-12-13 |
| **hf.co/LiquidAI/LFM2.5-230M-GGUF:Q4_K_M** | 0.15 GB | 2026-12-13 (model của dự án, **giữ**) |
| smollm2:135m-instruct-q4_0 | 0.09 GB | 2026-12-08 |

`qwen2.5:14b`, `qwen2.5:7b`, `deepseek-r1:1.5b`, `lfm3:latest`, `codegemma:2b`, `lfm2.5-thinking:latest` từng được thấy trong danh sách máy ở phiên trước nhưng giờ không còn trong `/api/tags` (đã bị xóa từ bên ngoài). 5 model đầu là ứng viên xóa (~2.9 GB), chờ operator quyết.

## 7. Kiểm chứng sau khi thay đổi (một phần)

| Mục | Kết quả |
|---|---|
| Inference | chạy thật qua `Mailer._model_draft` trên `LFM2.5-230M` → trả id hợp lệ, resolve thành đoạn văn |
| Model đang nạp | `/api/ps`: `LFM2.5-230M-GGUF:Q4_K_M`, `size_vram` 316.8 MB, `context_length` 8192 |
| VRAM | RTX 3060: 1283 / 12288 MiB đang dùng |
| RAM | 31.8 GB tổng, ~15.3 GB used, 15.5 GB buff/cache, 16.6 GB available |
| Tăng log | ~2.4 KB / 60 s khi không chạy run; ~12.7 KB cho mỗi inference |
| Đĩa | `/` 55G used / 73G (80%), còn ~15 GB |

Chưa kiểm chứng được mức tăng log **sau** khi áp cấu hình, vì chưa áp được cấu hình nào.

## 8. Còn chặn

1. `sudo` cần mật khẩu → không áp được drop-in Ollama, rsyslog filter, logrotate, journald, cũng không restart được `ollama`/`rsyslog`/`journald`.
2. Restart `ollama` cần operator đảm bảo không có run đang chạy (hiện không có run nào).
3. Xóa model không dùng: chờ duyệt danh sách ở mục 6.

Đề xuất: **ACCEPT** cho phần đo/chẩn đoán, **chờ duyệt** cho mục 2–6.
