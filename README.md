# cc-coldspan-lab · 冷链跨段中转台

其他垂类 · 冷链药品中转合规。

- 后端：Litestar + Uvicorn + SQLite  
- 前端：多 HTML 真翻页 + 右侧冰青抽屉  
- 端口：**13100**  
- 账号：`dispatcher` / `coldspan`（写）或 `observer` / `coldspan`（只读）

## 主链八页

廊道名册 → 到件收货 → 记录仪绑箱 → 超温事件 → 扣留匣 → 放行证 → 路段铅封 → 交班贯验

跨表联检读口走 `/api/linkage/*` 与页面「跨表联检」面板，禁止单点冒充齐套。

## 本地

```powershell
cd claude-workspace\scripts
python _smoke_lab_access.py --dir ..\cc-coldspan-lab --keep-up
# http://127.0.0.1:13100/login
```
