# 端侧智能平台 EdgeAI Studio

界面来自 [`edgeai_studio/web/studio_code.html`](edgeai_studio/web/studio_code.html)（外观不变）。  
`anylabeling` 仅作隐藏后端：导入图片/文件夹时写入真实标注模块，再同步回产品界面展示。

开发计划见 [`docs/开发计划.md`](docs/开发计划.md)；分项需求在 [`docs/requirements/`](docs/requirements/)。

## 运行

```bat
启动端侧智能平台.bat
```

或：

```bat
.venv\Scripts\activate
uv pip install -e .
python -m edgeai_studio
```

可选：`".[train]"`（训练）、`".[deploy]"`（SSH 下发）、`".[cpu]"` / `".[gpu]"`（AI 预标，按需）。
