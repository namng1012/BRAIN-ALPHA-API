# Implementation — Server Readiness và Bảo trì Ollama

Đọc kèm: [server-lifecycle-disk-protection.md](server-lifecycle-disk-protection.md) (chủ sở hữu duy nhất và retention log), [server-startup-root-cause-investigation.md](server-startup-root-cause-investigation.md) (vì sao `/` từng đầy).

Chưa chốt là chưa chốt: tài liệu này ghi **cái đã làm**, **cái đã kiểm bằng lệnh nào**, và **cái còn chờ duyệt**.

## 1. File và hàm đã sửa

| File | Thay đổi |
|---|---|
| `scripts/lib/server_ready.sh` | **mới**: contract readiness dùng chung — `listeners`, `listener_count`, `listener_pids`, `unit_active`, `health_json`, `health_ok`, `health_running`, `ready_once`, `wait_ready`, `wait_stopped`, `ready_line` |
| `scripts/start_server.sh` | `lib` thay cho `is_up`/`unit_active` cục bộ; `start`/`restart` chờ READY, `stop` chờ cổng trống; `--force` để đi qua guard run đang chạy; manual mode chặn khi cổng đã bị giữ |
| `scripts/install_autostart.sh` | sau khi cài unit: chỉ restart khi **chưa READY** và **không có run**; in cấu hình unit hiệu lực (`systemctl show`) thay vì `sleep 2` + một lần curl |
| `scripts/ollama_maintenance.sh` | **mới**: menu 0–8 (xem §3) |
| `tests/test_trigger_server.py` | `test_the_unit_survives_a_reboot` khớp với restart policy có giới hạn thật trong `Functions/trigger/service.py` |

Không có file Python nào của ứng dụng bị sửa.

## 2. Giao diện lệnh cuối cùng

```
scripts/start_server.sh [start|stop|restart|status]   # systemd, mặc định start
scripts/start_server.sh --force ...                   # đi qua guard run đang chạy
scripts/start_server.sh --manual [start|stop|restart|status]
scripts/install_autostart.sh [--linger|--autostart]
scripts/ollama_maintenance.sh                        # menu tương tác
```

Biến môi trường của contract: `BRAIN_SERVER_PORT` (8770), `BRAIN_SERVER_UNIT` (`brain-trigger.service`), `BRAIN_READY_TIMEOUT` (60s) và `BRAIN_OWNER_CGROUP` (seam cho test).

## 3. Tiêu chí READY (không phải `is-active`)

`ready_once` kiểm lần lượt, dừng ở điều kiện đầu tiên sai:

1. `systemctl --user is-active brain-trigger.service` (chế độ unit).
2. Đúng **một** socket LISTEN trên cổng 8770.
3. PID giữ cổng đọc được từ `ss -ltnp`.
4. `/proc/<pid>/cgroup` chứa `brain-trigger.service` (chế độ unit) — cổng thuộc đúng unit, không phải process lạ.
5. `GET /health` trả `"ok": true` và `"state"` thuộc `idle|running|finished` — đúng các field `TriggerServer.build_app` trả về (`Functions/trigger/server.py:65-67`).

`health_running` (`"running": true`) là guard: `stop`/`restart`/restart của Ollama bị từ chối khi một run đang chạy, trừ khi operator gõ `--force`.

## 4. Thao tác cần quyền

`ollama_maintenance.sh` chạy bằng user thường. `sudo -v` chỉ được gọi ngay trước thao tác cần quyền: truncate syslog, xoá `syslog.N`, `journalctl --rotate/--vacuum-size`, ghi drop-in, restart `ollama.service`, rsync và `chown` thư mục model. Không có mật khẩu nào được lưu, không có NOPASSWD, và ứng dụng BRAIN không bao giờ chạy bằng root.

## 5. Khi lỗi: dừng, không che

- Start không READY trong timeout: exit 1, in lý do (`WHY`), `ss` của cổng, `systemctl status`, 20 dòng journal của unit.
- Stop không giải phóng cổng: exit 1, in ai còn giữ cổng.
- Migration model thất bại (rsync lỗi hoặc bản sao không khớp): drop-in bị xoá, `ollama.service` start lại với thư mục model cũ, bản sao ở `/home/ollama-models` được giữ, không xoá gì.
- Migration thành công nhưng API/model/inference hỏng: cùng rollback như trên.
- Bản cũ chỉ bị xoá khi operator đồng ý **riêng**, sau khi đã verify.
- Xoá log/khôi phục logging trong lúc run đang chạy: drop-in được ghi/xoá nhưng `ollama.service` **không** restart.

## 6. Kiểm chứng đã chạy

| Kịch bản | Lệnh | Kết quả |
|---|---|---|
| Cú pháp cả 4 script | `bash -n` | ok |
| Server đang chạy | `scripts/start_server.sh status` | `READY: brain-trigger.service owns port 8770`, health `ok:true` |
| Start khi đã READY | `scripts/start_server.sh start` | exit 0, không tạo instance thứ hai |
| Cổng bị process lạ giữ (cổng cô lập 8799) | status với `BRAIN_SERVER_PORT=8799` | exit 1, `port 8799 is owned by pid …, which is not in brain-trigger.service` |
| Timeout readiness (cổng trống 8798, timeout 2s) | status | exit 1, `NOT READY: nothing listens on port 8798` |
| Chống trùng khi unit active | `--manual start` | exit 1, từ chối |
| Menu read-only | `printf '1\n0\n' \| scripts/ollama_maintenance.sh` | in df, syslog, journal usage, `ollama list`, server state |
| Regression | `uv run pytest -q tests/test_service.py tests/test_platform_gate.py` | 44 passed |
| Regression | `uv run pytest -q tests/test_trigger_server.py` | 31 passed |
| Toàn bộ suite | `uv run pytest -q -p no:cacheprovider` | 1090 passed, 1 skipped; 1 failed ở `test_the_unit_survives_a_reboot` (policy giới hạn thay cho `Restart=always`) — test đã được sửa theo policy hiện tại, chạy lại pass |

Các thao tác **gây hư hại** (truncate syslog, vacuum journal, tắt log, migrate model, xoá model) **chưa chạy**: chúng cần duyệt của Operator, và test chúng trên máy thật sẽ phá production. Phần logic rollback đáng được test bằng fixture cô lập trước khi chạy thật.

## 7. Còn chờ

- Duyệt để chạy thật: tắt log Ollama (drop-in `zz-no-logging.conf`) và migrate model sang `/home/ollama-models` — ước tính giải phóng ~20 GB trên `/`.
- Test bằng fixture cô lập cho các nhánh thất bại (sudo denied, rsync hỏng, readiness timeout của start thật) chưa được viết.
- `Docs/README.md` cần một dòng trỏ tới tài liệu này khi Operator muốn nó nằm trong index.

## 8. Đề xuất

**ACCEPT** cho phần readiness và bảo trì tương tác: start/stop/restart/status giờ chứng minh trạng thái thật, không còn `sleep` mù, không còn fallback nohup ngầm, và mọi thao tác phá huỷ đều hỏi trước.

**BLOCK** cho việc chạy maintenance trên production tới khi Operator duyệt và có test fixture cho các nhánh rollback.
