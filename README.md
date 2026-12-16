# Court-evidence-booklet · 证据册家

**中文证据册工具**（内部名/命令名 ebianji）：按国内法院规则自动编页码、生成文本式证据目录、程序化骑缝章、SHA-256 保管链清单。全程本地运行，零网络请求。

[![Release](https://img.shields.io/badge/release-v0.1.0-blue)](../../releases) [![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE) ![platform](https://img.shields.io/badge/platform-Windows-lightgrey)

[English](README_EN.md) | 简体中文

## 为什么做这个

给证据 PDF 编页码这件事,规则比想象中拧巴:

- 司法解释只要求"分类编号 + 证据目录"(《民诉证据规定》第 19 条),**页码编在哪、怎么编,各法院自行补充**
- 有法院要求**页面下方右侧、每组证据内重编**;实务文章却建议"避开右下角"——因为法院立卷归档(法〔2013〕283 号)要**重新编一遍**,正面右上角、每卷 ≤200 页、每册从 1 重编
- 补充证据要用"**页码-1**"式插入补号(政法机关电子卷宗技术规范)
- 防拆换靠**骑缝章**——印章切缝逐页留弧,拼合复原;纯电子提交时这一步常常直接缺失

这些手工活没有顺手的工具,所以写了这个。

## 功能

| 功能 | 说明 | 规则依据 |
|---|---|---|
| 双模式页码 | `group`: 每组证据内重编、右下角;`continuous`: 整册连续、右上角 | 泾阳法院立案要求 / 法〔2013〕283 号 |
| 文本式证据目录 | 纯文本层,非表格图片,OCR 可识别 | 民诉证据规定第 19 条 + 法院 OCR 要求 |
| "页码-1"补号 | `files[].label: "2-1"` | 政法机关案件电子卷宗技术规范 |
| 程序化骑缝章 | 印章 N 等分切片,每页右缘贴条,拼合复原 | 国内防篡改实务 |
| SHA-256 保管链 | 每份证据的哈希、页码、所属组,一张 CSV | 证据完整性自证 |
| 自动分册 | 超 200 页按组边界分册,每册从 1 重编 | 法〔2013〕283 号"每卷≤200 页" |
| ink 冲突缩放留白 | 内容顶到页边的页自动缩放留白,盖章永不压字(`--auto-fit`) | — |

**全程零网络请求**:不上传任何证据到任何服务器;哈希清单随时可复核输出与源文件是否一致。

## 效果

证据目录(文本式,含免责声明):

![证据目录](docs/catalog.png)

程序化骑缝章:每页右缘一条切片,拼合复原完整印章,抽换任何一页拼图即断:

![骑缝章拼合复原](docs/seal-reassembly.png)

ink 缩放留白(左:内容顶到页边会压字;右:自动缩放后盖章区干净):

![inkfit before after](docs/inkfit-before-after.png)

## 快速开始

**方式一:下载 exe**(无需 Python)

从 [Releases](../../releases) 下载 `ebianji.exe`,然后:

```
ebianji demo mydemo                                  # 生成演示项目
ebianji check mydemo/config.json                     # 校验
ebianji build mydemo/config.json -o mydemo/证据册 --auto-fit
```

**方式二:Python**

```
pip install pymupdf pillow
python ebianji.py demo mydemo
```

## 工作流

1. `init` 初始化项目目录,把证据 PDF 放进 `evidence/`
2. 编辑 `config.json`:分组、每组证明对象、可选页码 label 覆盖
3. `check` 校验 → `build` 输出 `证据册.pdf` + `证据册_manifest.csv`

config 核心字段:

```jsonc
{
  "mode": "group",              // group=每组重编右下角 / continuous=整册连续右上角
  "format": "第{page}页/共{total}页",
  "max_volume_pages": 200,      // 超限按组边界自动分册
  "seal": { "enabled": true, "top_text": "证据骑缝章", "bottom_text": "SHA256可验封" },
  "groups": [{
    "name": "购销合同", "source": "当事人提供", "purpose": "证明合同关系",
    "files": [
      { "path": "evidence/购销合同.pdf" },
      { "path": "evidence/补插页.pdf", "label": "2-1" }   // 页码-1 补号
    ]
  }]
}
```

## 技术说明

- 旋转页(横版扫描件)坐标陷阱:pymupdf 在 `/Rotate` 页上 `insert_image` 不自动补偿旋转,章会画到错误位置——已内置 `derotation_matrix` 修复并经像素级验证
- ink 检测:有文字层用文本块+图像+矢量并集;**扫描件用像素级分析**——法律取证最常见的恰是扫描件
- 骑缝章切片算法、确定性输出思路参考了 [amagi-binder](https://github.com/amagilabs/amagi-binder)(MIT)

## 已知限制(如实)

- 旋转页上页码文字随页转 90°,位置正确可读但方向横置
- 仲裁机构规则未核实;各地法院要求不统一,提交前以**受理法院**具体要求为准(工具每册输出都带此免责声明)
- 欢迎提 issue 告知你所在法院的页码要求,差异会做成内置模板

## License

MIT
