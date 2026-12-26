"""端侧 SSH/SFTP 模型下发（一期：推送 pt/onnx 到远端目录）。"""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

ProgressCb = Callable[[dict[str, Any]], None]

_REPO_ROOT = Path(__file__).resolve().parents[1]
_DEVICES_PATH = _REPO_ROOT / "userdata" / "devices.json"


@dataclass
class EdgeDevice:
    id: str
    name: str
    host: str
    port: int = 22
    username: str = "root"
    password: str = ""
    remote_dir: str = "/userdata/models"
    selected: bool = True
    online: bool | None = None
    model: str = "待下发"
    last_error: str = ""

    def to_public_dict(self) -> dict[str, Any]:
        """给前端的字段；密码仍带回表单编辑，不写进日志。"""
        return asdict(self)


def devices_path() -> Path:
    return _DEVICES_PATH


def load_devices() -> list[EdgeDevice]:
    path = _DEVICES_PATH
    if not path.is_file():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return []
    out: list[EdgeDevice] = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        try:
            out.append(
                EdgeDevice(
                    id=str(item.get("id") or f"dev-{len(out)+1}"),
                    name=str(item.get("name") or item.get("host") or "device"),
                    host=str(item.get("host") or "").strip(),
                    port=int(item.get("port") or 22),
                    username=str(item.get("username") or "root"),
                    password=str(item.get("password") or ""),
                    remote_dir=str(item.get("remote_dir") or "/userdata/models"),
                    selected=bool(item.get("selected", True)),
                    online=item.get("online"),
                    model=str(item.get("model") or "待下发"),
                    last_error=str(item.get("last_error") or ""),
                )
            )
        except (TypeError, ValueError):
            continue
    return out


def save_devices(devices: list[dict[str, Any]] | list[EdgeDevice]) -> Path:
    path = _DEVICES_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, Any]] = []
    for d in devices:
        if isinstance(d, EdgeDevice):
            rows.append(d.to_public_dict())
        elif isinstance(d, dict):
            rows.append(
                EdgeDevice(
                    id=str(d.get("id") or f"dev-{len(rows)+1}"),
                    name=str(d.get("name") or d.get("host") or "device"),
                    host=str(d.get("host") or "").strip(),
                    port=int(d.get("port") or 22),
                    username=str(d.get("username") or "root"),
                    password=str(d.get("password") or ""),
                    remote_dir=str(d.get("remote_dir") or "/userdata/models"),
                    selected=bool(d.get("selected", True)),
                    online=d.get("online"),
                    model=str(d.get("model") or "待下发"),
                    last_error=str(d.get("last_error") or ""),
                ).to_public_dict()
            )
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(
        json.dumps(rows, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    tmp.replace(path)
    return path


def _require_paramiko():
    try:
        import paramiko  # noqa: F401
    except ImportError as exc:
        raise RuntimeError(
            '未安装 paramiko。请执行：uv pip install -e ".[deploy]" 或 uv pip install paramiko'
        ) from exc
    import paramiko

    return paramiko


def probe_device(device: dict[str, Any] | EdgeDevice, *, timeout: float = 8.0) -> dict[str, Any]:
    """SSH 连通性探测。"""
    paramiko = _require_paramiko()
    if isinstance(device, EdgeDevice):
        d = device
    else:
        d = EdgeDevice(
            id=str(device.get("id") or "tmp"),
            name=str(device.get("name") or "device"),
            host=str(device.get("host") or "").strip(),
            port=int(device.get("port") or 22),
            username=str(device.get("username") or "root"),
            password=str(device.get("password") or ""),
            remote_dir=str(device.get("remote_dir") or "/userdata/models"),
        )
    if not d.host:
        return {"ok": False, "online": False, "message": "缺少主机地址", "id": d.id}
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        client.connect(
            hostname=d.host,
            port=d.port,
            username=d.username,
            password=d.password or None,
            timeout=timeout,
            allow_agent=True,
            look_for_keys=True,
        )
        # 轻量命令确认可执行
        _stdin, stdout, stderr = client.exec_command("echo edgeai-ok", timeout=timeout)
        out = (stdout.read() or b"").decode("utf-8", errors="replace").strip()
        err = (stderr.read() or b"").decode("utf-8", errors="replace").strip()
        if "edgeai-ok" not in out:
            return {
                "ok": False,
                "online": False,
                "message": err or "SSH 已连接但命令无预期输出",
                "id": d.id,
            }
        return {"ok": True, "online": True, "message": f"已连通 {d.host}:{d.port}", "id": d.id}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "online": False, "message": str(exc), "id": d.id}
    finally:
        try:
            client.close()
        except Exception:  # noqa: BLE001
            pass


def _ensure_remote_dir(sftp, remote_dir: str) -> None:
    parts = [p for p in remote_dir.replace("\\", "/").split("/") if p]
    cur = ""
    for p in parts:
        cur += "/" + p
        try:
            sftp.stat(cur)
        except OSError:
            sftp.mkdir(cur)


def _sftp_put_with_progress(
    sftp,
    local: Path,
    remote: str,
    *,
    on_bytes: Callable[[int, int], None] | None = None,
) -> None:
    size = local.stat().st_size
    sent = 0

    def _cb(transferred: int, total: int) -> None:
        nonlocal sent
        sent = transferred
        if on_bytes:
            on_bytes(transferred, total or size)

    sftp.put(str(local), remote, callback=_cb)


@dataclass
class DeployResult:
    ok: bool
    message: str
    results: list[dict[str, Any]] = field(default_factory=list)

    def to_js_dict(self) -> dict[str, Any]:
        return asdict(self)


def deploy_artifacts(
    devices: list[dict[str, Any]],
    *,
    local_files: list[str],
    on_progress: ProgressCb | None = None,
) -> DeployResult:
    """
    将本地模型文件 SFTP 推送到各选中设备的 remote_dir。
    local_files: 存在的文件路径列表（如 best.pt、onnx）。
    """
    paramiko = _require_paramiko()
    paths = [Path(p) for p in local_files if p and Path(p).is_file()]
    if not paths:
        raise ValueError("没有可下发的本地模型文件（请先完成训练生成 best.pt / ONNX）")

    targets = [
        d
        for d in devices
        if isinstance(d, dict) and d.get("selected") and str(d.get("host") or "").strip()
    ]
    if not targets:
        raise ValueError("请先勾选并填写主机地址的设备")

    results: list[dict[str, Any]] = []
    total_steps = max(1, len(targets) * (1 + len(paths)))
    step = 0

    def _prog(message: str, device_id: str = "") -> None:
        nonlocal step
        step += 1
        pct = min(99, int(100 * step / total_steps))
        if on_progress:
            on_progress(
                {
                    "message": message,
                    "percent": pct,
                    "device_id": device_id,
                    "busy": True,
                }
            )

    for raw in targets:
        dev = EdgeDevice(
            id=str(raw.get("id") or raw.get("name") or raw.get("host")),
            name=str(raw.get("name") or raw.get("host")),
            host=str(raw.get("host") or "").strip(),
            port=int(raw.get("port") or 22),
            username=str(raw.get("username") or "root"),
            password=str(raw.get("password") or ""),
            remote_dir=str(raw.get("remote_dir") or "/userdata/models").rstrip("/")
            or "/userdata/models",
            selected=True,
            model=str(raw.get("model") or "待下发"),
        )
        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        try:
            _prog(f"连接 {dev.name}（{dev.host}）…", dev.id)
            client.connect(
                hostname=dev.host,
                port=dev.port,
                username=dev.username,
                password=dev.password or None,
                timeout=15,
                allow_agent=True,
                look_for_keys=True,
            )
            sftp = client.open_sftp()
            try:
                _ensure_remote_dir(sftp, dev.remote_dir)
                uploaded: list[str] = []
                for local in paths:
                    remote = f"{dev.remote_dir}/{local.name}"
                    _prog(f"上传 {local.name} → {dev.name}:{remote}", dev.id)

                    def _bytes_cb(transferred: int, total: int, name=local.name) -> None:
                        if not on_progress or not total:
                            return
                        frac = transferred / total
                        # 单文件内微调百分比展示
                        base = min(98, int(100 * step / total_steps))
                        on_progress(
                            {
                                "message": f"上传 {name} {transferred // 1024}KB / {total // 1024}KB",
                                "percent": min(99, base + int(frac * (100 // max(1, total_steps)))),
                                "device_id": dev.id,
                                "busy": True,
                            }
                        )

                    _sftp_put_with_progress(
                        sftp, local, remote, on_bytes=_bytes_cb
                    )
                    uploaded.append(remote)
            finally:
                sftp.close()

            package_name = paths[0].name
            results.append(
                {
                    "id": dev.id,
                    "name": dev.name,
                    "ok": True,
                    "model": package_name,
                    "remote_files": uploaded,
                    "message": f"已上传 {len(uploaded)} 个文件到 {dev.remote_dir}",
                }
            )
        except Exception as exc:  # noqa: BLE001
            results.append(
                {
                    "id": dev.id,
                    "name": dev.name,
                    "ok": False,
                    "model": dev.model,
                    "remote_files": [],
                    "message": str(exc),
                }
            )
        finally:
            try:
                client.close()
            except Exception:  # noqa: BLE001
                pass
            time.sleep(0.05)

    ok_n = sum(1 for r in results if r.get("ok"))
    fail_n = len(results) - ok_n
    if ok_n == 0:
        msg = f"下发失败：{fail_n} 台设备均未成功"
        ok = False
    elif fail_n:
        msg = f"部分成功：{ok_n} 台成功，{fail_n} 台失败"
        ok = True
    else:
        msg = f"下发完成：{ok_n} 台设备已收到模型文件"
        ok = True
    if on_progress:
        on_progress({"message": msg, "percent": 100, "busy": False})
    return DeployResult(ok=ok, message=msg, results=results)
