# GLiNER2.5-Decide 编排工作台

在 GLiNER2 仓库根目录使用 notebook 的 Python 环境启动本地服务。

```sh
.venv/bin/python -m orchestration_web.server
```

打开 [http://127.0.0.1:7860](http://127.0.0.1:7860)。网页启动后可以先编辑需求、选择案例。点击「加载模型」才会读取本地基础模型和已训练的编排头，待模型就绪后点击「运行推理」。

页面顶部的「卸载模型」会释放模型权重并清理 MPS 缓存。服务继续运行，页面保留输入和上次结果。点「加载模型」可恢复推理。

需要在启动时自动加载模型时，传入 `--auto-load`。默认优先使用 MPS，CPU 可通过 `--device cpu` 指定。文件路径默认沿用训练脚本，可用 `--model-dir`、`--heads` 指定其他兼容权重。

- 基础模型目录是 `~/models/GLiNER2.5-Decide`。
- 编排头是 `runs/orchestration-pilot-v1/heads.pt`，从仓库根目录运行 `.venv/bin/python -m scripts.train_orchestration_pilot` 可训练并保存权重。
- 模型加载耗时包含初始化环境、读取权重和模型就绪。推理耗时包含分词、编码、打分和解码。
- 转移矩阵显示路线头的原始分数。黄色标记全局最高分，紫色轮廓标记实际解码路径。通用请求会保留矩阵供检查，并返回空 `plan`。
- 本地页面支持最多 2,048 个模型输入 token，包含工具历史和候选说明。过长时页面会提示缩短文本。

工作台输出编排计划。计划中的工具仍需由上层应用执行。

## Eureka 对比

启动工作台前设置 `EUREKA_BASE_URL` 和 `EUREKA_TEST_USER_ID`，页面即可开启「对比 Eureka」。可选变量是 `EUREKA_TEST_TENANT_ID`、`EUREKA_TEST_LANGUAGE` 和 `EUREKA_TEST_MODEL`，默认分别为 `test-tenant`、`zh-CN` 和 `Claude`。

开启对比后，「运行对比」将当前需求文本同时交给 GLiNER2.5 和 Eureka。Eureka 创建新会话后，工作台自动订阅 SSE。右栏的「停止生成」会向 Eureka 提交会话中断请求。工具历史由 GLiNER2.5 使用。

服务器部署使用 `--host` 绑定服务器的内网地址，并使用 `--allow-client` 指定可访问的客户端 IPv4 地址或 CIDR 网段。当前放行 `192.168.3.0/24`，入口是 [服务器工作台](http://192.168.3.210:7860/)。

同一个工作台进程的模型加载状态由访问者共享。每次 Eureka 对比创建独立会话，「停止生成」作用于当前对比的会话。
