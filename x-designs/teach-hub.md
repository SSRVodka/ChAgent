# Design Notes

## Teach Hub

Teach Hub 是一个公开 Skill 包目录，用来收集和分发可复用的教学模块。它不直接替换现有
`backend/skills/*/SKILL.md` 机制；上传到 Hub 的内容只进入目录和下载 API，避免未经审核的内容影响生产对话。

### 数据模型

- `teach_hub_skills` 保存 Skill 包的最新版本：`slug`、名称、简介、作者、上传者、标签 JSON、版本号、Markdown 内容、下载次数、发布者身份（`owner_actor_type`、`owner_actor_id`）和时间戳。
- `teach_hub_ratings` 只保存评分。评分与登录用户绑定，通过 `(skill_id, actor_type, actor_id)` 保证同一用户对同一 skill 只有一条有效评分；再次评分时直接覆盖旧分值。
- `teach_hub_comments` 独立保存评论。评论和评分分离，避免“打分即评论”的耦合；评论只做线性展示，不做楼中楼。
- 兼容已有数据：保留现有 `teach_hub_ratings` 记录；历史评分里附带的 `comment` 文本迁移到 `teach_hub_comments`，不删除旧列，避免生产数据丢失。历史 Teach Hub skill 若没有发布者身份，则默认视为只读，不开放编辑。

### API

- `/api/teach-hub/skills`：列表、创建内联 Markdown。
- `/api/teach-hub/skills/upload/json`：上传包含元数据和 `skill_md` 的 JSON 文件。
- `/api/teach-hub/skills/upload/markdown`：上传元数据和 `SKILL.md` 文件。
- `/api/teach-hub/skills/{slug}` `PUT`：仅发布者本人可编辑 skill 元数据和 Markdown 内容。
- `/api/teach-hub/skills/{slug}/download`：下载 JSON Skill 包，同时增加下载次数。
- `/api/teach-hub/skills/{slug}/skill.md`：下载纯 Markdown 内容。
- `/api/teach-hub/skills/{slug}`：返回详情、聚合评分、当前用户已有评分和线性评论列表。
- `/api/teach-hub/skills/{slug}/ratings`：提交评分；要求已登录用户，重复提交会覆盖旧评分。
- `/api/teach-hub/skills/{slug}/comments`：提交评论；要求已登录用户。
- `/api/teach-hub/mcp/`：同 FastAPI 端口挂载官方 Python MCP SDK 的 Streamable HTTP server。

### 身份与权限

- Teach Hub 的浏览、详情、下载仍允许匿名访问，保持现有公开目录能力。
- 评分和评论要求带登录身份。后端同时接受教师 JWT 和学生 JWT：
  - 教师使用现有后台 `/hub`；
  - 学生使用登录后的学生社区入口；
- 由于教师 JWT 目前以用户名为主体、学生 JWT 以学生 ID 为主体，Teach Hub 内部统一规整为 `actor_type + actor_id + display_name`。
- 上传请求若带登录身份，则在 skill 上记录发布者身份；编辑权限完全基于该身份判断，不信任前端提交的 `uploader_name` 文本。

### 前端

- 教师端继续通过后台 `/hub` 访问 Teach Hub。
- 学生端不再暴露公开 `/teach-hub` 路径，而是在学生聊天页提供社区入口，进入学生侧 Teach Hub 页面。
- 详情抽屉保留评分和评论两个交互区。评分区只显示 5 星，点击星星即直接提交，不再增加额外说明文案或确认按钮；评论独立展示和提交。
- 发布者在详情页看到“编辑 Skill”入口；非发布者不显示该入口。
- `SKILL.md` 内容仍可下载，但详情页不再内嵌 Markdown 预览，避免信息噪音。
- 评论列表按创建顺序线性编号，前端渲染为 `#1`、`#2`，不增加回复层级，避免引入额外复杂度。
- 页面风格保持现有 Ant Design 的紧凑工具型界面，不改动后台导航结构。

### MCP

MCP 使用 `mcp.server.fastmcp.FastMCP`，挂载在 `/api/teach-hub/mcp/`，随 FastAPI 同进程启动。
当前 tools 包括 `search_skills`、`get_skill_package`、`download_skill_markdown` 和
`upload_skill_package`。项目固定 `mcp[cli]==1.13.1`，避免最新 MCP SDK 间接升级到与 `fastapi==0.115.0`
不兼容的 `starlette==1.0.0`。

### Client

`tools/teach_hub_client.py` 保留同一组命令，但内部拆成两个独立实现：`StandardTeachHubClient` 调用普通 HTTP
API，`MCPTeachHubClient` 调用 MCP tools。命令行通过 `--client standard|mcp` 显式选择；默认仍为 `mcp`，保持既有
脚本行为兼容。标准客户端接受 ChAgent 根地址或 `/api/teach-hub` 地址，MCP 客户端接受根地址或
`/api/teach-hub/mcp` 地址。

### 兼容性

现有 Skills 管理页、对话注入和文件目录不变。新表通过 SQLAlchemy `create_all` 创建；SQLite 通过轻量迁移补齐新列/新表/唯一索引，避免要求用户手工清库。现有下载、上传、MCP、后台 `/hub` 路径保持可用。
