# 视觉规范 ·「J · 岸雾暖光」

> 所有值取自 frontend/src/main.tsx（ConfigProvider token）、frontend/src/index.css、frontend/src/components/AppLayout.tsx。
> 读不到的值标「待确认」，不许自行编造。

## 1. 主题定位
冷青灰蓝（#2f6474）承担全部操作与信息层级，只留一个暖色陶土橙（#c96f4a）做提醒；页面底 #e9eef0 铺两团极淡的冷/暖光晕，卡片纯白发丝边、投影极轻。整体是安静克制的内部管理工具，不做装饰性渐变与玻璃拟态。

## 2. 色板（全部 hex）

| 角色 | 值 | 来源 |
|---|---|---|
| 主色 / 链接 / 信息 | `#2f6474` | main.tsx colorPrimary、colorInfo、colorLink |
| 主色深阶 | `#23505d` | index.css `--j-teal-deep` |
| 菜单选中底 | `#e9f1f3` | Menu.itemSelectedBg |
| 悬停底 / 表头底 | `#f2f6f7` | Menu.itemHoverBg、Table.headerBg、`--j-soft` |
| 表格行悬停 | `#f6fafb` | Table.rowHoverBg |
| 分段控件轨道 | `#eef3f4` | Segmented.trackBg |
| 暖色（提醒） | `#c96f4a` | colorWarning、`--j-warm` |
| 成功 | `#1f7a5c` | colorSuccess、`--j-ok` |
| 错误 | `#b93c2f` | colorError |
| 正文 | `#16262e` | colorText、`--j-ink` |
| 次要文字 | `#4e636d` | colorTextSecondary、`--j-sub` |
| 三级文字 | `#6f838c` | colorTextTertiary |
| 边框 | `#d3dde0` | colorBorder、`--j-line` |
| 次级边框 / 分隔线 | `#e4ecee` | colorBorderSecondary、卡片头下边 |
| 页面底 | `#e9eef0` | colorBgLayout、`--j-page` |
| 卡片 / 顶栏 / 侧栏 | `#ffffff` | colorBgContainer |
| 停用文字 | `#8c8c8c` | 停用器材/售卖项目金额文字 |

语义状态色（订单状态，定义于 pages/OrderDetail.tsx `STATUS_META`，使用 AntD 预设色名）：

| 状态 | 预设名 | 实际渲染色 |
|---|---|---|
| 预订 | green | `#1f7a5c`（由 colorSuccess 派生） |
| 进行中 | orange | `#c96f4a`（由 colorWarning 派生） |
| 已完成 | blue | 文字 `#0958d9`（blue-7）、底色 `#e6f4ff`（blue-1）、边框 `#91caff`（blue-3）；AntD 预设 `blue` 标签，不跟随主题色 |
| 已取消 | default | 文字 `#16262e`（colorText）、边框 `#d3dde0`（colorBorder）、底色 colorFillQuaternary（半透明黑叠白底，视觉约 `#f5f5f5`），走主题 token |
| 爽约 | red | `#b93c2f`（由 colorError 派生） |

> 状态标签用的是 AntD 预设色（绿/橙/蓝/红），与品牌主色 `#2f6474` 不是同一体系，属既有现状，暂不调整。

## 3. 字体

- 字体族：`"PingFang SC", "Microsoft YaHei", "Hiragino Sans GB", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif`
- 基准字号：14px（token fontSize）
- 字号阶梯：卡片标题 15px；页面/侧栏标题 16px（fontWeight 700，letter-spacing .02em）；统计数字 26px；统计标题 12px；底部 Tab 文字 12px、图标 19px
- 字重：正文 500，表单标签 600，卡片标题与表格表头 700，按钮与 Tag 600
- 行高：1.5715（AntD 默认，未自定义；14px 字号对应约 22px，代码中无任何 line-height 声明）
- 数字统一 `font-variant-numeric: tabular-nums`（表格、统计、Descriptions）

## 4. 间距与形状

- 圆角：12px（card/modal/表格容器）、8px（菜单项、小按钮）、圆形（返回按钮）
- 阴影：卡片 `0 6px 16px rgba(47,100,116,.05)`；主按钮 `0 3px 10px rgba(47,100,116,.18)`；悬浮返回按钮 `0 2px 8px rgba(0,0,0,.15)`
- 分隔线：顶栏下边与侧栏右边 `#d3dde0`，卡片头下边 `#e4ecee`
- 布局尺寸：桌面侧栏 200（AntD 默认），侧栏标题块高 56、外边距 12；顶栏高 64；桌面内容区 margin 16；手机版卡片内边距 16
- 间距阶梯：沿用 AntD 默认 4 / 8 / 12 / 16 / 24，不自建间距阶梯

## 5. 组件规范

**表格**
- 表头全局强制居中：`.ant-table-thead > tr > th { text-align: center !important }`，带排序时 `.ant-table-column-sorters` 同步 justify-content: center
- 列宽固定：业务表格用 `tableLayout="fixed"` 并显式给列宽（如客户列表 88px / 110px）
- 窄屏（≤576px）压缩单元格内边距至 `8px 2px`
- `.sale-items-table`、`.type-table`、`.backup-table`、`.groups-table` 强制 `white-space: nowrap`
- 单元格默认允许换行（手机版 `word-break: break-word`），仅上述类名例外

**Descriptions（订单详情）**
- `order-detail-info` 使用 `table-layout: fixed`，标签列宽 74px，单元格 padding 4px，内容水平居中，左右列宽对称
- 唯一例外：备注字段 span=2 独占末行，内容左对齐（Item 级 contentStyle 覆盖），标签仍居中

**Modal / Popover**
- 筛选类气泡 `placement="bottom"` 居中对齐，必须加 `maxWidth: 'calc(100vw - 16px)'` 兜底，保证 320px 不越界
- 桌面快捷创建订单 Popover：width 720，maxWidth `calc(100vw - 280px)`，maxHeight `calc(100vh - 160px)`

**按钮**
- 页面级返回统一用 `FloatingBackButton`：`position: fixed`、top 70、left 208（桌面 lg）/ 4（其余）、30×30 白底圆形，不占文档流

**状态点与色块**
- 状态点颜色与状态 Tag 同源（预订绿 / 进行中橙 / 已完成蓝 / 取消灰 / 爽约红）
- 器材目录、售卖项目：启用为正常文字色，停用为 `#8c8c8c`

## 6. 双布局规则

唯一判断来源：`frontend/src/layoutMode.tsx` 的 `useLayoutMode()`（由 body 的 `layout-mobile` / `layout-desktop` 类名承载）。

| 维度 | 桌面版 | 手机版 |
|---|---|---|
| 导航 | 左侧 200 固定侧栏 | 底部 4 项 TabBar + 中央凸起创建入口 |
| 内容外边距 | margin 16 | 卡片内边距 16，内容区不可横向滚动 |
| 表格 | 尽量单行、固定列宽 | 允许换行，窄屏压缩内边距 |
| 订单详情人数 | 一行「X位成人，X位儿童」 | 分两行显示 |
| 船只用量船型选择 | 每行 2 个 + 左侧色块 | 每行 4 个，颜色上文字 |
| 快捷创建订单 | 侧栏「创建订单」气泡（720 宽） | 底部中央按钮进入独立页 |

## 7. 禁止事项

- 不新增 UI 库，不引入 Tailwind、CSS-in-JS 新方案
- 不在组件里写死颜色（新增代码必须走 token 或 index.css 变量）
- 不改变现有页面布局结构，不移动原有字段或列的位置
- 不用 `window.innerWidth` 等直接判断布局，一律走 `useLayoutMode()`
- 不用装饰性渐变色块、圆角超过 12px 的容器、重投影
