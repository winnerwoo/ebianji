# court_rules — 法院规则模板库

ebianji 的核心资产之一：把各地法院对证据材料提交的实际要求结构化为机器可读模板，
`ebianji build config.json --court jingyang` 即可按该法院要求自动配置页码格式。

## 目录结构

- `default.json` — **通用基线**（全国法院默认值，依据全部为最高法层级规范 + 法院官网发布的书记员实务文章）
- `jingyang.json` — 泾阳县人民法院（页码编下方右侧/每组重编/文本式目录/300DPI）
- `xiaoyi.json` — 孝义市人民法院（网上立案先加页码/横页翻转轴规则）
- `junan.json` — 莒南县人民法院（一律 A4）
- `foshan.json` — 佛山市中级人民法院（证据目录须写明全部证据/份数配套）
- `zhenhai.json` — 宁波市镇海区人民法院（漏页 7-1/7-2 表示法+备考表注明）
- `fuxian.json` — 陕西富县人民法院（双面材料两面都编页码）
- `kuancheng.json` — 河北宽城县人民法院（目录页号只填每组起始页/不得重号空号漏编）

未单列模板的法院**继承 `default.json`**。

## 模板 schema

| 字段 | 说明 | 对 ebianji 的作用 |
|---|---|---|
| `numbering.mode` | `group` 每组证据重编 / `continuous` 整册连续 | 页码引擎模式 |
| `numbering.position` | `bottom-right` / `top-right` 等 | 盖章位置 |
| `numbering.format` | 页码文本格式（`{page}`/`{total}` 占位符） | 页码文本 |
| `catalog.required/style` | 目录要求；`text` 为文本式（OCR 友好） | 是否生成目录 |
| `scanning.*` | 纸张/DPI/单组合并/横页翻转轴 | 构建时提示用户 |
| `supplement.insert_label` | "页码-N"插入补号格式 | 补号页标签 |
| `seal.required` | 该法院是否要求骑缝章 | 骑缝章默认开关 |
| `volume.max_pages` | 每册最大页数 | 自动分册 |
| `extra_requirements` | 无法程序化的补充要求 | 构建时打印提醒 |
| `disclaimer` | 免责声明文本 | 目录页输出 |

## 置信等级（confidence）

| 等级 | 含义 |
|---|---|
| `official` | 法院官网原文（附来源链接） |
| `phone` | 12368 / 立案庭电话确认 |
| `user` | 用户报告，未经官网核实 |

**只有 `official` 的模板才进入公开库。** 每条模板必须带 `source_url` 与 `verified_at`。

## 贡献模板

你所在法院的要求与默认不同？按上述 schema 提交 JSON（附来源链接），核实入库后赠一年订阅。
联系方式见仓库主页。

## 免责

法院要求存在时效性与个案差异，模板仅供参考，**提交材料前务必与受理法院确认当次要求**。
