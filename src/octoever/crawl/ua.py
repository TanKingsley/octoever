"""采集默认 User-Agent —— 唯一事实源（叶子模块，勿 import 其它 store，防环）。

历史默认 `OctoEverDataBot/1.0` 是自报机器人令牌：目标站 WAF / UA 白名单对
「非真实浏览器」UA 更易拦截，且公网可反查到非真实标识（部分站直接 403/跳验证码）。
2026-09 起统一改为**真实桌面浏览器 UA**（Chrome / Windows NT 10.0 x64）作默认，
降低被反爬识别的概率。各采集模块一律从本模块取，杜绝字面量漂移。

注意：这只是「默认」。站点（access）与采集源各自 `user_agent` 字段存非空值优先，
effective merge / 存储归一都会用显式值覆盖本默认 —— 改这里只影响「新建未填 UA」
与「空 UA 兜底」两类路径。
"""

# 真实浏览器 UA：Chrome 桌面版完整令牌串（平台 + 内核 + 版本 + Safari 兼容段缺一不可，
# 很多 UA 白名单要求 AppleWebKit 与 Safari/537.36 成对出现，否则判为伪造）。
DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)
