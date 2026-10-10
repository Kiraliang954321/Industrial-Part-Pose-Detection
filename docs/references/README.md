# Industrial-Part-Pose-Detection · 调研论文与来源库

更新时间：2026-10-10。该目录整理自项目调研清单（4 篇论文、2 项专利、5 条行业或技术案例），**不将专利/商业案例冒充学术论文**。

## 目录结构

```text
docs/references/
├─ README.md                  # 人工阅读的文献索引
├─ sources.json               # 机器可读来源、下载状态、校验信息
├─ pdfs/                      # 本地保存，不进入 Git / GitHub
│  ├─ papers/
│  ├─ patents/
│  └─ industry-cases/
└─ fulltext/                  # 公开全文 XML 等，本地保存，不进入 Git / GitHub
```

## A. 学术论文（4 篇）

| ID | 题名 | 年份 | 本地资料 | 状态 |
| --- | --- | --- | --- | --- |
| P01 | 基于目标检测的片式极性元器件自动识别与动态抓取技术 | 2026 | `pdfs/papers/2026_Chip_Polar_Components_YOLOv8.pdf` | **PDF 已下载并验证（9 页）** |
| P02 | 基于 YOLOX-FA 的油泵组件目标朝向检测算法 | 2025 | — | **论文存在，全文未取得**；DOI 已核验 |
| P03 | Comparative Analysis of Oriented and Horizontal Bounding-Box Detectors for Multi-Class Industrial Screw Inspection with End-to-End Web Deployment | 2026 | — | **会议论文存在，公开 PDF 未找到** |
| P04 | Deep Learning-Based Localization and Orientation Estimation of Pedicle Screws in Spinal Fusion Surgery | 2024 | `fulltext/2024_Pedicle_Screw_YOLOv8_OBB.xml` | **开放获取全文 XML 已下载并验证**；出版社 PDF 自动下载被 Cookie/JS 页面拦截 |

论文详情：

- **P01**：邹宜桢等，《宇航计测技术》46(1):27–35，DOI `10.12060/j.issn.1000-7202.2026.01.06`。论文页：https://yhjcjs.spacejournal.cn/article/doi/10.12060/j.issn.1000-7202.2026.01.06；[公开 PDF](https://www.spacejournal.cn/hwyjggc/cn/article/pdf/preview/10.12060/j.issn.1000-7202.2026.01.06.pdf)。与本项目的正反面、OBB/Seg、动态跟踪实验直接相关。
- **P02**：常杰、王呈、杨桂锋，《控制工程》32(5):936 起，DOI `10.14107/j.cnki.kzgc.20220723`。可经 [DOI](https://doi.org/10.14107/j.cnki.kzgc.20220723) 或机构数据库查询；不得将摘要/引用当作已下载全文。
- **P03**：Juarto, B.; Lukman, S.，INFINITYS 2026:252–258，DOI `10.1109/INFINITYS69204.2026.11666279`。[IEEE](https://ieeexplore.ieee.org/document/11666279)。重点关联 Traditional/HBB 与 OBB、MVTec Screws、公平 benchmark。仅记录书目信息，未绕过版权访问限制。
- **P04**：Kim, K. H.; Koo, H.-W.; Lee, B.-J.，*Korean Journal of Neurotrauma* 20(2):90–100，DOI `10.13004/kjnt.2024.20.e17`。[PMC 免费全文](https://pmc.ncbi.nlm.nih.gov/articles/PMC11249586/)；[期刊 PDF](https://kjnt.org/Synapse/Data/PDFData/0203KJN/kjn-20-90.pdf)。已保存的 XML 来自 Europe PMC 的合法全文接口 `https://www.ebi.ac.uk/europepmc/webservices/rest/PMC11249586/fullTextXML`；许可 CC BY-NC 4.0。

## B. 专利（2 项）

| ID | 标题 | 本地 PDF | 检验 |
| --- | --- | --- | --- |
| PT01 | CN220019421U — 一种油泵端盖机器视觉检测装置 | `pdfs/patents/CN220019421U_Oil_Pump_End_Cover.pdf` | **8 页，正常 PDF** |
| PT02 | CN112548563A — 一种满球轴承自动组装设备 | `pdfs/patents/CN112548563A_Full_Ball_Bearing.pdf` | **18 页，正常 PDF** |

原始来源：[PT01](https://patentimages.storage.googleapis.com/42/1e/67/6e956ab75ce5f1/CN220019421U.pdf)、[PT02](https://patentimages.storage.googleapis.com/f9/83/53/ef4d7210a4bf0d/CN112548563A.pdf)。

两项均是**专利，不是同行评审论文**。特别适合论证工业需求和已有技术，不等同本项目实验效果。

## C. 行业案例 / 官方技术材料（5 项）

这些是网页案例/官方指南，不强行生成“论文 PDF”。

| ID | 来源 | 链接 | 获取状态 |
| --- | --- | --- | --- |
| C01 | Banner 增压器零部件装配线、垫片正反面 | http://c.gongkong.com/banner/a110125.html | 保留用户清单链接；当前未验证全文可访问 |
| C02 | 中国机器视觉网：高速自行车链条片筛选 | https://www.china-vision.org/cases-detail/231022.html | 保留用户清单链接；当前未验证全文可访问 |
| C03 | Keyence：识别齿轮正反、齿轮装配 | https://www.keyence.com.cn/products/sensor/vision-sensor/iv4/applications/ | 官方产品案例已核验 |
| C04 | Ultralytics：Assembly Verification and Error-Proofing with Computer Vision | https://www.ultralytics.com/blog/computer-vision-assembly-verification-error-proofing | 官方技术文章已核验 |
| C05 | 博图 AI：光伏接线盒无序上料、二次正反朝向判断 | https://www.gongkong.com/article/202605/Vision-Gripping | 案例网页已核验 |

这些资料主要用于**工业需求、竞品/工艺背景**，不应该作为模型准确率的独立学术证据；尤其供应商产品描述需要明确标注来源。

## 维护规则

1. `sources.json` 记录文献类别、来源链接、下载状态、文件大小、SHA256；仅 `verified_download` 或 `verified_fulltext_xml` 可宣称已落地。
2. 当来源只能查看摘要、要求机构访问或链接失效时，记录状态，不绕过付费墙，也不把 HTML 响应保存成 `.pdf`。
3. PDF、全文 XML 仅作本地研究备份，已经被 Git 忽略；未核实授权之前不向公开 GitHub 上传全文文件。
4. 使用论文中的数据时必须核对原文的实验条件、样本量和统计口径。不要把商业宣传、专利技术效果等同于本项目成绩。
