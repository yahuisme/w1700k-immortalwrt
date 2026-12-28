# ARM64 构建环境

工作流从固定摘要的 Debian ARM64 基础镜像构建容器，按实际镜像 ID 启动。镜像不预装固件源码、固件工具链或编译缓存。

- **Go**：校验官方 ARM64 归档的 SHA-256 后，将引导工具安装到 `/usr/lib/go`。最终编译器仍由软件包源的配方构建；[Go 主机缓存](../scripts/go_host.py)仅在输入匹配、产物校验通过时复用编译结果。
- **编译缓存**：`/compiler` 下的 `ccache`、`go-build` 和 `go-host` 共用原有归档和预算。`ccache` 同时挂载到 `/ghcache`，旧版平铺归档在挂载前迁入该子目录。工具链键变化时只清空两类 Go 缓存。
- **LLVM**：镜像不提供主机 LLVM。若最终配置启用 `CONFIG_USE_LLVM_HOST=y`，工作流会停止。
- **缓存**：工具链缓存键包含[构建环境指纹](../scripts/builder_fingerprint.py)，涵盖配方、架构和实际安装的软件包。新工具链归档使用 PAX tar 和 zstd，恢复时兼容旧 gzip 归档。

## 检查构建环境

将仓库的 `docker/` 目录挂载到新容器的 `/builder-context`，在容器内运行：

```sh
bash /builder-context/smoke.sh
```

看到 `SMOKE PASS (no compilation)` 表示依赖、Go、Git 和归档工具检查通过。该脚本不编译固件。

[构建环境测试](../tests/test_builder_image.py) · [缓存键与恢复规则](../tests/CACHE_KEY_REVIEW.md) · [引导工具缓存依据](../tests/BOOTSTRAP_SOURCE_REVIEW.md)
