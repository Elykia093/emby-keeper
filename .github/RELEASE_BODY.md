## What's Changed

- 修复惊蛰（`@JingzheProbot`）签到：使用图像模型计算图片算式，只点击与答案完全匹配的数字按钮。无法确认答案时不猜测，也不发送文字答案。
- 兼容机器人直接编辑原消息显示结果的流程，避免将“尚未能签到成功”或“签到成功后可获得花币”等文案误判为成功。同一道题重复推送时不再重复点击或消耗重试次数。

## 升级说明

- 从 `v7.6.10` 升级时，原有 `jingzhe` 站点名和启用配置继续有效。算式验证需要支持图片输入的模型，已配置 `[checkiner.ai]` 的用户可沿用现有配置。首次配置请参考[惊蛰算式按钮验证](https://github.com/Elykia093/emby-keeper/blob/v7.6.11/docs/guide/配置文件.md#惊蛰算式按钮验证)。
- 本仓库不向上游 PyPI 项目发布版本，请使用 Docker 镜像或本 Release 的安装包、wheel / 源码包。

**Full Changelog**: https://github.com/Elykia093/emby-keeper/compare/v7.6.10...v7.6.11
