## What's Changed

- 优化 `templ_a<机器人名>` 私聊签到：签到成功后先停止监听，等待 10 秒再将会话标为已读，减少 EchoFlix 等机器人随后发送的奖励通知残留未读的情况。
- 机器人回复“今日已签到”或签到失败时不额外等待。其他签到模板和内置站点的处理时机保持不变。

## 升级说明

- 从 `v7.6.11` 升级时无需修改配置，原有的 `templ_a<echoflix_bot>` 等站点会自动使用新的等待时间。
- 本仓库不向上游 PyPI 项目发布版本，请使用 Docker 镜像或本 Release 的安装包、wheel / 源码包。

**Full Changelog**: https://github.com/Elykia093/emby-keeper/compare/v7.6.11...v7.6.12
