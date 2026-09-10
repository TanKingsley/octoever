// 采集默认 User-Agent —— 前端唯一事实源（镜像后端 crawl/ua.py）。
// 历史默认 'OctoEverDataBot/1.0' 是自报机器人令牌，易被目标站 WAF / UA 白名单拦截；
// 2026-09 起统一用真实桌面浏览器 UA（Chrome / Windows NT 10.0 x64）。站点/采集源
// user_agent 显式填写仍优先，本默认只兜「未填」路径。
export const DEFAULT_UA =
  'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36'
