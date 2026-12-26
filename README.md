# cf-zt-cn-split

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

自动同步中国大陆 IP 段与直连域名到 Cloudflare Zero Trust 分流隧道（Split Tunnels），实现 CN 流量直连、其余流量走 WARP 的网络分流策略。

-----

## 功能简介

- 自动拉取最新中国大陆 IP 数据（来源：[soffchen/GeoIP2-CN](https://github.com/soffchen/GeoIP2-CN) 全运营商聚合版）
- 自动拉取精选 CN 直连域名（来源：[Loyalsoldier/surge-rules](https://github.com/Loyalsoldier/surge-rules) `direct.txt`）
- 内置高频办公、开发、云服务、消费、政务、出行、输入法和运营商域名，并自动做大小写、尾点、父子域、固定域与动态域重叠去重
- 规则配额由脚本常量 `TARGET_DOMAIN_N` / `MAX_RULES` 分配：固定域名和动态域名在前（DNS 层命中），IP 规则兜底（网络层），在 4000 条限额内最大化分流准确性
- 通过 Cloudflare Zero Trust API 更新一个或多个设备策略的 Split Tunnels 规则
- 支持 `exclude`（CN 直连）和 `include`（仅 CN 走 WARP）两种模式
- 通过 GitHub Actions 定时自动运行，无需手动维护

-----

## 工作原理

```text
固定优先域名 + Loyalsoldier/surge-rules (direct.txt)     soffchen/GeoIP2-CN (CN-ip-cidr.txt)
        ↓ 去重、父子域筛选、动态域重叠过滤            ↓ 多源回退与 CIDR 校验
                        ↓ 合并，域名规则在前 ↓
                      cf-zt-cn-split.py
                        ↓ Cloudflare Zero Trust API（PUT）
              设备策略 Split Tunnels 规则（exclude / include）
                        ↓
         CN 域名 DNS 层直连 + CN IP 网络层兜底，其余走 WARP
```

### 分流优先级逻辑

```text
用户访问 baidu.com
  → 命中域名规则 *.baidu.com → DNS + 流量均走直连通道 ✅

用户访问未收录域名，但解析到国内 IP
  → 域名规则未命中 → IP 规则兜底命中 → 直连 ✅

用户访问未收录域名，IP 也未收录
  → 两层均未命中 → 走 WARP ⚠️（概率极低，可接受）
```

-----

## 前置要求

- Cloudflare Zero Trust 账户（免费版即可）
- 已在设备上部署 Cloudflare WARP 客户端
- Cloudflare API Token（需具备 Zero Trust 写权限）

-----

## 快速开始

### 1. Fork 本仓库

点击右上角 **Fork** 按钮，将仓库复制到你的 GitHub 账户。

### 2. 配置 GitHub Secrets

进入仓库 **Settings → Secrets and variables → Actions**，添加以下 Secrets：

|Secret 名称      |说明                                                        |是否必填|
|---------------|----------------------------------------------------------|----|
|`CF_API_TOKEN` |Cloudflare API Token，需具备 Zero Trust 写权限                   |✅必填  |
|`CF_ACCOUNT_ID`|Cloudflare 账户 ID，可在控制台右侧边栏找到                              |✅必填  |
|`CF_PROFILE_ID`|单个设备策略 ID，留空则使用默认策略；旧配置继续兼容                       |❌可选  |
|`CF_PROFILE_IDS`|多个设备策略 ID，使用英文逗号分隔；可写 `default` 表示默认策略，例如 `default,profile-id-1,profile-id-2`|❌可选  |
|`PRUNE_COVERED_EXACTS`|设为 `true` 时，裁掉已被 `*.根域` 覆盖的精确主机以释放配额；默认 `false`，保留移动端兼容规则|❌可选  |
|`PRESERVE_EXISTING_ROUTES`|默认 `true`：写入前读取现有 Split Tunnel，保留非本脚本管理的手工/内置路由，并相应减少 IP 规则；设为 `false` 时恢复整表覆盖|❌可选  |
|`MODE`         |分流模式：`exclude`（CN 直连）或 `include`（仅 CN 走 WARP），默认 `exclude`|❌可选  |

#### 如何获取 API Token

1. 前往 [Cloudflare Dashboard → API Tokens](https://dash.cloudflare.com/profile/api-tokens)
1. 点击 **Create Token**
1. 选择 **Edit Cloudflare Zero Trust** 模板，或手动添加 `Zero Trust: Edit` 权限
1. 复制生成的 Token

### 3. 启用 GitHub Actions

进入仓库 **Actions** 标签页，启用 Workflow。默认每天自动运行一次，也可手动触发。

-----

## 配置说明

### 分流模式（MODE）

|模式           |行为                                   |
|-------------|-------------------------------------|
|`exclude`（默认）|CN IP 和域名加入排除列表，CN 流量**不走** WARP，直连出口|
|`include`    |CN IP 和域名加入包含列表，**只有** CN 流量走 WARP   |

大多数用户选择 `exclude` 模式：境外流量走 WARP，国内流量直连，兼顾速度与访问需求。

### 设备策略（PROFILE_ID / PROFILE_IDS）

- **留空**：更新默认设备策略的 Split Tunnels 规则
- **填写 `CF_PROFILE_ID`**：更新单个自定义设备策略，旧配置继续兼容
- **填写 `CF_PROFILE_IDS`**：同时更新多个设备策略，使用英文逗号分隔；可写 `default` 表示默认策略

示例：

```text
CF_PROFILE_IDS=default,54522372-0f23-42c9-bf2f-310d2e3aa254
```

配置了非空的 `CF_PROFILE_IDS` 后，脚本以它为准；旧的 `CF_PROFILE_ID` 仅在 `CF_PROFILE_IDS` 为空时生效。每个 Profile 都会收到同一份生成规则，任意一个 Profile 写入失败都会让本次 Actions 失败，并在日志中列出具体失败目标。

### 两个通用 Profile 是否要合并

Cloudflare 没有“一键合并两个 Device Profile”的功能。Device Profile 按自上而下的顺序执行**首个匹配**，Default 始终位于列表底部；因此是否合并取决于两个 Profile 的设备匹配范围和其他客户端设置是否一致。<RichMediaReference>["https://developers.cloudflare.com/cloudflare-one/team-and-resources/devices/cloudflare-one-client/configure/device-profiles/","https://developers.cloudflare.com/cloudflare-one/team-and-resources/devices/cloudflare-one-client/troubleshooting/troubleshooting-guide/"]</RichMediaReference>

#### 推荐做法：先保持多 Profile，不做物理合并

如果两个 Profile 都用于相同设备、分流模式相同，只是历史上分别创建，推荐直接使用 `CF_PROFILE_IDS` 同步同一份 CN 规则。这样不需要迁移匹配规则，也能保留回滚能力。

#### 确需合并到一个 Profile 时

1. **导出两个 Profile 的配置和路由**，避免遗漏手工条目：

   ```bash
   # 自定义 Profile：把 $PROFILE_ID 替换为实际 ID
   curl -sS -H "Authorization: Bearer $CF_API_TOKEN" \
     "https://api.cloudflare.com/client/v4/accounts/$CF_ACCOUNT_ID/devices/policy/$PROFILE_ID" \
     > "profile-$PROFILE_ID.json"

   curl -sS -H "Authorization: Bearer $CF_API_TOKEN" \
     "https://api.cloudflare.com/client/v4/accounts/$CF_ACCOUNT_ID/devices/policy/$PROFILE_ID/exclude" \
     > "exclude-$PROFILE_ID.json"

   # 默认 Profile 的 exclude 路径不带 Profile ID
   curl -sS -H "Authorization: Bearer $CF_API_TOKEN" \
     "https://api.cloudflare.com/client/v4/accounts/$CF_ACCOUNT_ID/devices/policy/exclude" \
     > "exclude-default.json"
   ```

2. 对比两个 Profile 的 **匹配规则、优先级、启用状态、Split Tunnel 模式、本地域名回退、DNS 和 WARP 设置**。
3. 选择目标 Profile（例如 `newConfig`），在控制台把设备匹配范围调整为覆盖全部目标设备；如果两个 Profile 原本按设备组区分，应使用 Cloudflare 支持的 OR 匹配表达式合并，或继续保留为两个 Profile。
4. 把旧 Profile 中**非本脚本生成的手工路由**整理到脚本的固定域名/IP 列表中。默认情况下，脚本会先 `GET` 现有 Split Tunnel：描述以 `Priority CN:`、`CN Domain`、`CN IP` 开头的条目视为脚本托管并重建，其他手工/内置路由会保留在合并结果末尾；若设置 `PRESERVE_EXISTING_ROUTES=false`，则恢复为全量 `PUT` 覆盖。
5. 运行一次 workflow，确认目标 Profile 的规则数、描述列和设备连接状态。
6. 先**停用**旧 Profile 并观察一段时间；确认所有设备都命中新 Profile 后，再删除旧 Profile。不要在未验证前直接删除。

如果两个 Profile 的设备匹配条件、DNS、本地域名回退或 WARP 行为不同，不建议物理合并；继续使用 `CF_PROFILE_IDS` 同步公共 CN 路由即可。

-----

## 规则配额分配

Cloudflare Zero Trust Split Tunnels 单策略最多支持 **4000 条**规则，本项目按如下方式分配（配额由 `cf-zt-cn-split.py` 顶部的常量决定，改常量即可、无需改本表）：

|规则类型            |条数        |数据来源                                  |优先级     |
|----------------|----------|--------------------------------------|--------|
|固定优先域名（`host`）|脚本内置，当前 371 条 |高频办公、开发、消费、政务、出行、输入法等根域和关键主机 |最高（DNS 层）|
|动态域名（`host`）    |`TARGET_DOMAIN_N` 条（当前 0，即不启用） |Loyalsoldier/surge-rules `direct.txt` |高（DNS 层）|
|IP 规则（`address`）|扣除固定域名、动态域名和保留的现有路由后的剩余配额；无额外手工路由时约 3629 条 |多源 CN CIDR，主源失败时自动回退 |低（网络层兜底）|
|保留的现有路由        |脚本外手工路由/内置本地网段，数量按 `GET` 结果实际计算 |非 `Priority CN:`、`CN Domain`、`CN IP` 描述的条目 |与生成规则合并，去重后置于末尾|
|**合计**          |**不超过 4000 条**|                                      |        |

> 域名规则排列在前，确保 DNS 层优先命中；IP 规则在后作为网络层兜底。
> 固定域名会先统一大小写、去除尾点，并剔除已被更宽父域覆盖的后缀；动态域名中已被固定根域覆盖的条目也会跳过。
> `*.example.com` 与 `example.com` 是两条规则：前者匹配子域，后者匹配根域本身。手机端在缺少合法泛解析时可能忽略通配规则，因此关键 API/网页精确主机默认保留；只有确认相关根域均有可用泛解析后，才可设置 `PRUNE_COVERED_EXACTS=true` 裁掉这些精确主机。
> 当前 `TARGET_DOMAIN_N = 0`，动态域名不占配额；把该常量改为大于 0 即会启用动态域名。

### 本地域名回退（Local Domain Fallback）

Local Domain Fallback 与 Split Tunnels 不是同一份配置：

- **Split Tunnels**决定流量是否经过 WARP 隧道；脚本同步的是这部分。
- **Local Domain Fallback**决定某些域名由哪个 DNS 服务器解析。它不会把域名从 Split Tunnel 中移除，也不占用 Split Tunnel 的 4000 条路由配额。
- 如果某个内网域名没有公网 DNS 记录，或需要强制走家里/公司的 DNS，应在 Zero Trust 控制台的 **Devices → Device profiles → 对应 Profile → Local Domain Fallback** 中配置；API 路径是 `/devices/policy/{profile_id}/fallback_domains`。
- 脚本目前只读取并合并 Split Tunnel，不会修改 Local Domain Fallback。若后续要自动化 fallback，需要额外提供域名、DNS 服务器和每个 Profile 的归属，并同样先 `GET` 合并，避免覆盖现有内网解析规则。

如果控制台里看到的是 `ff02::/16`、`10/8`、`192.168/16` 这类本地/组播网段，它们属于 Split Tunnel 的本地路由或客户端本地网络处理；默认保护逻辑会保留脚本托管前缀之外的现有条目，并只压缩最后的 CN IP CIDR，不会让 371 条固定域名被 IP 规则挤掉。

-----

## 数据源说明

### IP 数据源

|数据源                                                                                    |实测条目数       |状态  |备注              |
|---------------------------------------------------------------------------------------|------------|----|----------------|
|[soffchen/GeoIP2-CN](https://github.com/soffchen/GeoIP2-CN) `CN-ip-cidr.txt`          |~3900 条     |当前使用|全运营商聚合，由于配额充足可完整载入|
|[gaoyifan/china-operator-ip](https://github.com/gaoyifan/china-operator-ip) `china.txt`|~4397 条     |备用  |全运营商聚合，按配额截断            |
|[IPdeny aggregated](https://www.ipdeny.com/ipblocks/data/aggregated/cn-aggregated.zone)|~2200 条     |备用  |条目更少，可完整载入            |
|[metowolf/iplist](https://github.com/metowolf/iplist) `china.txt`                      |~1700 条     |备用  |条目最少                      |

### 域名数据源

|数据源                                                                                 |条目数                 |状态  |备注                         |
|------------------------------------------------------------------------------------|--------------------|----|---------------------------|
|[Loyalsoldier/surge-rules](https://github.com/Loyalsoldier/surge-rules) `direct.txt`|~11 万条（每次运行都会拉取）|已接入，当前不下发|人工维护，质量高，脚本过滤非法格式后按 `TARGET_DOMAIN_N` 取前 N 条；`TARGET_DOMAIN_N = 0` 时不产生域名规则|

-----

## 本地运行

```bash
# 安装依赖
pip install -r requirements.txt

# 设置环境变量
export CF_API_TOKEN="your_api_token"
export CF_ACCOUNT_ID="your_account_id"
export CF_PROFILE_ID=""   # 单个 Profile；留空使用默认策略
# 多个 Profile 时优先使用 CF_PROFILE_IDS，逗号分隔；default 表示默认策略
# export CF_PROFILE_IDS="default,54522372-0f23-42c9-bf2f-310d2e3aa254"
export MODE="exclude"

# 运行脚本
python cf-zt-cn-split.py
```

正常输出示例：

```
🔄 拉取最新 CN geo 数据...
   IP 数据源获取到 3895 条 CIDR
   域名数据源获取到 110145 条域名（已过滤非法格式）
   域名规则：0 条 | IP 规则：3895 条 | 合计：3895 条
✅ 同步成功！3895 条路由 | Mode: exclude
```

-----

## GitHub Actions 定时任务

默认配置为**每周日** UTC 03:00（北京时间 11:00）自动运行（cron：`0 3 * * 0`），也可在 Actions 页面点击 **Run workflow** 手动触发。

如需修改定时频率，编辑 `.github/workflows/` 下 workflow 文件中的 `cron` 表达式。

-----

## 常见问题

**Q：同步成功后 WARP 客户端需要重启吗？**  
A：不需要，Cloudflare Zero Trust 策略更新后会自动下发到已连接的 WARP 客户端。

**Q：报错 `invalid number of rules, number of rules cannot be greater than 4000`？**  
A：IP 或域名数据源条目超出上限，脚本已内置截断逻辑，正常情况下不会触发。若触发请检查数据源是否变更。

**Q：报错 `invalid exclude value` 或 `invalid domain name`？**  
A：API payload 格式错误或域名包含非法字符，请确保使用最新版本脚本（已内置正则过滤）。

**Q：报错 `404 Not Found`？**  
A：数据源 URL 失效，请检查脚本中 `IP_URL` / `DOMAIN_URL` 是否仍然可访问，并切换至备用数据源。

**Q：如何确认规则已生效？**  
A：前往 Cloudflare Zero Trust Dashboard → **Settings → WARP Client → Device settings → 对应策略 → Split Tunnels**，查看规则列表是否已更新。

**Q：为什么当前没有域名规则？**  
A：域名配额常量 `TARGET_DOMAIN_N` 当前为 0，即只下发 IP CIDR 规则。把该常量改为大于 0（例如 100），域名规则就会排在前面优先命中，剩余配额自动留给 IP；受限于 4000 条总配额，域名条数不宜过多，否则会挤占 IP 兜底容量。

-----

## 许可证

本项目基于 [MIT License](LICENSE) 开源，许可证全文见仓库根目录的 [`LICENSE`](LICENSE) 文件。
