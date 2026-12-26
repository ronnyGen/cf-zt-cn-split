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
]

# 合法域名正则：只保留标准域名格式，过滤脏数据
VALID_DOMAIN_RE = re.compile(r'^([a-zA-Z0-9]([a-zA-Z0-9\-]{0,61}[a-zA-Z0-9])?\.)+[a-zA-Z]{2,}$')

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
    hosts = []
    for suffix in PRIORITY_DOMAIN_SUFFIXES:
        for host in (suffix, f"*.{suffix}"):
            if host not in hosts:
                hosts.append(host)

    for host in PRIORITY_EXACT_HOSTS:
        if host not in hosts:
            hosts.append(host)

    return [
        {"host": host, "description": f"Priority CN: {host.lstrip('*.')}"}
        for host in hosts
    ]


def sync_profile(profile_id, routes):
    """把同一份路由写入指定 Profile；空 profile_id 表示默认策略。"""
    if profile_id:
        url = (
            f"https://api.cloudflare.com/client/v4/accounts/{ACCOUNT_ID}"
            f"/devices/policy/{profile_id}/{MODE}"
        )
        target_name = profile_id
    else:
        url = f"https://api.cloudflare.com/client/v4/accounts/{ACCOUNT_ID}/devices/policy/{MODE}"
        target_name = "default"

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


def update_split_tunnels(cidrs, domains):
    priority_entries = build_priority_domain_entries()
    if len(priority_entries) > MAX_RULES:
        raise ValueError(
            f"固定优先域名有 {len(priority_entries)} 条，超过单策略 {MAX_RULES} 条上限"
        )

    remaining_rules = MAX_RULES - len(priority_entries)

    # 动态域名取 TARGET_DOMAIN_N 条；固定优先域名始终保留。
    max_dynamic_domains = min(
        TARGET_DOMAIN_N,
        len(domains),
        remaining_rules,
    )
    max_ips = min(
        remaining_rules - max_dynamic_domains,
        len(cidrs),
    )

    # 固定优先域名在前，其次是动态域名，IP 规则最后兜底。
    dynamic_domain_entries = [
        {"host": d, "description": "CN Domain"}
        for d in domains[:max_dynamic_domains]
    ]
    ip_entries = [
        {"address": cidr, "description": "CN IP"}
        for cidr in cidrs[:max_ips]
    ]
    routes = priority_entries + dynamic_domain_entries + ip_entries

    print(
        f"   优先域名：{len(priority_entries)} 条 | "
        f"动态域名：{len(dynamic_domain_entries)} 条 | "
        f"IP 规则：{len(ip_entries)} 条 | 合计：{len(routes)} 条"
    )

    if len(routes) > MAX_RULES:
        print(f"⚠️  规则总数超出限制，已截断至 {MAX_RULES} 条")
        routes = routes[:MAX_RULES]

    if not routes:
        raise ValueError("没有可同步的有效路由，已停止调用 Cloudflare API")

    targets = parse_profile_targets()
    print(f"   目标 Profile：{len(targets)} 个 -> {', '.join(label for label, _ in targets)}")

    failures = []
    for label, profile_id in targets:
        try:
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
