# Mac 本机 Dashboard 与固定公网入口

当前部署为四机型模拟环境，不连接真实机器人。

- 本机： http://127.0.0.1:18945/ （仅回环监听）
- 公网： https://safetyring.cpolar.cn/ （登录认证，7 天会话）
- 新用户： https://safetyring.cpolar.cn/viewer/register
- cpolar 区域：cn，对应控制台 China；保留子域名 safetyring。
- 公网映射：127.0.0.1:18942。不要将无认证的 18945 端口发布到公网。

本机运行目录为 `runtime/local-public/`，包含持久化 `demo.sqlite3`、私有 cpolar 配置、初始 viewer 口令及日志；目录不纳入 Git。板端暂不可达，本次没有导入或修改 RK3588 的账号、数据库和服务。新注册账号只保存于本机数据库。

`~/Library/LaunchAgents/com.embsafe.dashboard.plist` 和 `com.embsafe.cpolar.plist` 由 launchd 管理，登录 Mac 后自启动，异常退出自动重启。Mac 必须开机、保持联网且不处于睡眠状态；固定域名不代表服务在 Mac 关机时仍在线。

查看运行状态：

```sh
launchctl print gui/$(id -u)/com.embsafe.dashboard
launchctl print gui/$(id -u)/com.embsafe.cpolar
```

手动重启：

```sh
launchctl kickstart -k gui/$(id -u)/com.embsafe.dashboard
launchctl kickstart -k gui/$(id -u)/com.embsafe.cpolar
```

本机 Python 依赖位于 `.venv`，cpolar 客户端位于 `runtime/local-public/bin/cpolar`。若移动项目目录，需要更新两个 LaunchAgent 的绝对路径。登录测试已验证公网四机型数据、刷新后会话保持及 7 天有效期。

## 安全算法管理

独立页面 `/algorithms` 支持中英文、上传 `.py` / `.onnx` / `.zip`（单文件 20 MB 内）、按机器人选择与清除选择。算法文件、SHA-256 摘要和选择记录保存在同一 SQLite 数据库的 `algorithms`、`algorithm_selections` 表，上传与选择写入事件日志。所有登录用户共享本机算法库与机器人配置；真实远程只读入口仅可查看。

当前仅存档和保存期望配置，不执行 Python、不加载模型、不解压文件，不改变联锁控制。执行器对接尚未实现。

接口：
- `GET /api/algorithms`：算法元数据、每台机器人的选择、是否允许修改及执行器连接状态。
- `POST /api/algorithms?name=...&version=...&filename=...&model=...`：请求体为原始文件，`model` 为机型 ID 或 `all`。
- `POST /api/algorithms/selection`：JSON `{ "robot_id": "piper", "algorithm_id": "..." }`，传 `null` 清除选择。

公网接口继承登录认证和同源校验；上传内容不会作为静态资源提供。
