# KiwiBeat 站点

[English](./README.md) | 简体中文

## 开发

需要 Node.js 24+、pnpm 10+ 和 GNU Make。在仓库根目录运行：

```bash
make install-site
make dev-site
```

打开 [localhost:8081](http://localhost:8081)。修改手册或导航后，运行
`pnpm --dir site run site-data` 并刷新页面。

检查：`make check-site`（类型）、`make test-site`（测试）。

## 关键文件

| 用途 | 位置 |
| --- | --- |
| 语言、路由和元数据 | `docs.config.json`、`site.config.ts` |
| 首页区块 | `src/pages/home/` |
| 首页翻译 | `src/i18n/messages/` |
| 手册和导航 | `content/manual/<locale>/`、`content/manual/navigation.json` |
| 插图和静态资源 | `src/assets/`、`public/` |

引用 public 资源时，地址加上 `siteConfig.baseURL` 前缀以支持子路径部署。

## 构建与部署

本地验证 GitHub Pages 构建：

```bash
export SITE_BASE_PATH=/kiwi-beat/
export VITE_SITE_ORIGIN=https://galacean.github.io
make check-site
make build-site
make test-site
```

产物位于 `site/dist/`，包含手册、搜索索引和各路由的 HTML。
根路径部署时，`SITE_BASE_PATH` 用 `/`；其他路径需首尾带斜杠。
`VITE_SITE_ORIGIN` 仅填写协议、主机名和端口（如有），不含路径。

在 **Settings → Pages → Build and deployment → Source** 选择 **GitHub Actions**。
[部署工作流](../.github/workflows/deploy-site.yml) 在推送到 `main` 或从 `main` 手动触发时构建并部署，
根据 Pages 网址设置基础路径和站点源。

## 许可证

[MIT](../LICENSE) · [Design Bridge、Remix Icon 与 highlight.js 声明](./public/licenses)
