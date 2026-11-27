# MoviePilot 色花堂签到插件

本仓库提供适用于 MoviePilot V3 的色花堂签到插件。

## AntiCAP 识别建议

插件使用本地 AntiCAP 自动识别并提交验证码。启用 AntiCAP 和每日随机自动签到后，插件会在指定的时间范围内运行；可设置每个账号整次签到失败后的最大重试次数。点选识别的完整性和顺序不能保证，验证失败会消耗重试次数。

AntiCAP 及其依赖不会随插件自动安装。在使用 `uv` 的 MoviePilot Python 环境中，可安装 CPU 版本：

```sh
uv pip install --torch-backend cpu 'AntiCAP==3.3.5'
```

该命令必须在 MoviePilot 实际使用的 Python 环境中执行；容器重建可能需要重新安装。AntiCAP 上游声明支持的 Python 版本有限，其他 MoviePilot 环境可能需要不同的依赖配置。安装后在插件设置中启用 AntiCAP 和每日随机自动签到；依赖缺失或识别失败时本次签到会失败。

启用后，插件会在后台下载点选模型到插件数据目录，应确保该目录可写并持久化。验证码有效期较短，模型加载未完成时识别可能超时。
