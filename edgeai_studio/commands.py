"""Frozen studio:// command catalog (cmd ↔ JS getter/callback ↔ 域).

新增桥接命令时：先登记到 ``STUDIO_COMMANDS``，再在
``StudioMainWindow._build_command_handlers`` 接线。禁止只改字符串散落点。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CommandSpec:
    """One studio:// host command and its JS contract."""

    cmd: str
    summary: str
    domain: str  # window | import | train | deploy | ai
    js_getter: str | None = None
    js_ok: str | None = None
    js_progress: str | None = None
    js_failed: str | None = None


STUDIO_COMMANDS: tuple[CommandSpec, ...] = (
    # window chrome / nav
    CommandSpec("minimize", "最小化窗口", "window"),
    CommandSpec("maximize", "最大化/还原", "window"),
    CommandSpec("restore", "最大化/还原", "window"),
    CommandSpec("close", "请求关闭窗口（先走 UI 确认）", "window"),
    CommandSpec("close-confirmed", "确认后关闭窗口", "window"),
    CommandSpec("reload", "刷新原型页", "window"),
    CommandSpec("annotate", "切到标注页", "window"),
    CommandSpec("dataset", "切到数据集页", "window"),
    CommandSpec("train", "切到训练页", "window"),
    CommandSpec("deploy", "切到部署页", "window"),
    CommandSpec("page", "按 path 切页", "window"),
    # import
    CommandSpec(
        "import-images",
        "导入图片",
        "import",
        js_progress="onImportProgress",
        js_ok="onStudioImagesImported",
    ),
    CommandSpec(
        "import-folder",
        "导入文件夹",
        "import",
        js_progress="onImportProgress",
        js_ok="onStudioImagesImported",
    ),
    CommandSpec(
        "import-video",
        "导入视频抽帧",
        "import",
        js_progress="onImportProgress",
        js_ok="onStudioImagesImported",
    ),
    # label io
    CommandSpec(
        "save-labels",
        "保存 sidecar 标注",
        "io",
        js_getter="getSavePayload",
        js_ok="onSaveLabelsResult",
    ),
    CommandSpec(
        "export-yolo",
        "导出 YOLO 工程",
        "io",
        js_getter="getSavePayload",
        js_ok="onExportYoloResult",
    ),
    CommandSpec(
        "export-coco",
        "导出 COCO 工程包",
        "io",
        js_getter="getSavePayload",
        js_ok="onExportCocoResult",
    ),
    CommandSpec(
        "session-save",
        "保存标注工作台草稿",
        "io",
        js_getter="getSessionPayload",
        js_ok="onSessionSaveResult",
    ),
    CommandSpec(
        "session-load",
        "加载标注工作台草稿",
        "io",
        js_ok="onStudioSessionLoaded",
    ),
    CommandSpec(
        "session-clear",
        "清除标注工作台草稿",
        "io",
        js_ok="onSessionClearResult",
    ),
    CommandSpec(
        "datasets-list",
        "列出 userdata/datasets 历史导出",
        "io",
        js_ok="onExportedDatasetsListed",
    ),
    CommandSpec(
        "datasets-delete",
        "删除历史导出数据集 (?path=)",
        "io",
        js_ok="onExportedDatasetDeleted",
    ),
    CommandSpec(
        "datasets-use",
        "选用历史导出数据集用于训练 (?path=)",
        "io",
        js_ok="onExportedDatasetUseResult",
    ),
    CommandSpec(
        "datasets-preview",
        "预览历史导出标注框 (?path=)",
        "io",
        js_ok="onExportedDatasetPreview",
    ),
    CommandSpec(
        "datasets-load",
        "载入历史导出到标注工作台 (?path=)",
        "io",
        js_ok="onExportedDatasetLoadResult",
    ),
    CommandSpec(
        "datasets-meta",
        "更新导出数据集名称/备注",
        "io",
        js_getter="getDatasetMetaPayload",
        js_ok="onDatasetMetaSaved",
    ),
    # manage
    CommandSpec(
        "archive-list",
        "列出会话归档",
        "manage",
        js_ok="onArchivesListed",
    ),
    CommandSpec(
        "archive-save",
        "命名归档当前标注会话",
        "manage",
        js_getter="getArchiveSavePayload",
        js_ok="onArchiveSaveResult",
    ),
    CommandSpec(
        "archive-load",
        "恢复会话归档到工作台",
        "manage",
        js_ok="onArchiveLoadResult",
    ),
    CommandSpec(
        "archive-delete",
        "删除会话归档",
        "manage",
        js_ok="onArchiveDeleted",
    ),
    CommandSpec(
        "train-runs-list",
        "列出训练产物",
        "manage",
        js_ok="onTrainRunsListed",
    ),
    CommandSpec(
        "train-runs-delete",
        "删除训练产物目录",
        "manage",
        js_ok="onTrainRunDeleted",
    ),
    CommandSpec(
        "storage-stats",
        "统计 userdata 磁盘占用",
        "manage",
        js_ok="onStorageStats",
    ),
    CommandSpec(
        "storage-cleanup",
        "清理旧数据集/训练产物",
        "manage",
        js_ok="onStorageCleanupResult",
    ),
    CommandSpec(
        "backup-create",
        "创建 userdata 关键子集备份",
        "manage",
        js_ok="onBackupResult",
    ),
    CommandSpec(
        "backup-list",
        "列出本地备份包",
        "manage",
        js_ok="onBackupsListed",
    ),
    CommandSpec(
        "backup-verify",
        "校验备份 zip 完整性",
        "manage",
        js_ok="onBackupVerified",
    ),
    CommandSpec(
        "pretrained-list",
        "列出预训练权重缓存",
        "manage",
        js_ok="onPretrainedListed",
    ),
    CommandSpec(
        "pretrained-delete",
        "删除预训练权重缓存",
        "manage",
        js_ok="onPretrainedDeleted",
    ),
    CommandSpec(
        "tasks-list",
        "列出任务/批次",
        "manage",
        js_ok="onTasksListed",
    ),
    CommandSpec(
        "tasks-create",
        "创建任务/批次",
        "manage",
        js_getter="getTaskPayload",
        js_ok="onTaskMutated",
    ),
    CommandSpec(
        "tasks-update",
        "更新任务元数据",
        "manage",
        js_getter="getTaskPayload",
        js_ok="onTaskMutated",
    ),
    CommandSpec(
        "tasks-set-current",
        "设置当前任务",
        "manage",
        js_ok="onTaskMutated",
    ),
    CommandSpec(
        "tasks-delete",
        "删除任务（不删磁盘）",
        "manage",
        js_ok="onTaskMutated",
    ),
    CommandSpec(
        "tasks-lineage",
        "查看任务血缘链路",
        "manage",
        js_ok="onTaskLineage",
    ),
    CommandSpec(
        "tasks-qc-save",
        "保存当前任务质检汇总",
        "manage",
        js_getter="getQcSummaryPayload",
        js_ok="onQcSummarySaved",
    ),
    CommandSpec(
        "tasks-recommend-train",
        "标记任务推荐训练产物",
        "manage",
        js_ok="onTaskMutated",
    ),
    # train
    CommandSpec(
        "pick-train-dataset",
        "选择 data.yaml",
        "train",
        js_ok="onTrainDatasetPicked",
    ),
    CommandSpec(
        "start-train",
        "启动训练",
        "train",
        js_getter="getTrainRequest",
        js_progress="onTrainProgress",
        js_ok="onTrainFinished",
        js_failed="onTrainFailed",
    ),
    CommandSpec(
        "gpu-status",
        "推送 GPU 环境",
        "train",
        js_ok="onGpuEnv",
    ),
    CommandSpec(
        "fix-train-env",
        "一键修复训练环境",
        "train",
        js_progress="onFixTrainEnvProgress",
        js_ok="onFixTrainEnvResult",
    ),
    CommandSpec("cancel-fix-train-env", "取消环境安装", "train"),
    CommandSpec("open-path", "打开本地目录（?path= 或训练产物）", "train"),
    CommandSpec("open-train-dir", "打开训练产物目录", "train"),
    # history
    CommandSpec(
        "history-list",
        "列出本地复盘历史",
        "history",
        js_ok="onHistoryListed",
    ),
    # deploy
    CommandSpec(
        "devices-load",
        "加载设备列表",
        "deploy",
        js_ok="onDevicesLoaded",
    ),
    CommandSpec(
        "devices-save",
        "保存设备列表",
        "deploy",
        js_getter="getDevicesPayload",
        js_ok="onDevicesLoaded",
    ),
    CommandSpec(
        "device-probe",
        "探测单台设备",
        "deploy",
        js_getter="getProbeDevicePayload",
        js_ok="onDeviceProbeResult",
    ),
    CommandSpec(
        "deploy-start",
        "SSH 下发产物",
        "deploy",
        js_getter="getDeployPayload",
        js_progress="onDeployProgress",
        js_ok="onDeployResult",
    ),
    CommandSpec(
        "rknn-probe",
        "探测本机是否安装 rknn-toolkit2",
        "deploy",
        js_ok="onRknnProbeResult",
    ),
    CommandSpec(
        "rknn-convert",
        "PT/ONNX 转为 RKNN",
        "deploy",
        js_getter="getRknnConvertPayload",
        js_progress="onRknnConvertProgress",
        js_ok="onRknnConvertResult",
    ),
    # ai
    CommandSpec(
        "ai-models",
        "列出 AI 预标模型",
        "ai",
        js_ok="onAIModelsListed",
    ),
    CommandSpec(
        "ai-cache-list",
        "列出 AI 预标已缓存权重",
        "ai",
        js_ok="onAiCacheListed",
    ),
    CommandSpec(
        "ai-cache-delete",
        "删除 AI 预标缓存目录",
        "ai",
        js_ok="onAiCacheDeleted",
    ),
    CommandSpec(
        "ai-set-model-hub",
        "设置 AI 权重下载源",
        "ai",
        js_ok="onAIModelHubChanged",
    ),
    CommandSpec(
        "ai-run",
        "运行 AI 预标",
        "ai",
        js_getter="getAIInferPayload",
        js_progress="onAIInferProgress",
        js_ok="onAIInferResult",
    ),
)

COMMAND_BY_NAME: dict[str, CommandSpec] = {c.cmd: c for c in STUDIO_COMMANDS}
KNOWN_COMMANDS: frozenset[str] = frozenset(COMMAND_BY_NAME)
