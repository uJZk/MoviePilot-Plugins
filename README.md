# MoviePilot 色花堂签到插件

本仓库提供适用于 MoviePilot V2 和 V3 的色花堂签到插件。

## AntiCAP 识别建议

插件可选用本地 AntiCAP 为验证码提供识别建议，默认关闭。滑块和旋转建议可以应用后手动调整；点选结果仅供参考。验证码仍由用户手动提交。

AntiCAP 及其依赖不会随插件自动安装。在使用 `uv` 的 MoviePilot Python 环境中，可安装 CPU 版本：

```sh
uv pip install --torch-backend cpu 'AntiCAP==3.3.5'
```

该命令必须在 MoviePilot 实际使用的 Python 环境中执行；容器重建可能需要重新安装。AntiCAP 上游声明支持的 Python 版本有限，其他 MoviePilot 环境可能需要不同的依赖配置。安装后在插件设置中启用 AntiCAP；无法加载或识别超时时仍可手动完成验证码。

启用后，插件会在后台下载点选模型到插件数据目录，应确保该目录可写并持久化。验证码有效期较短，模型加载完成前仍可手动操作。
