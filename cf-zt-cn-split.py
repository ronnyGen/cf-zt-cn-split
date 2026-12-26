import requests
import os
import re
import json
import ipaddress

CF_API_TOKEN = os.getenv("CF_API_TOKEN")
ACCOUNT_ID   = os.getenv("CF_ACCOUNT_ID")
PROFILE_ID   = os.getenv("CF_PROFILE_ID", "")
PROFILE_IDS_RAW = os.getenv("CF_PROFILE_IDS", "")
MODE         = os.getenv("MODE", "exclude")  # exclude=CN直连 | include=只有CN走WARP
ALLOWED_MODES = {"exclude", "include"}

if not all([CF_API_TOKEN, ACCOUNT_ID]):
    raise ValueError("缺少环境变量！请在 GitHub Secrets 设置 CF_API_TOKEN、CF_ACCOUNT_ID")

if MODE not in ALLOWED_MODES:
    raise ValueError(f"非法 MODE: {MODE}，只允许 {'/'.join(sorted(ALLOWED_MODES))}")

HEADERS = {
    "Authorization": f"Bearer {CF_API_TOKEN}",
    "Content-Type": "application/json"
}


def parse_profile_targets():
    """解析目标 Profile；空 ID 或 default 表示 Cloudflare 默认策略。

    优先使用 CF_PROFILE_IDS（逗号分隔），同时兼容旧的单个 CF_PROFILE_ID。
    两个变量都未配置时，只更新默认 Profile。
    """
    # 配置了新的多 Profile 变量时，以它为准；旧变量只在未配置时兼容。
    raw_values = (PROFILE_IDS_RAW,) if PROFILE_IDS_RAW.strip() else (PROFILE_ID,)
    profile_ids = []
    for raw_value in raw_values:
        for raw_id in raw_value.split(","):
            profile_id = raw_id.strip()
            if not profile_id:
                continue
            if profile_id.lower() == "default":
                profile_id = ""
            if profile_id not in profile_ids:
                profile_ids.append(profile_id)

    if not profile_ids:
        return [("default", "")]

    return [("default" if profile_id == "" else profile_id, profile_id)
            for profile_id in profile_ids]


MAX_RULES       = 4000
TARGET_DOMAIN_N = 0  # 动态域名条数；固定优先域名不受此限制
# 默认保留被 *.根域 覆盖的关键精确主机：手机端可能因缺少合法泛解析而忽略通配规则。
# 确认所有相关根域均有可用泛解析后，可在 GitHub Secret/环境变量中设为 true 释放配额。
def env_flag(name, default=False):
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


PRUNE_COVERED_EXACTS = env_flag("PRUNE_COVERED_EXACTS", False)
# 默认保留脚本之外的手工路由和 Cloudflare 内置本地路由；设为 false 时恢复整表覆盖行为。
PRESERVE_EXISTING_ROUTES = env_flag("PRESERVE_EXISTING_ROUTES", True)
MANAGED_DESCRIPTION_PREFIXES = ("Priority CN:", "CN Domain", "CN IP")

# 高频办公/娱乐服务的根域。每个根域会同时生成精确域和 *.根域：
# Cloudflare 的 *.example.com 不匹配 example.com 本身。
PRIORITY_DOMAIN_SUFFIXES = [
    # DeepSeek
    "deepseek.com",
    # 豆包、火山引擎/方舟 API 与字节 CDN
    "doubao.com",
    "doubaocdn.com",
    "volces.com",
    "volcengine.com",
    "bytedance.com",
    "byteimg.com",
    "oceancloudapi.com",
    "zijieapi.com",
    # WorkBuddy 与腾讯生态；qq.com/tencent.com 已覆盖其大部分子域
    "workbuddy.cn",
    "workbuddy.ai",
    "qq.com",
    "tencent.com",
    # 百度搜索、静态资源、云服务
    "baidu.com",
    "bdstatic.com",
    "baidubce.com",
    # 必应与微软登录/办公/CDN 生态
    "bing.com",
    "bing.net",
    "microsoft.com",
    "microsoftonline.com",
    "live.com",
    "msn.com",
    "office.com",
    "windows.net",
    # 国内开发镜像、包仓库与高校镜像
    "goproxy.cn",
    "npmmirror.com",
    "gitee.com",
    "edu.cn",
    # 阿里云、腾讯云、华为云、网易云的 API/控制台/对象存储/镜像域名
    "aliyun.com",
    "aliyuncs.com",
    "qcloud.com",
    "tencentyun.com",
    "huaweicloud.com",
    "myhuaweicloud.com",
    "163.com",
    "126.com",
    # 支付宝及其支付/静态资源/HTTPDNS 域名
    "alipay.com",
    "alipay.com.cn",
    "alipayobjects.com",
    "alipaydns.com",
    # 小红书、知乎
    "xiaohongshu.com",
    "xhscdn.com",
    "xhscdn.net",
    "xhslink.com",
    "zhihu.com",
    "zhimg.com",
    # 爱奇艺、哔哩哔哩及其视频/图片/API/短链域名
    "iqiyi.com",
    "qiyi.com",
    "iqiyipic.com",
    "qiyipic.com",
    "bilibili.com",
    "bilivideo.com",
    "bilivideo.cn",
    "hdslb.com",
    "biliapi.net",
    "b23.tv",
    # 政务、出行、地图
    "ahzwfw.gov.cn",
    "ah.gov.cn",
    "122.gov.cn",
    "12306.cn",
    "amap.com",
    "autonavi.com",
    # 电商、短视频、音乐、运动、出行和网盘
    "taobao.com",
    "taobaocdn.com",
    "alicdn.com",
    "tbcdn.cn",
    "tmall.com",
    "douyin.com",
    "douyinpic.com",
    "douyinstatic.com",
    "douyinvod.com",
    "douyinfe.com",
    "snssdk.com",
    "amemv.com",
    "ixigua.com",
    "pstatp.com",
    "126.net",
    "keep.com",
    "keep.com.cn",
    "calorietech.com",
    "hellobike.com",
    "hello-inc.com",
    "baidupcs.com",
    "baidupan.com",
    "baiduyuncdn.com",
    # 播客与音频社区
    "xiaoyuzhoufm.com",
    "ximalaya.com",
    "xmcdn.com",
    "lizhi.fm",
    "lizhiinc.com",
    "qingting.fm",
    "qingtingfm.com",
    "qttu.com",
    # 得物、拼多多
    "dewu.com",
    "dewu.net",
    "poizon.com",
    "pinduoduo.com",
    "yangkeduo.com",
    "pddpic.com",
    "pddstatic.com",
    # 税务、银行、电网、办公、手机、旅行、支付和运营商
    "chinatax.gov.cn",
    "bankcomm.com",
    "bankcomm.com.cn",
    "ccb.com",
    "ccb.cn",
    "icbc.com.cn",
    "icbc.com",
    "boc.cn",
    "bankofchina.com",
    "sgcc.com.cn",
    "sgcc.com",
    "wps.cn",
    "wps.com",
    "kdocs.cn",
    "kingsoft.com",
    "mi.com",
    "miui.com",
    "xiaomi.com",
    "xiaomi.cn",
    "mi-img.com",
    "ctrip.com",
    "ctripcdn.com",
    "ctripbiz.com",
    "trip.com",
    "95516.com",
    "unionpay.com",
    "unionpay.cn",
    "unionpaysecure.com",
    "10086.cn",
    "chinamobile.com",
    "10010.com",
    "chinaunicom.com",
    "chinaunicom.cn",
    "wo.com.cn",
    "189.cn",
    "chinatelecom.com.cn",
    "chinatelecom.cn",
    # 短剧、二手交易、音乐、汽车、学习、保险、养车、AI、家电和美食
    "hongguoduannju.com",
    "goofish.com",
    "qishui.com",
    "dongchedi.com",
    "dcdapp.com",
    "dongchediapp.com",
    "dcarapi.com",
    "xuexi.cn",
    "pingan.com",
    "pa18.com",
    "tmallyc.com",
    "qianwen.com",
    "tongyi.com",
    "skyworth.com",
    "xiachufang.com",
]

# 关键 API/下载主机：手机端可能忽略没有合法泛解析的 *.domain，
# 因此镜像源和高频 App 的核心入口额外使用精确规则。
PRIORITY_EXACT_HOSTS = [
    "mirrors.aliyun.com",
    "maven.aliyun.com",
    "npm.aliyun.com",
    "registry.npmmirror.com",
    "cdn.npmmirror.com",
    "npmmirror.com",
    "goproxy.cn",
    "mirrors.tuna.tsinghua.edu.cn",
    "pypi.tuna.tsinghua.edu.cn",
    "mirrors.ustc.edu.cn",
    "repo.huaweicloud.com",
    "mirrors.huaweicloud.com",
    "mirrors.cloud.tencent.com",
    "mirrors.tencent.com",
    "mirrors.163.com",
    # 高频 App 的登录、接口、网页和视频入口
    "m.alipay.com",
    "openapi.alipay.com",
    "gw.alipay.com",
    "www.xiaohongshu.com",
    "edith.xiaohongshu.com",
    "www.zhihu.com",
    "api.zhihu.com",
    "www.iqiyi.com",
    "api.iqiyi.com",
    "api.bilibili.com",
    "app.bilibili.com",
    "www.ahzwfw.gov.cn",
    "gab.122.gov.cn",
    "ah.122.gov.cn",
    "kyfw.12306.cn",
    "restapi.amap.com",
    "lbs.amap.com",
    # 电商/短视频/音乐/出行/网盘/播客的移动端核心入口
    "www.taobao.com",
    "m.taobao.com",
    "www.douyin.com",
    "m.douyin.com",
    "music.163.com",
    "www.keep.com",
    "www.hellobike.com",
    "www.dewu.com",
    "www.pinduoduo.com",
    # 税务、银行、电网、办公、手机、旅行、支付、运营商
    "etax.chinatax.gov.cn",
    "www.bankcomm.com",
    "www.ccb.com",
    "www.icbc.com.cn",
    "www.boc.cn",
    "www.sgcc.com.cn",
    "www.wps.cn",
    "www.kdocs.cn",
    "www.mi.com",
    "m.ctrip.com",
    "www.95516.com",
    "www.10086.cn",
    "wap.10086.cn",
    "www.10010.com",
    "www.189.cn",
    # 本轮新增 App/品牌的网页和核心入口
    "www.hongguoduannju.com",
    "www.goofish.com",
    "www.qishui.com",
    "www.dongchedi.com",
    "www.xuexi.cn",
    "chexian.pingan.com",
    "www.tmallyc.com",
    "www.qianwen.com",
    "qianwen.aliyun.com",
    "tongyi.aliyun.com",
    "www.skyworth.com",
    "www.xiachufang.com",
    # 豆包输入法：网关、实时语音 WebSocket、官网/更新包和语音识别端点
    "ime-igw.doubao.com",
    "frontierx-audio-ime.doubao.com",
    "frontier-audio-ime-ws.doubao.com",
    "shurufa.doubao.com",
    "lf-wave.doubaocdn.com",
    "openspeech.bytedance.com",
    "speech.bytedance.com",
    "log.snssdk.com",
    "is.snssdk.com",
    "ime.oceancloudapi.com",
    "keyhub.zijieapi.com",
]

# 合法域名正则：只保留标准域名格式，过滤脏数据
VALID_DOMAIN_RE = re.compile(r'^([a-zA-Z0-9]([a-zA-Z0-9\-]{0,61}[a-zA-Z0-9])?\.)+[a-zA-Z]{2,}$')


def normalize_domain(host):
    """统一小写、去尾点和通配前缀，便于去重与父子域判断。"""
    host = str(host).strip().lower().rstrip(".")
    if host.startswith("*."):
        host = host[2:]
    return host


def domain_matches_suffix(host, suffix):
    """判断 host 是否等于 suffix 或属于 suffix 的子域。"""
    host = normalize_domain(host)
    suffix = normalize_domain(suffix)
    return host == suffix or host.endswith("." + suffix)


def dedupe_priority_suffixes(suffixes):
    """去掉大小写/尾点重复，以及已被更宽父域覆盖的子域。"""
    normalized = []
    for raw in suffixes:
        domain = normalize_domain(raw)
        if domain and domain not in normalized:
            normalized.append(domain)

    result = []
    for domain in normalized:
        covered_by_parent = any(
            domain != parent and domain_matches_suffix(domain, parent)
            for parent in normalized
        )
        if not covered_by_parent:
            result.append(domain)
    return result


PRIORITY_SUFFIXES = dedupe_priority_suffixes(PRIORITY_DOMAIN_SUFFIXES)


def filter_dynamic_domains(domains, suffixes):
    """动态域名中已被固定根域/泛域覆盖的条目不再占用配额。"""
    filtered = []
    skipped = 0
    for domain in domains:
        host = normalize_domain(domain)
        if any(domain_matches_suffix(host, suffix) for suffix in suffixes):
            skipped += 1
            continue
        filtered.append(domain)
    if skipped:
        print(f"   动态域名去重：跳过 {skipped} 条已被固定优先域覆盖的规则")
    return filtered


# 域名：Loyalsoldier 精选直连域名
DOMAIN_URL = "https://raw.githubusercontent.com/Loyalsoldier/surge-rules/release/direct.txt"

# IP：GeoIP2-CN
IP_URLS = [
    "https://raw.githubusercontent.com/soffchen/GeoIP2-CN/release/CN-ip-cidr.txt",
    # 主源返回 503/HTML 时的备用源；条目较多，最终会按 MAX_RULES 截断
    "https://www.ipdeny.com/ipblocks/data/aggregated/cn-aggregated.zone",
    "https://raw.githubusercontent.com/metowolf/iplist/master/data/special/china.txt",
]

# 旧版单数据源地址，保留用于排查
IP_URL = IP_URLS[0]


def parse_cidrs(text):
    """解析并严格校验 CIDR；HTML 错误页、说明文字等会被丢弃。"""
    cidrs = []
    invalid = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith('#'):
            continue
        try:
            network = ipaddress.ip_network(line, strict=False)
        except ValueError:
            invalid.append(line)
            continue
        cidr = str(network)
        if cidr not in cidrs:
            cidrs.append(cidr)
    return cidrs, invalid


def get_cn_cidrs():
    """依次尝试多个数据源，避免某个源返回 503 HTML 时把错误页当成 CIDR。"""
    errors = []
    for url in IP_URLS:
        try:
            r = requests.get(url, timeout=30)
            r.raise_for_status()
            cidrs, invalid = parse_cidrs(r.text)
            if cidrs:
                print(f"   IP 数据源 {url} 获取到 {len(cidrs)} 条有效 CIDR")
                if invalid:
                    preview = ", ".join(invalid[:3])
                    print(f"   ⚠️ 已跳过 {len(invalid)} 条非 CIDR 内容，例如：{preview}")
                return cidrs
            errors.append(f"{url}: 未解析到有效 CIDR，响应前 200 字符：{r.text[:200]!r}")
        except requests.RequestException as exc:
            errors.append(f"{url}: {exc}")

    raise RuntimeError("所有 IP 数据源均失败：\n" + "\n".join(errors))


def get_cn_domains():
    """从 Loyalsoldier/surge-rules 拉取精选 CN 直连域名列表，过滤非法格式"""
    r = requests.get(DOMAIN_URL, timeout=30)
    r.raise_for_status()
    domains = []
    for line in r.text.splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        # 兼容 DOMAIN-SUFFIX,xxx 格式
        if line.startswith('DOMAIN-SUFFIX,'):
            line = line.replace('DOMAIN-SUFFIX,', '').strip()
        # 去掉前导点（如 .baidu.com → baidu.com）
        line = line.lstrip('.')
        # 只保留合法域名格式，过滤脏数据
        if line and VALID_DOMAIN_RE.match(line):
            domains.append(f"*.{line}")
    unique = list(set(domains))
    print(f"   域名数据源获取到 {len(unique)} 条域名（已过滤非法格式）")
    return unique


def build_priority_domain_entries():
    """生成固定优先域名；根域、泛域名和关键精确主机名都要添加。"""
    suffixes = PRIORITY_SUFFIXES
    generated = set()
    hosts = []

    for suffix in suffixes:
        for host in (suffix, f"*.{suffix}"):
            if host not in generated:
                generated.add(host)
                hosts.append(host)

    exact_hosts = []
    duplicate_exact = 0
    covered_exact = 0
    pruned_exact = 0

    for raw_host in PRIORITY_EXACT_HOSTS:
        host = normalize_domain(raw_host)
        if not VALID_DOMAIN_RE.match(host):
            continue
        if host in generated or host in exact_hosts:
            duplicate_exact += 1
            continue

        covered_by_wildcard = any(
            domain_matches_suffix(host, suffix) for suffix in suffixes
        )
        if covered_by_wildcard:
            covered_exact += 1
            if PRUNE_COVERED_EXACTS:
                pruned_exact += 1
                continue

        exact_hosts.append(host)
        hosts.append(host)

    print(
        f"   固定域名去重：根域 {len(suffixes)} 个；精确主机 {len(exact_hosts)} 条；"
        f"完全重复 {duplicate_exact} 条；泛域已覆盖但保留 {covered_exact - pruned_exact} 条"
    )
    if PRUNE_COVERED_EXACTS and pruned_exact:
        print(f"   ⚠️ 已按 PRUNE_COVERED_EXACTS 裁掉 {pruned_exact} 条泛域覆盖的精确主机")

    return [
        {"host": host, "description": f"Priority CN: {host.lstrip('*.')}"}
        for host in hosts
    ]


def split_tunnel_url(profile_id):
    """返回指定 Profile 的 Split Tunnel 读写地址；空 ID 表示默认策略。"""
    policy_path = f"/devices/policy/{profile_id}/{MODE}" if profile_id else f"/devices/policy/{MODE}"
    return f"https://api.cloudflare.com/client/v4/accounts/{ACCOUNT_ID}{policy_path}"


def canonical_host(host):
    """路由域名只做大小写和末尾点清理；必须保留 *.example.com 通配语义。"""
    return str(host).strip().lower().rstrip(".")


def route_key(route):
    """生成路由去重键；域名保留通配符，CIDR 规范化为 network 形式。"""
    host = route.get("host")
    if host:
        return ("host", canonical_host(host))

    address = route.get("address")
    if address:
        try:
            return ("cidr", str(ipaddress.ip_network(str(address), strict=False)))
        except ValueError:
            return ("address", str(address).strip())

    return None


def clean_route(route):
    """只保留 Cloudflare 写入需要的字段，避免把 GET 返回的只读元数据回写。"""
    item = {}
    host = route.get("host")
    address = route.get("address")
    if host:
        item["host"] = canonical_host(host)
    elif address:
        try:
            item["address"] = str(ipaddress.ip_network(str(address), strict=False))
        except ValueError:
            item["address"] = str(address).strip()

    description = route.get("description")
    if description is not None:
        item["description"] = str(description)
    return item


def is_managed_route(route):
    description = str(route.get("description") or "")
    return description.startswith(MANAGED_DESCRIPTION_PREFIXES)


def get_existing_routes(profile_id):
    """读取当前 Split Tunnel；读取失败时中止，避免在未知现状下整表覆盖。"""
    target_name = profile_id or "default"
    url = split_tunnel_url(profile_id)
    resp = requests.get(url, headers=HEADERS, timeout=(10, 30))
    try:
        body = resp.json()
    except ValueError:
        body = {}

    if resp.status_code != 200 or body.get("success") is False:
        details = body.get("errors") or resp.text[:500]
        raise RuntimeError(f"读取 Profile {target_name} 现有 Split Tunnel 失败：{details}")

    return body.get("result") or []


def extract_manual_routes(existing_routes):
    """保留非本脚本管理的路由（手工规则、Cloudflare 内置本地网段等）。"""
    manual = []
    seen = set()
    for route in existing_routes:
        if is_managed_route(route):
            continue
        key = route_key(route)
        if key is None or key in seen:
            continue
        seen.add(key)
        manual.append(clean_route(route))
    return manual, seen


def merge_routes(generated_routes, manual_routes):
    """生成规则在前，手工/内置规则在后；同键只保留先生成的一条。"""
    merged = []
    seen = set()
    for route in generated_routes + manual_routes:
        key = route_key(route)
        if key is None or key in seen:
            continue
        seen.add(key)
        merged.append(route)
    return merged


def sync_profile(profile_id, routes):
    """把合并后的路由写入指定 Profile；空 profile_id 表示默认策略。"""
    target_name = profile_id or "default"
    url = split_tunnel_url(profile_id)

    print(f"🔄 写入 Profile {target_name} ...")

    # 必须设超时：Cloudflare API 一旦挂起，作业会一直挂到 6 小时上限，
    # 而 concurrency 组会连带堵住后续定时运行与保活作业
    resp = requests.put(url, json=routes, headers=HEADERS, timeout=(10, 60))

    # Cloudflare v4 的响应信封：HTTP 200 也可能带 success:false，
    # 只看状态码会把失败误报成「同步成功」。非 2xx 也尽量解析错误体。
    try:
        body = resp.json()
    except ValueError:
        body = {}

    ok = resp.status_code in (200, 204) and body.get("success") is not False

    if ok:
        print(f"✅ Profile {target_name} 同步成功：{len(routes)} 条路由 | Mode: {MODE}")
        return

    details = []
    if body.get("errors"):
        details.append(json.dumps(body.get("errors"), ensure_ascii=False))
    if resp.text and not body:
        details.append(resp.text[:1000])

    raise RuntimeError(
        f"Profile {target_name} 同步失败：HTTP {resp.status_code}"
        + (f"；{'; '.join(details)}" if details else "")
    )


def build_generated_routes(cidrs, domains, priority_entries, max_rules, existing_keys):
    """按固定域名、动态域名、IP 的顺序生成，并避开已有手工规则的同键条目。"""
    if len(priority_entries) > max_rules:
        raise ValueError(
            f"固定优先域名有 {len(priority_entries)} 条，超过单策略 {max_rules} 条上限"
        )

    remaining_rules = max_rules - len(priority_entries)

    dynamic_candidates = []
    for domain in domains:
        route = {"host": domain}
        if route_key(route) not in existing_keys:
            dynamic_candidates.append(domain)

    max_dynamic_domains = min(
        TARGET_DOMAIN_N,
        len(dynamic_candidates),
        remaining_rules,
    )
    remaining_rules -= max_dynamic_domains

    ip_candidates = []
    for cidr in cidrs:
        route = {"address": cidr}
        if route_key(route) not in existing_keys:
            ip_candidates.append(cidr)

    max_ips = min(len(ip_candidates), remaining_rules)

    dynamic_domain_entries = [
        {"host": d, "description": "CN Domain"}
        for d in dynamic_candidates[:max_dynamic_domains]
    ]
    ip_entries = [
        {"address": cidr, "description": "CN IP"}
        for cidr in ip_candidates[:max_ips]
    ]

    routes = priority_entries + dynamic_domain_entries + ip_entries
    counts = {
        "priority": len(priority_entries),
        "dynamic": len(dynamic_domain_entries),
        "ip": len(ip_entries),
    }
    return routes, counts


def update_split_tunnels(cidrs, domains):
    priority_entries = build_priority_domain_entries()
    domains = filter_dynamic_domains(domains, PRIORITY_SUFFIXES)

    targets = parse_profile_targets()
    print(f"   目标 Profile：{len(targets)} 个 -> {', '.join(label for label, _ in targets)}")

    failures = []
    for label, profile_id in targets:
        try:
            existing_routes = []
            manual_routes = []
            manual_keys = set()

            if PRESERVE_EXISTING_ROUTES:
                existing_routes = get_existing_routes(profile_id)
                manual_routes, manual_keys = extract_manual_routes(existing_routes)

            if len(priority_entries) + len(manual_routes) > MAX_RULES:
                raise ValueError(
                    f"固定优先域名 {len(priority_entries)} 条 + 需保留的现有规则 "
                    f"{len(manual_routes)} 条已超过 {MAX_RULES} 条上限；"
                    "请减少固定域名或手工规则，或关闭 PRESERVE_EXISTING_ROUTES"
                )

            generated_routes, counts = build_generated_routes(
                cidrs,
                domains,
                priority_entries,
                MAX_RULES - len(manual_routes),
                manual_keys,
            )
            routes = merge_routes(generated_routes, manual_routes)

            if len(routes) > MAX_RULES:
                print(f"⚠️ Profile {label} 规则总数超出限制，已截断至 {MAX_RULES} 条")
                routes = routes[:MAX_RULES]

            if not routes:
                raise ValueError("没有可同步的有效路由，已停止调用 Cloudflare API")

            print(
                f"   Profile {label}：固定域名 {counts['priority']} | "
                f"动态域名 {counts['dynamic']} | IP {counts['ip']} | "
                f"保留现有 {len(manual_routes)} | 合并后 {len(routes)}"
            )
            sync_profile(profile_id, routes)
        except Exception as exc:
            print(f"❌ Profile {label} 同步失败：{exc}")
            failures.append((label, str(exc)))

    if failures:
        details = "\n".join(f"- {label}: {message}" for label, message in failures)
        raise RuntimeError(
            f"{len(failures)}/{len(targets)} 个 Profile 同步失败：\n{details}"
        )

    print(f"✅ 全部 {len(targets)} 个 Profile 同步完成 | Mode: {MODE}")


if __name__ == "__main__":
    print("🔄 拉取最新 CN geo 数据...")
    cidrs   = get_cn_cidrs()
    domains = get_cn_domains()
    update_split_tunnels(cidrs, domains)
