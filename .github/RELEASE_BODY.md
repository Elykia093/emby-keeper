## What's Changed

1. 优化結束バンド签到日志：在控制台输出签到启动、状态查询、提交和令牌重试进度；该签到器仍需在站点列表中显式启用。
2. 修复結束バンド访问令牌保存：移除配置文件写入，令牌只通过缓存保存；配置 MongoDB 时可跨重启持久化到 MongoDB。

## 升级说明

- 无需修改现有配置；回退到 `v7.6.8` 无需额外配置迁移。
- 本仓库不向上游 PyPI 项目发布版本，请使用 Docker 镜像或本 Release 的安装包、wheel / 源码包。

**Full Changelog**: https://github.com/Elykia093/emby-keeper/compare/v7.6.8...v7.6.9
