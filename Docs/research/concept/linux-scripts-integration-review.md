# Integration Review — Ba script Linux bản Blind Reviewer

Ba file được thay bằng bản của Blind Reviewer: `scripts/start_server.sh`, `scripts/install_autostart.sh`, `scripts/ollama_maintenance.sh`. Bản trước (và `scripts/lib/server_ready.sh`) đã bị thay; `server_ready.sh` **không còn ai tham chiếu** và **không còn trong working tree**.

Đối chiếu với code và runtime thật trên máy này, không đọc lịch sử alpha, không chạy thao tác phá huỷ.

## 1. Đã kiểm chứng tương thích

| Hợp đồng | Bằng chứng | Kết quả |
|---|---|---|
| Health endpoint | `Functions/trigger/server.py:65-67` trả `ok`, `running`, `state`, `pid`, … | `health_state` chỉ đọc `running` kiểu bool đúng như code trả |
| Unit của project | `Functions/trigger/service.py` sinh `Restart=on-failure`, `RestartSec=10`, `StartLimitIntervalSec=300`, `StartLimitBurst=5` | `install_autostart.sh` chấp nhận đúng policy này |
| Định dạng `systemctl show` | probe trên một unit cô lập: `StartLimitIntervalUSec` in ra `[5min]` | `[[ $interval == 5min … ]]` khớp |
| `systemctl show` unit không tồn tại | trả `not-found`/`inactive`, exit 0 | nhánh `LoadState == not-found` hợp lệ |
| `ss -H -ltnp "sport = :PORT"` | cổng 8770 và cổng trống đều exit 0, output rỗng khi trống | `listeners`/`port_free` đúng |
| Model đang dùng | `Functions/generation/llm/models.py` có khoảng trắng cuối `MODEL = "...Q4_K_M "` | `project_model` strip → khớp đúng tag trong `ollama list`; `ollama_ready` = ok |
| Server thật | `scripts/start_server.sh status` | `READY: http://127.0.0.1:8770/health (Ollama model available)`, exit 0 |
| Start khi đã READY | `scripts/start_server.sh start` | exit 0, không tạo instance thứ hai |
| Cổng bị process lạ giữ (8799) | `BRAIN_SERVER_PORT=8799 scripts/start_server.sh start` | exit 1, `port occupied by another process or ownership unknown` |
| Readiness timeout (8798, 2 s) | `BRAIN_SERVER_PORT=8798 BRAIN_READY_TIMEOUT=2 … start` | exit 1, `NOT READY: readiness timed out` + chẩn đoán |
| Manual mode đã bỏ | `scripts/start_server.sh --manual start` | exit 2, thông báo rõ |
| Unit chưa cài (bản cô lập `/tmp`) | `UNIT=zz-missing.service` | `stop` → `STOPPED (no unit installed)` exit 0; `start` → nhắc chạy installer, exit 1 |
| Menu maintenance | `printf '0\n' \| scripts/ollama_maintenance.sh` | exit 0, in menu 0–5 |
| Token không bị xoay | `BRAIN_TRIGGER_TOKEN=wrong scripts/install_autostart.sh` | từ chối, unit giữ nguyên (md5 không đổi) |

Không còn tham chiếu `server_ready.sh` hay `--manual`. `--force` vẫn được chấp nhận (`--manual` chỉ bị từ chối có chủ ý).

## 2. Lỗi đã sửa (tối thiểu, có bằng chứng)

1. **`start_server.sh stop` khi unit chưa cài**: `systemctl stop` unit không tồn tại exit 5 → script báo lỗi dù server vốn đã dừng. Sửa: `LoadState == not-found` → `STOPPED` exit 0.
2. **`start_server.sh start/restart` khi unit chưa cài**: trước đó chỉ thất bại gián tiếp qua timeout. Sửa: báo ngay "no unit installed; run scripts/install_autostart.sh", exit 1.
3. **`start_server.sh start` khi unit `failed` và đã chạm start limit**: `systemctl start` từ chối (đo trên unit cô lập: start lần 2 và 3 exit 1) → script không bao giờ phục hồi. Sửa: `reset-failed` trước khi start, rồi `wait_ready` vẫn là cổng quyết định.

Không đổi gì khác trong ba script.

## 3. Vấn đề chưa sửa (cần Operator quyết)

1. **Unit đang cài trên máy lệch source**: `~/.config/systemd/user/brain-trigger.service` vẫn là `Restart=always` với start limit mặc định (`10 s`), trong khi source sinh ra `on-failure` / `300 s`. Vì thế `install_autostart.sh` sẽ **từ chối** (đúng thiết kế) cho tới khi chạy lại `uv run main.py --install-service --mail`. Chạy lại = restart server thật, nên chờ Operator.
2. **`ollama_maintenance.sh` mục 3 và 4 dùng chung một drop-in** `/etc/systemd/system/ollama.service.d/zz-no-logging.conf`:
   - mục 3 ghi `null`, mục 4 ghi `journal` vào **cùng file**;
   - `save_override` lưu bản cũ rồi rollback khôi phục nó, nên "restore logging" thực chất ghi đè drop-in chứ không xoá nó;
   - trên máy này còn có `override.conf` đặt cùng `OLLAMA_DEBUG=0` / `StandardOutput=null`, và `zz-no-logging.conf` đang tồn tại; `override.conf` không bị chạm (đúng: chỉ quản lý file của mình).
   Không sửa vì cách đúng phụ thuộc ý Operator: xoá drop-in khi restore (về mặc định của unit) hay ghi `journal` (rõ ràng hơn).
3. **Mục 2 (clean logs) dừng Ollama không?** Không: nó truncate syslog và vacuum journal khi Ollama vẫn chạy. Đúng như mô tả, nhưng nghĩa là log đang ghi có thể bị mất giữa chừng.
4. **`ollama_maintenance.sh` được thiết kế cho một lần chạy**, không phải vòng menu: chọn xong một hành động là thoát. Đó là chủ ý ("one action per invocation").

## 4. Test đã chạy

| Lệnh | Kết quả |
|---|---|
| `bash -n scripts/start_server.sh scripts/install_autostart.sh scripts/ollama_maintenance.sh` | ok |
| `uv run pytest -q -p no:cacheprovider tests/test_trigger_server.py tests/test_service.py` | **43 passed** |

Không chạy các nhánh phá huỷ (clean log, tắt log, migrate model) trên production.

## 5. Chưa kiểm chứng được

- `install_autostart.sh` chạy trọn vẹn (cần chạy lại installer unit → restart server thật).
- Migration model: chạy thật sẽ ngắt inference; logic rollback mới đọc qua code, chưa chạy.
- Linger trên máy này chưa được đọc lại (cần `loginctl show-user`).

## 6. Đề xuất

**ACCEPT** cho ba script về mặt cú pháp, tương thích hợp đồng và an toàn ở các nhánh đã chạy: chúng hoạt động đúng trên máy thật ở các đường start/status/stop/foreign-port/timeout/menu, không thao tác phá huỷ nào tự chạy, và token không bị xoay.

**BLOCK** cho tuyên bố "operational from a fresh installation" cho tới khi: (1) chạy lại `main.py --install-service --mail` để unit khớp source, (2) Operator chốt hành vi restore logging (mục 2 của §3), (3) các nhánh rollback của migration được test bằng fixture cô lập.

---

# V4 — Fix xoá legacy store bị chặn bởi symlink hợp lệ

Phạm vi: chỉ `scripts/ollama_maintenance.sh`. `start_server.sh` và `install_autostart.sh` không đổi.

## 1. Bằng chứng runtime

`manifests-v2` trong cả hai store chứa **symlink tương đối trỏ vào `blobs/` của chính store đó** (6 link mỗi store, ví dụ `/home/ollama-models/manifests-v2/ollama.com/library/gemma3/270m -> ../../../../blobs/sha256-e7d3...`). Đây là định dạng hợp lệ của Ollama, không phải dữ liệu lạ.

Bản V3 từ chối mọi entry không phải directory/regular file:

```
links=$(sudo find "$LEGACY" "$DEST" ! -type d ! -type f -print -quit)
```

⇒ không bao giờ xoá được legacy store, dù mọi blob đều khớp.

## 2. Thay đổi

| Chỗ | Trước | Sau |
|---|---|---|
| `verify_legacy_copy` | từ chối mọi symlink | `check_store_entries` (chỉ từ chối FIFO/socket/device), rồi từng symlink được `readlink` + `readlink -f` và kiểm: link gãy → từ chối; target không phải regular file → từ chối; link trong legacy phải resolve trong legacy; link trong `/home` không được trỏ vào legacy → từ chối |
| `rsync` kiểm bản sao | `-r --checksum` (bỏ qua symlink) | `-rlH --checksum` (so target symlink như text + checksum từng file) |
| `rsync` kiểm sau khi copy | `-aH --checksum` (giữ symlink nhưng không so chúng) | `-rlH --checksum` |
| `readlink -f` lỗi | bị bỏ qua (`|| return 1`) | báo `broken symbolic link: …; retained` |

Không đổi menu, giao diện lệnh, đường xoá (`sudo rm -rf --one-file-system "$LEGACY"` chỉ sau verify), `verify_home_storage`, cấu hình `OLLAMA_MODELS`, guard run đang chạy.

## 3. Vì sao vẫn an toàn khi xoá

Trước khi `rm -rf` legacy: `/home` là storage đang chạy (`running_model_env` + drop-in lưu bền + `DropInPaths` + `FragmentPath` không nằm trong `/run`), model sẵn có (`ollama_ready`), inference chạy được (`inference_ok`), mọi link trong `/home` resolve trong `/home` (không phụ thuộc legacy), và mọi file legacy khớp checksum với bản `/home`. Bất kỳ bước nào sai → giữ nguyên legacy.

## 4. Test

`tests/test_ollama_maintenance.py` (mới, chạy hàm thật của script trên store fixture nhỏ, `sudo` pass-through):

| Test | Kết quả |
|---|---|
| symlink hợp lệ được chấp nhận | pass |
| symlink gãy bị từ chối | pass |
| symlink trỏ ra ngoài store bị từ chối | pass |
| symlink tới `/dev/null` (không phải regular file) bị từ chối | pass |
| file thường khác nội dung bị từ chối | pass |
| link trong `/home` trỏ ngược vào legacy bị từ chối | pass |
| layout check (khác filesystem) vẫn từ chối khi hai store cùng ổ | pass |
| chạy lặp lại không đổi gì | pass |

Lệnh: `uv run pytest -q -p no:cacheprovider tests/test_ollama_maintenance.py` → **8 passed**.
Regression liên quan: `tests/test_trigger_server.py tests/test_service.py tests/test_notify_offline.py tests/test_ollama_maintenance.py` → **140 passed**.

Trên hai store thật (không sudo): `rsync -rlH --checksum --dry-run --itemize-changes` → **0 thay đổi**; mọi symlink của cả hai store resolve bên trong store của nó. `scripts/start_server.sh status` → READY sau khi kiểm.

Chưa chạy xoá thật (`rm -rf` legacy) — cần Operator duyệt. Không có thao tác phá huỷ nào được thực hiện trong phiên này.

## 5. Còn mở

- Chưa chạy `migrate_models` mục 5 end-to-end với `sudo` thật (cần mật khẩu trong phiên terminal của Operator). Logic xoá mới được kiểm bằng test fixture và bằng dry-run trên store thật.
- `manifests-v2` là symlink: nếu sau này Ollama đổi định dạng (link tuyệt đối, hardlink, hoặc file trong `manifests-v2` là regular file), script sẽ báo lý do cụ thể và giữ legacy store, không xoá.

## 6. Đề xuất cho hành vi xoá model mới

**ACCEPT** có điều kiện: với bằng chứng trên (link hợp lệ được resolve và kiểm, link gãy / ra ngoài / trỏ vào store kia bị từ chối, checksum vẫn giữ, `/home` được verify trước khi xoá, test fixture 8/8 và dry-run thật 0 thay đổi), cơ chế xoá đã đủ điều kiện để Operator chạy mục 5 trên production.

Điều kiện còn lại: một lần chạy thật có giám sát, sau đó `scripts/start_server.sh status` phải READY và `df -h /` phải cho thấy dung lượng được giải phóng. Không có bằng chứng end-to-end đó thì không nên coi là đã xác nhận.
