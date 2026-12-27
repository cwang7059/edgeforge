# 安装包与预置权重（交付说明）

**状态：** 流程与约定已文档化；正式 PyInstaller/Nuitka 产物按版本裁剪发布。

## 目标

1. 用户安装后可直接启动 Studio，无需先配开发环境。
2. 常用 YOLO 预训练权重可预置到 `userdata/pretrained/`，免首次开训下载。
3. AI 预标权重仍按镜像源按需下载，缓存目录可在预标弹窗「查看缓存」管理。

## 预置训练权重

将下列文件放入发行包旁的 `userdata/pretrained/`（或首次启动后复制到该目录）：

- `yolov8n.pt`（默认推荐，体积小）
- 按需：`yolov8s.pt` / `yolov8m.pt` 等

应用内「本地管理 → 存储 → 权重缓存」可查看/删除已缓存权重。

## 推荐打包方式（PyInstaller 概要）

```text
pip install -e ".[train,deploy,cpu]"
pip install pyinstaller
pyinstaller --noconfirm --windowed --name EdgeAI-Studio ^
  --collect-all edgeai_studio --collect-all anylabeling ^
  --add-data "edgeai_studio/web;edgeai_studio/web" ^
  edgeai_studio/app.py
```

注意：

- WebEngine / Qt 插件需随包收集；体积大属正常。
- `userdata/` 建议放在可写用户目录，不要打进只读安装树。
- CUDA / `rknn-toolkit2` **不要**默认打进通用安装包；按可选组件说明安装。

## RKNN

- Studio 部署页提供「转换为 RKNN」（需本机已装 `rknn-toolkit2`，常见于 Linux x86_64）。
- 未安装工具链时仍会尽量保证 ONNX 就绪，并给出中文提示。

## 体积裁剪建议

| 项 | 建议 |
|----|------|
| 默认 extras | `train` + `deploy` + `cpu`；GPU 单独说明 |
| 预训练 | 只预置 `n` 规格；更大规格首次下载 |
| 文档/测试数据 | 不打入安装包 |
| AnyLabeling 资源 | 仅保留运行所需 `configs/resources` |
