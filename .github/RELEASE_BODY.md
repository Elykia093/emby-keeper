## What's Changed

1. 调整結束バンド访问令牌保存：全局令牌同步保存到 `[checkiner.plusemby]` 和缓存；账号级令牌按账号缓存，配置了账号密码时令牌失效会自动清理并重新登录。

## 升级说明

- 无需修改现有配置；回退到 `v7.6.7` 无需额外配置迁移。
- 本仓库不向上游 PyPI 项目发布版本，请使用 Docker 镜像或本 Release 的安装包、wheel / 源码包。

**Full Changelog**: https://github.com/Elykia093/emby-keeper/compare/v7.6.7...v7.6.8
