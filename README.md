# stash_overwrite_tsopt

一个面向 Stash iOS/macOS 的覆写配置（`.stoverride`），在机场 Clash 订阅的基础上提供完整分流规则，并针对 Tailscale 访问做了优化。

## 订阅地址

在 Stash 中通过 URL 添加覆写配置：

```text
https://raw.githubusercontent.com/CakewthinSUm/stash_overwrite_tsopt/main/Stash-main.stoverride
```

[直接打开 Raw 配置](https://raw.githubusercontent.com/CakewthinSUm/stash_overwrite_tsopt/main/Stash-main.stoverride)

## 前置条件

- **Stash 5.1 beta 或更高版本**：地区策略组使用 `smart` 类型，5.0 及以下版本会加载失败。
- **一份机场 Clash 订阅作为基础配置**：本文件是覆写（overwrite），不是完整配置；节点来自基础订阅，覆写只负责 Tailscale 节点、DNS、策略组和分流规则。
- **Tailscale 节点认证**：首次导入后，在 Stash 的节点菜单中打开 Tailscale 页面完成登录（配置文件中未写 `auth-key`）。

## 功能概览

- **Tailscale 直连**：Tailnet 域名（`ts.net`）、IPv4（`100.64.0.0/10`）和 IPv6（`fd7a:115c:a1e0::/48`）走专用的 `Tailscale访问` 组；节点配置了 `benchmark-url`，可在代理列表中观察直连延迟（约 20–40 ms）与 DERP 中继（100 ms+）。策略组图标使用 Tailscale 官方 logo。MagicDNS 由 Stash 3.6+ 自动路由接管（本配置要求 5.1+）：MagicDNS 后缀与 Peer 地址会在规则之前直接交给 Tailscale 节点，节点上已显式写入 `auto-route-disabled: false`，因此不在 `nameserver-policy` 中指定 `100.100.100.100`；该地址只适用于系统另装官方 Tailscale 客户端、由外部客户端接管系统 DNS 的场景。
- **地区智能选路**：香港、台湾、新加坡、日本、美国、韩国六个 `smart` 组按真实流量自动选节点，另有 `其他地区` 兜底；`自动选择` 采用反向筛选，自动纳入所有正常地区节点。
- **分域加密 DNS**：`dns` 段整段接管。默认 `nameserver` 设为国内池（阿里 `223.5.5.5` 与 DNSPod `1.12.12.12` 的 DoH + DoT，共 4 路并发直连），`nameserver-policy` 中 `geosite:cn`、`geosite:category-ntp`、`geosite:category-stun` 显式指回国内池（跳过 `fallback`），随后 `geosite:geolocation-!cn` 走海外池（Google `8.8.8.8` + `8.8.4.4` 的 DoH + DoT，共 4 路并发经 `DNS出口` 代理出站，不经过国内 DNS）。未归类域名由 `nameserver` 与 `fallback`（同为 Google 池）并发查询，并通过 `fallback-filter`（`geoip: true`、`geoip-code: CN`、`ipcidr: 240.0.0.0/4`）判定：国内 DNS 返回 CN IP 即采纳（走 `GEOIP,CN,DIRECT`），返回空、bogon 或非 CN IP 时改用 `fallback`。海外池统一使用 Google 是因为它会向支持 ECS 的权威服务器发送代理节点出口 /24 子网，CDN 能给出贴近节点的边缘，且同厂商双 IP 并发不会像跨厂商混用那样导致同一域名的 CDN 视图来回跳；国内与海外池均采用「双 IP + DoH/DoT 双协议」冗余，优先保证稳定性而非受限于移动端最小并发数。机场节点域名由 `proxy-server-nameserver` 直连国内上游解析；不配置明文 `default-nameserver`，只有显式枚举的局域网后缀（`*.lan` / `*.local` / `*.localdomain` / `*.home.arpa`）通过 `system` 解析。fake-ip 网段与机场订阅一致为 `198.18.0.0/15`，Tailscale、STUN、时间同步、国内音乐/直播、网易 UU、主机联机等域名返回真实 IP。注意：路由规则只决定走向，不会改变返回给应用的虚拟 IP；需要真实 IP 的域名由 `fake-ip-filter` 控制。时间同步/STUN 同时有直连规则（`DST-PORT,123`、`GEOSITE,category-ntp`），避免只拿到真实 IP 却仍被代理；STUN 的走向由覆写参数「STUN 直连开关」控制（见下一条）。另在 rules 中拦截非局域网的 53/853，阻止 App 自带的明文 DNS / DoT 绕过 Stash；DNS 服务器 IP 的直连/出口规则按 `DST-PORT 443/853` 限定端口，避免 53 明文 DNS 借这些 IP 绕过拦截。`fake-ip-filter` 中需要真实 IP 的海外域名（NTP/STUN、Apple 更新、微软检测等）在 `nameserver-policy` 中单独指回国内 DNS（且 `geosite` 项排在 `geosite:geolocation-!cn` 之前），避免解析依赖代理；微软连通性检测域名（`msftconnecttest.com` / `msftncsi.com`）另有直连规则，避免被 `微软服务` 组默认代理。
- **STUN 直连开关（覆写参数）**：在 Stash 的「覆写详情 → 参数」中调整，默认「开」。开时 `GEOSITE,category-stun` 全部域名与 `DST-PORT,3478` 直连，兼容性最好，但浏览器 WebRTC 会通过公共 STUN 暴露真实公网 IP；关时仅 Nintendo / PSN / Xbox / UU / Wargaming 等具体主机联机域名直连，其余 STUN 不做特殊处理、完全按原分流（该位置替换为一条永不匹配的占位规则），不需要额外策略组；节点不支持 UDP 时相关功能可能失败。
- **应用分流**：主体使用 GEOSITE（v2fly domain-list-community，首次使用时从 GitHub 加载），覆盖 Telegram、Twitter/Facebook/Instagram、GitHub、OpenAI/Claude/Gemini（合并到 `AI服务`，默认新加坡）、YouTube、Netflix、Disney+、HBO、PrimeVideo、Apple TV+、Spotify、Bahamut（默认台湾）、PayPal、Microsoft、Google、TikTok、Steam、Emby、游戏平台、测速工具、国外媒体、国外电商等。
- **Steam / 游戏下载直连**：Steam 下载 CDN（`Steam_CDN.list`）优先于 `GEOSITE,steam` 命中，避免国区下载走代理；另有游戏平台下载 CDN / Tracker 直连。
- **国内域名优先直连**：`GEOSITE,cn,DIRECT` 放在应用分流之前，国内域名按域名命中直连规则，匹配阶段不依赖 DNS 解析；`geolocation-cn` 通过 `category-entertainment-cn` 间接包含 `category-games-cn`，米哈游等国内游戏也会先直连。`GEOIP,CN,DIRECT` 放在规则末尾（`MATCH` 之前）作为 IP 兜底，只对前面未命中的连接做解析。
- **Apple / APNs**：`Apple.list` 提供 GEOSITE 无法覆盖的 USER-AGENT 和 IP 段规则，走 `苹果服务` 组（默认 DIRECT）；APNs 域名与 Apple 官方推送 IP 段使用 dler-io 上游规则集，另有 TCP 5223 端口兜底，走 `苹果推送` 组。
- **统一策略组模板**：20 个应用组共用一份成员列表（YAML 锚点），统一为 `手动选择 → 香港 → 美国 → 新加坡 → 日本 → 台湾 → 自动选择 → DIRECT`；AI服务和Bahamut因特殊默认单独定义。

## 覆写合并方式

本配置对 `dns`、`rule-providers`、`proxy-groups`、`rules` 使用 `#!replace`，即整段替换基础订阅的对应内容，最终结果完全由本文件决定，不受订阅自带规则集和策略组影响。

`dns` 整段替换后，机场订阅里 Clash/mihomo 专有的 `enable`、`listen`、`use-hosts`、`enhanced-mode` 等字段不再生效；节点域名由 `proxy-server-nameserver` 直连解析。顶层 `hosts` 不受影响，节点域名映射仍然保留。

`proxies` 不加 `#!replace`，仅把 Tailscale 节点插入基础订阅的节点列表，保留机场节点。

### 覆写参数

`STUN 直连开关` 是 Stash 5.0+（iOS/tvOS/macOS）的覆写参数（`arguments-version: 1`）：安装后进入「覆写详情 → 参数」选择「开」或「关」，再「保存并应用」即可生效，不需要修改文件或在策略组里切换。参数值按覆写保存在本机，覆写远程更新时会保留仍然有效的设置；分享或导出覆写时只包含原始文件，不包含本机参数值。

文件内对应 `arguments.stun_rule`，rules 中的 `${args.stun_rule}` 会整条替换为 `OR,((DST-PORT,3478),(GEOSITE,category-stun)),DIRECT`（开）或 `DOMAIN,stun-switch-off.invalid,DIRECT`（关）。关闭时后一条规则永不匹配，STUN 完全回到原有分流链，因此不需要额外策略组。

## 规则来源

| 用途 | 来源 | 更新方式 |
|---|---|---|
| 应用分流（主体） | GEOSITE（v2fly/domain-list-community 维护） | 首次使用时从 GitHub 加载 |
| Apple USER-AGENT / IP 补充 | [LingJingMaster/Shadowrocket-Rules](https://github.com/LingJingMaster/Shadowrocket-Rules) `Apple.list` | `main`，每日刷新 |
| APNs 推送域名与 IP 段 | [dler-io/Rules](https://github.com/dler-io/Rules) `Apple Push.yaml` | `main`，每日刷新 |
| Steam CDN 直连 | [Aethersailor/Custom_OpenClash_Rules](https://github.com/Aethersailor/Custom_OpenClash_Rules) `Steam_CDN.list` | `main`，每日刷新 |

DNS 上游：默认及国内域名用阿里公共 DNS（`223.5.5.5`）与 DNSPod（`1.12.12.12`）的 DoH/DoT（4 路并发）；`geosite:geolocation-!cn` 及未归类域名 `fallback` 均用 Google（`8.8.8.8` 与 `8.8.4.4`）的 DoH/DoT（4 路并发，发 ECS，经 `DNS出口` 组代理出站）。全部为 IP 端点，不配置明文 `default-nameserver`。

## 导入后检查清单

1. 策略组中能看到 36 个组，`自动选择` 和六个地区组有节点成员。
2. Tailscale 节点状态正常，延迟约 20–40 ms；若显示 100 ms+，多半走了 DERP 中继。用 `hostname.tailnet.ts.net` 访问一台 Tailnet 设备，并在「连接」页确认 `ts.net` 查询没有落入 `DNS出口` 或 `system`（落入则说明 MagicDNS 自动路由未生效）。
3. 在 Stash「连接」页访问 Youtube / GitHub / Claude / Steam，确认命中的规则和策略组符合预期。
4. APNs 推送到达正常；如需排查，可在「连接」页查看 `苹果推送` 组的命中情况。
5. 国内站点解析正常、海外站点可访问；可在 Stash「连接」页确认海外 DNS 查询命中 `DNS出口` 组、国内查询直连。
6. 需要避免浏览器 WebRTC 暴露真实 IP 时，在覆写详情页把参数「STUN 直连开关」设为「关」；主机联机异常时改回「开」。

## 已知限制

- `DST-PORT,3478`（仅开关为「开」时存在；关时为永不匹配的占位规则）、`DST-PORT,123,DIRECT` 与 `DST-PORT,5223,苹果推送` 是全局端口规则，可能影响同端口的其他连接；开关为「开」时，3478 端口上的非 STUN 流量也会直连。
- 「STUN 直连开关」为「开」（默认）时，`geosite:category-stun`（含 `stun.l.google.com` 等浏览器公共 STUN）与 3478 端口全部直连，浏览器 WebRTC 会暴露真实公网 IP；设为「关」后仅列出的主机联机域名直连，其余 STUN 完全按原分流，若原规则命中 DIRECT（例如国内 STUN 命中 `GEOSITE,cn`）仍会直连；节点不支持 UDP 时联机可能失败。
- APNs 推送依赖上游 dler-io 规则集，其 `apple.com.edgekey.net` 等 Akamai 域名规则仍可能误伤少量非推送流量。
- DNS 上游使用阿里/DNSPod（国内，443/853）与 Google `8.8.8.8` / `8.8.4.4`（海外，443/853）的 IP 端点；若上游调整 IP 或停止 IP 接入，需要同步更新 `nameserver` / `fallback` 及 rules 顶部的 DNS 出口/直连规则。Cloudflare `1.1.1.1` / `1.0.0.1` 不再作为上游，仅在 rules 顶部保留 443 `DNS出口` 规则，防止 App 自建 Cloudflare DoH 时落到 MATCH 被直连。
- Stash 对 `nameserver` / `fallback` 列表内各上游是**并发请求、采用最快响应**（官方文档），不是顺序回退：当前采用稳定性优先策略，不按移动端 1–2 个上游的最低内存限制做精简，国内池（阿里 + DNSPod DoH/DoT）与海外池（Google `8.8.8.8` + `8.8.4.4` DoH/DoT）均发 4 路并发请求，兼顾双 IP 容灾与 DoH/DoT 双协议互补；海外池仅用 Google 一家，确保 ECS 返回的 CDN 视图一致、不会跨厂商来回跳。`fallback-filter` 启用 `geoip: true`（`geoip-code: CN`）与 `ipcidr: 240.0.0.0/4`，仅作用于既不命中 `nameserver-policy` 中 `cn` 也不命中 `geolocation-!cn` 的未分类域名。
- `DNS出口` 组在「成员组全部为空」时（例如订阅失效、节点池为空）会被 Stash 当作 `DIRECT` 处理（策略组文档：「不包含任何代理的策略组，会被当作为 `DIRECT` 策略处理」）。此时海外 DoH/DoT（`8.8.8.8` / `8.8.4.4`）会从本地出口发出：查询内容仍由 TLS 加密，但目标 IP 与出口可见，且国内直连 Google DNS 常被干扰，表现为海外域名解析失败或卡顿。这是订阅失效时的连带现象，不是明文泄漏；`proxies` 里放 `REJECT` 能否阻止这种退化，文档未明确，需要实机验证。
- 分域 DNS 的取舍：未收录进 `geosite:cn` 的国内小众域名走默认国内 DNS，会拿到大陆 IP 并命中 `GEOIP,CN,DIRECT`，不再误走代理；相对地，既未收录进 `geosite:cn` 也未收录进 `geosite:geolocation-!cn` 的未分类海外域名会同时触发国内 DNS 与 `fallback`（Google）并发查询——国内 DNS 会看到该查询，但若返回非 CN 或 bogon IP，会被 `fallback-filter` 丢弃并采用 Google 结果。需要彻底避免国内 DNS 看到某些特殊海外域名时，可将其补入 `nameserver-policy` 的海外项。
- 国内域名会交给阿里与 DNSPod 解析，这两家能看到查询内容；这是用国内加密上游换取大陆 CDN IP 的取舍。
- `fake-ip-filter` 中需要真实 IP 的海外域名（NTP/STUN、Apple 更新、微软连通性检测、Joox、Wargaming 等）已在 `nameserver-policy` 指回国内 DNS，避免解析依赖代理；但通配兜底（如 `stun.*.*`、`time.*.com`）和未列出的长尾域名仍走默认国内 DNS + fallback 流程。
- 海外 DNS 依赖 `DNS出口` 组所选节点，节点不可用时海外域名解析失败；该组成员只包含机场节点组，已移除可到达 DIRECT 的「手动选择」，从结构上避免 DNS 直连泄漏（若所有成员组都为空，Stash 会退化为 DIRECT，此时需检查机场节点）。
- rules 会 `REJECT` 非局域网的 53/853：硬编码 DNS 的 App、UU 加速器、自带 DoT 的拦截类 App 可能异常；App 自带的 DoH（443）不受影响，仍可绕过。不拦截 443 是因为会误伤正常 HTTPS，这个缺口无法在不影响可用性的前提下关闭。
- 该拦截依赖 `GEOIP,LAN` 判定内网，且必须排在 DNS 直连/出口规则与 Tailscale、LAN 规则之后，否则会误伤国内/海外 DoT 与 Tailnet DNS。
- `dns` 使用 `#!replace`，基础订阅自带的 DNS 自定义（如内部域名 `nameserver-policy`、自定义 `fake-ip-filter`、`fallback`）会被丢弃；需要时在本文件补回。
- `GEOSITE,cn,DIRECT` 优先于应用组：`.cn` 或 CN CDN 域名即使对应应用组设为代理，也会先直连。
- 基础订阅顶层 `ipv6: false` 仍然生效，Tailscale IPv6 规则当前不会命中；如需启用 Tailscale IPv6，需另外调整顶层 `ipv6`。
- 显式枚举的局域网后缀（`*.lan` / `*.local` / `*.localdomain` / `*.home.arpa`）通过 `system` 解析，这是配置中唯一保留的明文 DNS 路径；在不可信 Wi-Fi 下可能被同一网络观察或伪造。如需解析其他内网后缀（如 `*.internal`、`*.corp`），需自行在 `nameserver-policy` 中补充，未补充的会走默认国内 DNS + fallback 流程。
- Stash iOS 3.6+ 默认对 Tailnet 域名和 100.64/10 自动路由，优先级高于配置文件规则；本组仅含内置 `Tailscale` 节点，组内规则主要用于低版本兼容和兜底。MagicDNS 不需要也不应再添加 `nameserver-policy: '+.ts.net': 100.100.100.100`：该写法针对系统另装官方 Tailscale 客户端的 Clash/mihomo 场景，在内置 Tailscale 节点下可能反而让 `ts.net` 解析失败。若在「连接」页看到 `ts.net` 查询落入 `DNS出口`，说明自动路由没有生效，应先检查 Stash 版本和 Tailscale 节点状态。`geosite:private` 现已包含 `ts.net`，因此 `nameserver-policy` 不再把整个集合交给 `system`，而是显式枚举本地后缀，避免 Tailnet 主机名被明文发给本地 DNS；排查时也应确认 `ts.net` 查询没有落入 `system`。
- 覆写的 `name` / `desc` / `icon` 仅用于界面展示，不参与配置合并，不会改变基础订阅的名称。
