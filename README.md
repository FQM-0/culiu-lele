# 别讲了 · 背单词 · BieJiangLiao

> 仓库地址：https://github.com/FQM-0/culiu-lele

## 项目简介

一款面向手机端的**游戏化背单词** Web 应用。玩家在话痨 NPC「老段」的陪伴下，通过房间逃脱闯关、SRS 错题复习、词灵收集、扭蛋皮肤、小游戏、好友对战与真人对战来记忆单词。

- 词库：中考 / 高考 / CET4 / CET6 / 考研 / 雅思 / 托福 / GRE 共 8 个等级，每级 300 词，共 **2400** 词
- 前端：单文件原生 HTML/CSS/JS 应用（内联 SVG 手绘风，无框架、零 CDN），支持 PWA
- 后端：Python **Flask + SQLite**，提供账号、云存档、社交、对战、匹配、礼物应援、排行榜与 GM 管理接口

项目已完成部署适配（deploy-kit-v1）：入口固定为根目录 `app.py`，SQLite 数据写入 `DATA_DIR/data.db`，可直接 `gunicorn app:app` 部署。

## 主要功能

- **学习闯关**：每关 20 词、5 关一单元；学 → 练 → 考循环，SRS 错题本
- **小游戏合集**：翻牌、快判、单词雨、听音、拼词、连连看、卡牌、默写、跟读打分（Web Speech API）、电台、每日挑战、短剧等十余种玩法
- **收集与成长**：扭蛋皮肤（含隐藏皮肤）、装备与场景装饰、按单词哈希生成的「词灵」图鉴、赛季段位、年龄模式、积分/金币/连胜
- **社交与竞技**：好友搜索/添加/删除、异步对战（发出挑战 → 对方作答 → 比成绩与用时）、真人对战（随机匹配 / 好友邀请）、每日挑战榜、周榜、送皮肤礼物、每日应援
- **家长/个人工具**：家长周报、每日目标、提醒、打卡连胜
- **离线与云端双模式**：连接后端时使用 SQLite 云存档（Bearer token）；未连接时可退回浏览器 `localStorage` 本地模式
- **PWA**：提供 `manifest.webmanifest`、`sw.js`、`icon.svg`、`favicon.ico`
- **GM 管理**：兑换码/管理员接口查看用户数据（接口：`GET /api/admin/users?code=...`）

## 技术栈

| 层次 | 技术 |
| --- | --- |
| 前端 | 原生 HTML / CSS / JavaScript 单页应用（`static/biejiangliao.html`，约 1.5 万行，内联 SVG）、Web Speech API、Web Audio、localStorage、Service Worker |
| 后端 | Python 3、Flask 3、SQLite3（`sqlite3` 标准库）、`hashlib` PBKDF2 密码哈希、Bearer 会话令牌 |
| 部署 | gunicorn（`gunicorn app:app`）、`requirements.txt`、`check.py` 自检 |

## 项目架构

```
背单词/
├─ app.py                       # Flask 入口：页面/PWA + 全部 /api 接口 + SQLite 业务逻辑
├─ requirements.txt             # flask==3.1.3 / gunicorn==23.0.0
├─ .gitignore                   # 忽略 data/、__pycache__ 等
├─ check.py                     # deploy-kit-v1 部署自检脚本
├─ static/
│  └─ biejiangliao.html         # 单页前端（界面、词库 WORDS、小游戏、API 调用）
├─ 启动.command / 启动-谷歌语音.command   # macOS 本地启动脚本（Flask 端口 8765）
├─ vibe-coding-talk/            # 结课展示演示文稿（非运行必需）
├─ *.png                        # 皮肤 / 场景预览图
└─ data/                        # 运行时自动创建（已 gitignore，不提交）
   └─ data.db                   # SQLite 数据库
```

### 后端模块（`app.py`）

- **基础设施**：`connect()`、`init_db()`、`migrate_legacy()`、`json_response()`、`as_text/as_int/as_finite_float/safe_round` 等校验与序列化工具
- **鉴权**：`auth()` 解析 `Authorization: Bearer <token>` 查询 `sessions` 表；密码 PBKDF2-HMAC 加盐哈希
- **账号与存档**：注册 / 登录 / 登出、`/api/state` 云端存档读写（只接受 dict 结构，拒绝 NaN/Infinity）、抽卡记录
- **社交**：搜索、好友双向增删、异步对战、每日挑战榜、周榜
- **互动**：礼物（送皮肤/领取）、应援（每日一次/领取）
- **真人匹配**：随机匹配排队配对、好友邀请、开始/交卷/结算/取消，事务 + `BEGIN IMMEDIATE` 防并发冲突
- **页面与 PWA**：`/`、`/index.html`、`/biejiangliao.html` 返回单页；manifest / sw / icon / favicon

### SQLite 数据表

`users`、`sessions`、`player_state`、`draws`、`friends`、`duels`、`gifts`、`cheers`、`challenges`、`live_matches`

### 主要 API

| 分组 | 方法与路径 |
| --- | --- |
| 页面/PWA | `GET /`、`GET /index.html`、`GET /biejiangliao.html`、`GET /manifest.webmanifest`、`GET /sw.js`、`GET /icon.svg`、`GET /favicon.ico`、`GET /healthz` |
| 账号 | `POST /api/register`、`POST /api/login`、`POST /api/logout`、`GET /api/ping`、`GET /api/stats` |
| 存档 | `GET /api/state`、`PUT /api/state`、`POST /api/draw` |
| 社交/对战 | `GET /api/search`、`GET/POST/DELETE /api/friends`、`POST /api/duel`、`POST /api/duel/play`、`GET /api/duels`、`GET/POST /api/challenge`、`GET /api/weekly` |
| 礼物/应援 | `GET /api/gifts`、`POST /api/gift`、`POST /api/gift/claim`、`GET /api/cheers`、`POST /api/cheer`、`POST /api/cheer/claim` |
| 真人匹配 | `POST /api/match/join`、`POST /api/match/friend`、`POST /api/match/accept`、`POST /api/match/result`、`POST /api/match/cancel`、`GET /api/match/status`、`GET /api/match/invites` |
| 管理 | `GET /api/admin/users?code=...` |

除页面、manifest、sw、icon、favicon、`/healthz`、`OPTIONS` 预检外，接口统一返回 JSON（含 CORS 头与 `Cache-Control: no-store`）。

## 数据存储与环境变量

| 变量 | 说明 | 默认值 |
| --- | --- | --- |
| `DATA_DIR` | 数据目录，SQLite 文件为 `DATA_DIR/data.db` | 项目下 `data/` |

- 首次启动若项目根存在旧 `data.db`，会自动迁移到 `DATA_DIR/data.db`（仅当目标不存在时复制，不覆盖已有数据）
- 首次运行会按 `CREATE TABLE IF NOT EXISTS` 初始化空库

## 本地运行

```powershell
pip install -r requirements.txt
python -m flask --app app run --port 8765
# 浏览器打开 http://127.0.0.1:8765/
```

macOS 可双击 `启动.command`（等价于 Flask 监听 8765 并打开浏览器）；`启动-谷歌语音.command` 会额外使用本地代理启动独立 Chrome 以支持谷歌语音识别。

## 部署

```bash
pip install -r requirements.txt
gunicorn app:app
```

提交前可运行 `python check.py` 检查是否符合 deploy-kit-v1 规范。

## 备注

- 仓库中不包含 `data.db`（原运行数据已另行备份）；线上首次启动为空库。
- 前端内置的积分 / 抽卡 / 对战成绩由客户端上报，属于课程演示定位；正式运营需在服务端增加更严格校验。
- GM 兑换码等管理配置在 `app.py` 中，公网使用前建议修改。
