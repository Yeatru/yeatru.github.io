# 源码与发布目录分离重构计划

## Context

当前仓库根目录混放约 950 个公开 HTML、图片、站点数据、开发脚本与内部文档，GitHub 根目录难以浏览。用户选择将源码与发布目录分离，同时要求现有公开 URL、页面内容、SEO、重定向、多语言页面和 Pages Functions/KV 询盘行为不变，不迁移 Hugo。

本次采用**原样搬迁 + 纯复制构建**，不重新生成页面、不借重构删内容。目标是让仓库根目录只保留少量配置和源码目录；构建产物 `dist/` 不提交 Git。此任务只解决目录组织，**不会缩小现有约 1.02 GiB 的 Git 历史**。

## 目标结构

```text
/                         # 仓库根目录
├── site/                 # 当前线上静态文件的源副本，保持原相对路径
│   ├── index.html
│   ├── product-*.html
│   ├── Images/
│   ├── es/ fr/ ru/ ar/
│   ├── _headers
│   ├── _redirects
│   └── ...
├── functions/            # 原样留在仓库根目录，代码不变
├── scripts/              # 现有维护脚本 + 新 build.mjs
├── _dev/                 # 现有一次性/旧开发脚本，不纳入发布
├── i18n/                 # 多语言源资源（若当前线上也访问，则同步纳入 site）
├── dist/                 # 构建生成，.gitignore，不提交
├── wrangler.toml
└── .gitignore
```

Cloudflare 官方要求 `/functions` 位于 Pages **项目根目录而非静态输出目录**，因此不移动到 `site/` 或 `dist/`；静态输出目录可独立设为 `dist`。

## 实施步骤

### 1. 建立不可变基线
- 记录当前 commit、生产 Deployment ID 和 Cloudflare Pages 构建配置，保留可回滚点。
- 为当前生产静态文件建立“相对路径 + SHA-256”清单；不运行任何旧生成器。
- 用 sitemap、内部链接和静态资源引用核对生产文件范围；不确定是否公开使用的文件先保留，避免误删。

### 2. 原样迁移静态发布源码
- 使用 `git mv` 将公开 HTML、CSS、浏览器 JS、站点 JSON、XML/TXT、图标、验证文件、`Images/`、`.well-known/`、多语言输出目录及 `_headers`、`_redirects` 等移入 `site/`。
- 保留这些文件在 `site/` 内的原相对路径和字节内容，尤其包括 `site-data*.json`、`products.xml`、`sitemap*.xml`、`robots.txt`。
- `functions/`、开发脚本、内部文档和本地工具不复制进发布目录；不修改任何 HTML 中的相对链接、canonical、hreflang 或 JSON-LD。

### 3. 添加无依赖构建
- 新增 `scripts/build.mjs`，仅使用 Node 内置 `fs`：
  1. 校验 `site/` 存在；
  2. 安全清空并重建 `dist/`；
  3. 将 `site/` 原样递归复制到 `dist/`，覆盖点文件、空格及 Unicode 文件名；
  4. 不复制 `functions/`、`_dev/` 或其他开发文件，不转换页面内容。
- `.gitignore` 增加 `/dist/`，避免源码和构建产物双重提交。
- `wrangler.toml` 将 `pages_build_output_dir` 从 `.` 改为 `dist`，保留 compatibility date/flags。
- 不需要引入 npm 依赖或 Hugo。

### 4. 修复维护脚本的工作目录
- 为仍在使用的生成流程统一区分 `REPO_ROOT` 与 `SITE_ROOT`，网页、站点数据和 sitemap 的读写指向 `site/`。
- 重点调整 `build_i18n.py`、`scripts/generate_product_pages.py`、`scripts/generate_100_blogs.py`、`scripts/update_blog_listing.py`、`_dev/generate_static_products.py`；只改路径，不运行批量再生成。
- `_dev/` 中历史一次性修复脚本不执行，也不借机批量重写。

### 5. 配置 Cloudflare Pages
- 保持同一项目、仓库根目录和现有 `INQUIRIES` KV 绑定不变。
- 设置 Framework preset 为 None，Build command 为 `node scripts/build.mjs`，Build output directory 为 `dist`，Root directory 留空。
- 先通过非生产分支触发 Preview；验收通过后才合并 `main` 触发生产全新部署，不使用旧部署重试代替验证。

## 验证

1. **构建一致性**：连续运行两次 `node scripts/build.mjs`；比较基线、`site/`、`dist/` 的文件数、相对路径和逐文件 SHA-256，确认生产静态文件无遗漏、无内容变化，且 `dist/functions` 不存在。
2. **本地路由检查**：从 `dist/` 启动静态服务，检查首页、产品、博客、分类、多语言、robots/sitemap、图片及内部链接；确认没有把 `/site/...` 或 `/dist/...` 暴露到公开 URL。
3. **Preview 验收**：
   - 抽查 clean URL、`.html` URL、旧产品/博客 301、产品 query 重定向和图片代理。
   - 核对响应中的 title、description、canonical、hreflang、JSON-LD，以及 `_headers` 的缓存/安全策略。
   - 验证 GEO 中间件和 `X-Yeatru-Geo`。
   - `/api/inquiry` GET 返回 405，合法测试 POST 返回 `{"ok":true,"stored":true}`，随后只删除该测试 KV 记录。
4. **生产复测**：合并后重复关键 URL、Functions、KV、多语言和 sitemap 检查，并确认线上首页与当前版本无视觉差异。

## 回滚

如 Preview 或生产异常：立即恢复旧 Pages Deployment；若需继续修复，则恢复 Pages 原 Build command/output 配置，并 revert 搬迁提交。`functions/` 和 KV 全程不改，回滚不涉及数据迁移。

## 关键文件

- `site/`（由原生产静态文件原样迁移）
- `scripts/build.mjs`（新增）
- `.gitignore`
- `wrangler.toml`
- `build_i18n.py`
- `scripts/generate_product_pages.py`、`scripts/generate_100_blogs.py`、`scripts/update_blog_listing.py`
- `_dev/generate_static_products.py`
- `functions/`（仅验证，保持原样）

参考：Cloudflare [Functions Get started](https://developers.cloudflare.com/pages/functions/get-started/) 与 [Build configuration](https://developers.cloudflare.com/pages/configuration/build-configuration/)。
