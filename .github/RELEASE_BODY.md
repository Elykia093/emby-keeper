## What's Changed

1. 调整結束バンド签到：改用 `@Bocchi_the_Roc_bot` 的 Telegram MINIAPP 授权与签到，提交后复核今日签到状态；保留 `plusemby` 站点名，无需网站账号密码或访问令牌，支持 YesCaptcha 验证，验证配置接口明确返回失败时停止提交。
2. 新增这只猫签到器：通过 `@zzmeb_bot` 的 Telegram MINIAPP 登录和签到，使用 `zzm` 显式启用；已签到时跳过提交，提交后按今日签到状态确认结果，后续积分增减或缺失不再导致误报失败。
3. 修复 CC 公益签到：兼容正文和图片说明中的菜单，优先处理成功和失败结果，避免带菜单的结果回复重复点击或漏掉重试。
4. 修复飞了个喵签到：正确处理“未签到成功”和查询失败等文案，避免误报成功或已签到，结果回复保留菜单时不再重复点击，验证码图片继续按原流程处理。

## 升级说明

- 从 `v7.6.9` 升级时，結束バンド的 `url`、`username`、`password`、`access_token` 已不再需要，可移除旧 `[checkiner.plusemby]` 中的这些字段；MINIAPP 登录令牌不会写入配置文件或持久化缓存。若回退到 `v7.6.9`，需恢复该版本所需的网站登录配置。
- 結束バンド和这只猫均默认禁用，可在 `[site].checkiner` 中加入 `"+plusemby"`、`"+zzm"`，在默认站点之外启用；当前 Telegram 账号须先在对应机器人中绑定并开通站点账号。
- 結束バンド要求 Turnstile 验证时，配置全局 `[turnstile].yescaptcha_key` 或环境变量 `YESCAPTCHA_KEY` / `YESCAPTCHA_API_KEY`；这只猫当前签到流程无需 YesCaptcha 配置。
- 本仓库不向上游 PyPI 项目发布版本，请使用 Docker 镜像或本 Release 的安装包、wheel / 源码包。

**Full Changelog**: https://github.com/Elykia093/emby-keeper/compare/v7.6.9...v7.6.10
