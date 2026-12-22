# 导航盘点与收敛

2026-12-22 用真实 Electron 窗口（CDP `Runtime.evaluate`）对 `dist/` 做了一次 DOM 盘点，记录在 `app/.tmp/nav-audit-before.json`；优化后用 `npm run test:e2e` 里的 `NAV_AUDIT` 断言复测。本文记录「哪个目的地有几个入口、怎么处理、为什么」。

## 优化前 → 优化后

| 目的地 | 优化前入口 | 优化后 |
|---|---|---:|
| 图表 | 品牌 logo、主导航「图表」 | 保留（品牌=返回工作区的惯例） |
| 因子库 | 主导航「因子库」、IconRail 烧瓶、工具栏「Qlib 因子 158」、因子速览「打开因子实验室」、右栏标题「因子实验室」 = **5 个通用入口**；另有 6 张分类卡、8 张因子卡、策略测试「查看当前因子」 = 15 个带因子 ID 的深链 | 只保留主导航「因子库」1 个通用入口；上下文深链全部保留 |
| 因子轮动 | 主导航 1 个 | 1 个 |
| 自动研究 | 主导航 1 个 | 1 个 |
| AI 研究 | 主导航 1 个 | 1 个 |
| 策略测试 | 主导航「策略测试」 + BottomDock「策略测试」页签 = **2 个** | 只保留 BottomDock 页签 |
| 数据仓库 | 主导航「数据」、IconRail 数据库、BottomDock「数据仓库」页签、设置「查看数据仓库详情」 = **4 个** | BottomDock 页签为唯一入口；设置里的跨模块说明链接保留 |
| 自选 + 7 个截面榜 | IconRail 8 个图标按钮 + WatchlistPanel 8 个页签 = **16 个** | 只保留 WatchlistPanel 的 8 个页签 |
| 设置 | 顶栏齿轮 + IconRail 帮助 = **2 个** | 只保留顶栏齿轮 |
| 标的搜索 | 顶栏搜索、`Ctrl+K`、`/`、自选「+」及空状态 CTA、对比标的搜索（compare 模式） | 保留：快捷键是别名，自选 `+` / 对比是带上下文的搜索 |

实测优化前 DOM：`topnav` 7 项、`.rail` 11 个按钮、`.wl-mini-tab` 8 个、`.dock-tab` 3 个、`.tb-factor-shortcut` 1 个、通用因子入口 2 个、设置按钮 2 个。

## 处理原则

1. **一个工作区只有一个全局入口。** 全局入口统一在 `TopBar`，`PRIMARY_NAV` 共 5 项：`图表 / 因子库 / 因子轮动 / 自动研究 / AI 研究`，用 `aria-current="page"` 标当前项。
2. **面板级切换留在面板里。** 自选/榜单由 `WatchlistPanel` 的 8 个页签切换；因子速览/策略测试/数据仓库由 `BottomDock` 的 3 个页签切换。它们不再复制到顶栏或独立侧栏。
3. **带上下文的深链不算重复。** 点 6 张因子分类卡、右栏 8 张因子 mini 卡、策略测试「查看当前因子」会带着特定因子 ID 进入因子实验室，和主导航打开「上次查看的因子」不是同一个跳转，保留。设置弹层里的「查看数据仓库详情」是同一弹层内的跨模块说明链接，保留。
4. **删除重复容器本身。** `IconRail` 整个组件（及其 CSS）已删除，工作区释放 44px 宽度。

### 删掉的重复入口

| 入口 | 原来去往 | 原因 |
|---|---|---|
| `IconRail` 8 个列表按钮 | `setLeftPanel(...)` | 与 WatchlistPanel 的 8 个页签完全同状态、同目的地 |
| `IconRail` 烧瓶按钮 | `openFactor('ROC20')` | 与主导航「因子库」重复 |
| `IconRail` 数据库按钮 | `handleOpenData()` | 与 BottomDock「数据仓库」页签重复 |
| `IconRail` 帮助按钮 | 设置弹层 | 与顶栏齿轮重复 |
| `ChartToolbar` 的 `Qlib 因子 158` 按钮 | `openFactor('ROC20')` | 与主导航「因子库」重复，还常驻占用工具栏宽度 |
| 因子速览的「打开因子实验室」按钮 | `openFactor('ROC20')` | 与主导航「因子库」重复；6 张分类卡仍是有效深链 |
| 右栏「因子实验室 >」标题链接 | `openFactor()` | 与主导航「因子库」重复；8 张因子卡仍是有效深链 |
| 主导航「策略测试」「数据」 | BottomDock 页签 | 与底部面板自己的页签重复；BottomDock 在收起时标题栏仍可见 |

## 单一事实来源

- 新增 `app/src/lib/navigation.ts`：`PRIMARY_NAV`、`LEFT_PANEL_TABS`、`DOCK_TABS`。
  `TopBar` / `WatchlistPanel` / `BottomDock` 只从这份注册表读取 key 和文案，图标留在各组件里（纯表现）。
  组件里不再各写一份本地 tab 数组。
- `TopBar` 的导航状态类型从 `NavKey`（含 `strategy`/`data`）收敛为 `PrimaryNavKey`。
  `BottomDock` 页签加了 `data-dock-tab`，和左栏的 `data-panel` 一样便于盘点。
- 弹层状态从 `factorLabOpen / rotationOpen / researchOpen / agentOpen / settingsOpen` 五个布尔收敛为
  一个 `activeModal: 'factor' | 'rotation' | 'research' | 'agent' | 'settings' | null`。
  之前每个导航处理函数都要手写「关掉另外三个」，且 `Ctrl+K` 只关了 `settings`：在因子库/轮动/自动研究/AI 研究打开时按
  `Ctrl+K`，搜索框会开在弹层后面（同一时刻两个弹层）。现在 `Ctrl+K` 统一先清空 `activeModal` 再开搜索，`/` 在任意弹层打开时不触发。
- 没有改任何后端 / IPC / localStorage key，无迁移。

## 复测

```powershell
cd app
npm run typecheck
npm run test:unit      # 含 4 个 navigation 注册表 / 去重回归用例
npm run test:e2e       # 启动真实 Electron；日志里找 NAV_AUDIT / NAV_MODAL_SWAP
```

`npm run test:e2e` 启动后首先做 `NAV_AUDIT` 断言（在 `scripts/e2e-smoke.cjs`）：

- `nav.topnav` 恰好 1 个，5 个 key 为 `chart/factor/rotation/research/agent`，文案无重复，`aria-current="page"` 恰好 1 个且是「图表」；
- `.rail, .rail-btn` 数量为 0；`.tb-factor-shortcut` 为 0；`.overview-open-btn, .rs-link` 为 0；设置入口只有 1 个；
- `.wl-mini-tabs` 恰好 1 组、8 个 `data-panel` 值；`.dock-tabs` 恰好 1 组、3 个 `data-dock-tab` 值；
- 上下文深链仍在：6 张分类卡、8 张右栏因子卡；
- `NAV_MODAL_SWAP`：因子库弹层打开时按 `Ctrl+K`，搜索弹层出现且因子库弹层消失（同一时刻只开一个弹层）；
- `NAV_DEEP_LINK`：点右栏第一张因子卡进入因子实验室，弹层显示的 ID 就是该卡片的因子 ID（保留的上下文深链仍生效）；
- 后续既有的策略测试 / 数据流程改为用 `.dock-tab` 进入，并断言此时主导航仍是「图表」（底部面板属于图表工作区）。

## 本次复测结果（2026-12-22）

| 命令 | 结果 |
|---|---|
| `npm run typecheck` | 通过 |
| `npm run test:unit` | **19 passed**（原 15 + 新增 4 个 navigation 注册表 / 去重回归用例） |
| `npm run test:e2e` | **E2E_SUCCESS**，`ERRORS 0`；`NAV_AUDIT` 与 `NAV_MODAL_SWAP` 断言全部通过 |

`NAV_AUDIT` 实测：`primaryKeys=[chart,factor,rotation,research,agent]`、`primaryCurrent=[图表]`、`railCount=0`、
`leftSwitcherGroups=1 / 8`、`dockSwitcherGroups=1 / 3`、`toolbarFactorShortcuts=0`、`genericFactorLinks=0`、
`settingsTriggers=1`、`contextualFactorDoors={overviewGroups:6, sidebarCards:8}`。
`NAV_MODAL_SWAP` 实测：`{search:true, factor:false, current:"图表"}`；`NAV_DEEP_LINK` 实测卡片 ID 与弹层 ID 一致。
