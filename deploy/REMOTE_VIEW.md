# 跨局域网只读 Dashboard

浏览器通过 HTTPS 登录，WebSocket 接收状态、回执和日志，JPEG 接口读取相机画面。隧道客户端在网关主机上主动连接中继，因此现场路由器无需配置入站端口转发。

```text
异地浏览器 → cpolar HTTPS 域名 → 已建立的出站隧道
          → 网关主机 127.0.0.1:18942 → 已运行网关的状态与相机缓存
```

双板现场的网关和数据库在感知塔，入口应配在感知塔。后续整套系统迁至独立板时，这两项一起迁移。远程端复用已有采集结果，网关继续使用原数据库、原联锁和原安全箍会话。

## 1. 给现有网关增加查看入口

安装包含 `create_viewer_app` 的后端与对应的前端构建。为每台需要远程查看的机器人选择独立端口和查看口令。以下以使用标准服务模板的 PiPER 为例。在网关主机执行，现场已有同名口令文件时沿用它。

```sh
sudo install -d -m 0700 /etc/safetyhoop/viewers
sudo sh -eu -c 'umask 077; set -C; openssl rand -hex 24 > /etc/safetyhoop/viewers/piper-lab.password'
sudo systemctl edit safetyhoop-gateway@piper-lab.service
```

在该服务的 drop-in 中写入以下设置。systemd 会把口令文件交给该网关进程使用。

```ini
[Service]
LoadCredential=viewer.password:/etc/safetyhoop/viewers/piper-lab.password
Environment=SAFETYHOOP_VIEWER_PASSWORD_FILE=/run/credentials/safetyhoop-gateway@piper-lab.service/viewer.password
Environment=SAFETYHOOP_VIEWER_PORT=18942
```

凭据路径中的服务名须与实际网关一致。若使用早期实验部署，在实际运行 `python -m safetyhoop` 的网关服务上设置相同环境变量。在安排好的更新窗口重启对应网关以加载监听配置。只读入口与本地操作台属于同一进程，网关重启期间两个页面都会短暂断开。保持已登记的数据库路径。

```sh
sudo systemctl restart safetyhoop-gateway@piper-lab.service
ss -ltn 'sport = :18942'
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:18942/
```

预期只监听回环地址，未登录访问首页显示查看账号登录表单，直接访问状态 API 返回 401。操作员将查看口令通过现场的凭据管理方式分发给授权查看者。只读监听不注册任何运动、停机、放行或安全箍设备路由。

## 2. 配置出站隧道

在同一台主机已登录的 cpolar 客户端配置中，把下段合并到现有 `tunnels`。保留已有条目。使用新签发的账号令牌；此前在聊天里出现过的令牌应先在账号后台轮换。

```yaml
tunnels:
  hoop-view:
    proto: http
    addr: 127.0.0.1:18942
    bind_tls: true
    inspect: false
```

只发布 HTTPS，保留外部 Host，浏览器 WebSocket 的 Origin 需要与该 HTTPS 主机完全一致。HTTP 隧道的外层 TLS 由 cpolar 终止，中继服务能处理画面和查看凭据。现场若要求中继无法读取内容，应改用组织管理的私有加密网络。此处的映射目标仅为独立查看端口。

已有常驻客户端时，通过其隧道管理界面启动 `hoop-view`。单独验证可执行 `cpolar start hoop-view`。从客户端的「在线隧道列表」复制 HTTPS 地址。在不同局域网或手机蜂窝网上打开，使用 `viewer` 和独立查看口令登录。需要长期不变的书签时，在账号中配置保留域名。停止 `hoop-view` 即可关闭远程访问，现场继续运行。[cpolar 官方配置说明](https://www.cpolar.com/docs)

## 3. 验收

- 页面标注「远程只读」，能看到相机、心跳、联锁状态和日志，无停机及人工审核按钮。
- 公网查看页使用登录表单取得 7 天的 HTTPS 只读会话，每秒通过已鉴权的 `GET /api/viewer/snapshot` 刷新；响应必须含 `view_only: true`。有新鲜相机帧时 `/api/frame.jpg` 为 200。若登录返回 403，核对外部 HTTPS Origin 和隧道保留的 Host。
- 凭据错误返回 401。即使以查看账号直接请求 `POST /api/stop-challenge`，入口也应返回 404。断开外网隧道后，本地操作台仍可访问。

## 与 GShub 的对应关系

本台感知塔历史服务清单中有 `gshub-provisiond.service`、`data_receive.service`、`robot-sport.service` 和 `webrtc_publisher.service`。这些记录支持将设备管理、数据接收、运动控制和视频发布分开考察。现有证据尚不能确定 GShub 的公网域名、信令和中继服务、NAT 穿透方式或账户鉴权。这里的 cpolar HTTPS 隧道是安全箍自己的实现选型。

本次已用独立 RK3588 上的隔离模拟网关和桌面浏览器验证真实跨主机链路。测试以 SSH 隧道传输、在浏览器入口终止 HTTPS，读取到新鲜心跳和一路图像。查看账户请求停机挑战返回 404。此项验证覆盖 Dashboard 经反向代理工作所需的 Host、Origin、WebSocket 和认证行为。生产 cpolar 域名、蜂窝网络与实机画面仍待现场联验。

独立板 RANGER 的隧道服务为 `safetyhoop-cpolar-ranger`。可在板上运行以下命令查询最近一次分配的 HTTPS 地址。

```sh
sudo journalctl -b -u safetyhoop-cpolar-ranger -o cat | grep "Tunnel established at https://" | tail -1
```

## 四机型公网模拟控制台

独立板使用 `safetyhoop-public-demo.service` 承载四机型模拟，cpolar 仍指向回环端口 18942。该端口与真机只读监听须使用不同端口。模拟服务使用原查看口令登录，允许同源请求操作模拟急停、审核放行和模拟入侵。它只加载模拟驱动，四种机型的感知面板均使用原模拟测试区画面 demo-camera.jpg。局域网 RANGER 网关仍在 8895。

新模拟操作写入 `/var/lib/safetyhoop-public-demo/demo.sqlite3`。页面按选中的机型展示日志，可切换至「实机历史日志」查看原库最近 60 条事件。通过服务参数 `--history-db MODEL=/absolute/path/to/gateway.sqlite3` 绑定既有的单机型网关库，以 SQLite 只读方式打开。旧感知塔离线时，可在恢复后通过 SQLite backup 生成一致的历史快照再绑定。

公网账号和会话保存在模拟库的 console_users、console_sessions 表。密码使用 scrypt 加盐散列，会话只保存令牌摘要，有效期 7 天。服务重启后会话继续有效，修改密码会撤销该账号所有旧会话。viewer 首次从原查看口令初始化，后续使用数据库中的密码。顶部个人信息入口可修改显示名称、邮箱、组织和密码，并退出登录。邮箱为个人资料字段。

注册入口为 `/viewer/register`，仅在公网模拟实例启用。账号为 3–32 位小写字母、数字或下划线，以字母开头，密码为 12–128 个字符。注册成功后签发七天会话。初始 viewer 与新用户均使用同一套个人信息和密码管理；资料与会话按账号管理，模拟设备状态和审计记录为此控制台共享数据。用户数据持久保存在 `/var/lib/safetyhoop-public-demo/demo.sqlite3` 的 `console_users` 和 `console_sessions`，备份该库会同时包含账号数据和模拟日志。
