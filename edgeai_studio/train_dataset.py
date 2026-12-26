"""训练数据集路径解析与校验（YOLO detect / data.yaml）。"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path


_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


@dataclass(frozen=True)
class TrainDatasetInfo:
    """校验通过后供界面与后续训练使用的摘要。"""

    data_yaml: str
    root: str
    train_images_dir: str
    labels_dir: str
    image_count: int
    label_count: int
    class_names: tuple[str, ...]
    display_name: str

    def to_js_dict(self) -> dict:
        d = asdict(self)
        d["class_names"] = list(self.class_names)
        return d


def _parse_simple_data_yaml(text: str) -> dict[str, str | list[str]]:
    """解析一期常用的扁平 data.yaml（无依赖 PyYAML）。"""
    path_val = ""
    train_val = "images"
    names: list[str] = []
    in_names = False
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("names:"):
            in_names = True
            rest = line[len("names:") :].strip()
            if rest.startswith("[") and rest.endswith("]"):
                inner = rest[1:-1].strip()
                if inner:
                    names = [
                        x.strip().strip("'\"")
                        for x in inner.split(",")
                        if x.strip()
                    ]
                in_names = False
            continue
        if in_names:
            # 形如 "0: uav" 或 "- uav"
            if ":" in line:
                names.append(line.split(":", 1)[1].strip().strip("'\""))
            elif line.startswith("-"):
                names.append(line[1:].strip().strip("'\""))
            else:
                in_names = False
            continue
        if ":" not in line:
            continue
        key, val = line.split(":", 1)
        key, val = key.strip(), val.strip().strip("'\"")
        if key == "path":
            path_val = val
        elif key == "train":
            train_val = val or "images"
    return {"path": path_val, "train": train_val, "names": names}


def resolve_data_yaml(selected: Path) -> Path:
    """选择 data.yaml 文件，或选择含 data.yaml 的数据集根目录。"""
    selected = selected.expanduser().resolve()
    if selected.is_file():
        if selected.suffix.lower() not in {".yaml", ".yml"}:
            raise ValueError("请选择 data.yaml（或含该文件的数据集目录）")
        return selected
    if selected.is_dir():
        for name in ("data.yaml", "data.yml"):
            cand = selected / name
            if cand.is_file():
                return cand.resolve()
        raise ValueError(f"目录中未找到 data.yaml：{selected}")
    raise ValueError(f"路径不存在：{selected}")


def _count_images(dir_path: Path) -> int:
    if not dir_path.is_dir():
        return 0
    return sum(1 for p in dir_path.iterdir() if p.suffix.lower() in _IMAGE_EXTS)


def _count_labels(dir_path: Path) -> int:
    if not dir_path.is_dir():
        return 0
    return sum(1 for p in dir_path.iterdir() if p.suffix.lower() == ".txt")


def inspect_train_dataset(selected: str | Path) -> TrainDatasetInfo:
    """解析并校验 YOLO 训练数据；失败抛 ValueError（中文说明）。"""
    yaml_path = resolve_data_yaml(Path(selected))
    parsed = _parse_simple_data_yaml(yaml_path.read_text(encoding="utf-8"))
    root = Path(str(parsed["path"])).expanduser() if parsed["path"] else yaml_path.parent
    if not root.is_absolute():
        root = (yaml_path.parent / root).resolve()
    else:
        root = root.resolve()

    train_rel = str(parsed["train"] or "images").replace("\\", "/").lstrip("./")
    # Ultralytics：labels 与 images 同级目录名替换
    images_dir = (root / train_rel).resolve()
    if "images" in train_rel.replace("\\", "/").split("/"):
        labels_rel = train_rel.replace("images", "labels")
    else:
        labels_rel = "labels"
    labels_dir = (root / labels_rel).resolve()

    if not images_dir.is_dir():
        raise ValueError(f"找不到训练图片目录：{images_dir}")
    if not labels_dir.is_dir():
        raise ValueError(f"找不到标签目录：{labels_dir}")

    # 联接/符号链接把 images 解析成 frame 等时，Ultralytics 按路径名替换会找不到 labels
    train_parts = train_rel.replace("\\", "/").split("/")
    if "images" in train_parts and images_dir.name.lower() != "images":
        raise ValueError(
            f"图片路径「{train_rel}」实际解析为「{images_dir}」（多为目录联接）。"
            "Ultralytics 无法据此配对 labels，训练会失败。"
            "请改选标准 YOLO 目录下的 data.yaml（需含真实名为 images/ 与 labels/ 的文件夹，"
            "例如 …\\yolo_train\\data.yaml），或取消 images→其它目录的联接。"
        )

    image_count = _count_images(images_dir)
    label_count = _count_labels(labels_dir)
    if image_count <= 0:
        raise ValueError(f"图片目录为空：{images_dir}")
    if label_count <= 0:
        raise ValueError(f"标签目录为空：{labels_dir}")

    names = tuple(str(n) for n in (parsed["names"] or ()) if str(n).strip())
    if not names:
        classes_txt = root / "classes.txt"
        if classes_txt.is_file():
            names = tuple(
                ln.strip()
                for ln in classes_txt.read_text(encoding="utf-8").splitlines()
                if ln.strip() and not ln.strip().startswith("#")
            )
    if not names:
        raise ValueError("data.yaml 中无类别名，且缺少 classes.txt")

    display = root.name or yaml_path.stem
    return TrainDatasetInfo(
        data_yaml=str(yaml_path),
        root=str(root),
        train_images_dir=str(images_dir),
        labels_dir=str(labels_dir),
        image_count=image_count,
        label_count=label_count,
        class_names=names,
        display_name=display,
    )


def _self_check() -> None:
    """最小自检：解析样例文本逻辑。"""
    sample = (
        "path: C:/tmp/demo\n"
        "train: images\n"
        "val: images\n"
        "names:\n"
        "  0: uav\n"
    )
    parsed = _parse_simple_data_yaml(sample)
    assert parsed["path"] == "C:/tmp/demo"
    assert parsed["train"] == "images"
    assert parsed["names"] == ["uav"], parsed["names"]


if __name__ == "__main__":
    _self_check()
    print("train_dataset self-check OK")
