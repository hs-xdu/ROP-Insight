# ROP-Insight

Python 3.12 + PyQt6 的 Windows 本地 ROP 眼底图像分析研究原型。公开的 v0.2.0 标签保留此前的源码研究预发布，main 包含后续的工作台、报告及病例档案改进。

- 单张眼底原图支持 JPG、JPEG、JFIF、PNG、BMP、单页 TIFF 和静态 WebP。Ridge 掩膜由用户导入对应的二值 PNG；VascX 提供血管分割。
- 展示 A6 四分类、十项结构指标、连续评分及 95% 后验区间和独立的冻结 RBF-SVM 结果。五项已签核的报告指标在计算口径匹配时可显示研究参考位置。
- 提供简要和详细报告、病例归档与历史复核，以及 PDF、TXT、HTML、JSON 单文件导出。新版量化表和综合描述已用于 Qt、TXT、HTML，PDF 沿用已验证的既有正文与版式。

自动 Ridge 尚未接入。现有验收范围为本机工程验证；临床有效性和完整安装包部署尚未验证。

## 在已配置的本机启动

```powershell
cd "E:\8 大论文\ROP_System"
.\run-platform.ps1
```

1. 可先点击“病例与资料库”，选择本地资料文件夹并创建/选择匿名病例；不选病例也能临时分析。
2. 导入原图和对应的二值 Ridge PNG，点击“开始分析”。
3. 完成后可保存分析记录，或在报告预览点击“保存到病例档案”。临时分析经确认可绑定一次；外部导出只写所选文件。
4. 从病例选择器进入“查看档案”，也可在“历史分析记录”搜索编号。查看历史结果和原报告时不会重新推理。

## 从 GitHub 下载后运行

GitHub 提供源码。完整分析依赖单独配置的模型权重、推理环境和本机配置；患者图像和病例库由本地管理。

先创建 GUI 环境并安装项目：

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip install --no-deps -e .
```

仅检查图像查看界面可运行 `.\run.ps1`。完整分析还需按 [运行手册](docs/RUNBOOK.md) 配置模型、独立推理环境及 `configs/p3b.local.json`，随后运行 `.\run-platform.ps1`。其他单模块启动脚本仍保留用于验证和排错。

## 使用与开发资料

- [运行手册](docs/RUNBOOK.md)：配置、自检、复现和故障排查。
- [P6 使用与验收](docs/P6_SIMPLE_VALIDATION.md)、[P7 使用与验收](docs/P7_SIMPLE_VALIDATION.md)：病例保存、历史查询和恢复。
- [当前精简设计](docs/P6_P7_SIMPLIFIED.md)、[技术方案](docs/TECHNICAL_PLAN.md)、[开发路线图](docs/IMPLEMENTATION_ROADMAP.md)。
- [v0.2.0 更新说明](docs/releases/v0.2.0.md)、[存档与清理记录](docs/releases/ARCHIVE_20261126.md)。
- [P5-R2 签核](docs/P5_R2_SIGNOFF.md)、[报告实现及验收](docs/P5.md)、[P5-R3 历史接入计划](docs/P5_R3_IMPLEMENTATION_PLAN.md)、[病例档案历史改进计划](docs/P5_P6_ARCHIVE_AND_REPORT_IMPROVEMENT_PLAN.md)。
- [论文材料索引](docs/THESIS_MATERIALS.md)、[历史文档档案](docs/archive/README.md)。历史资料保留开发证据，不作为当前操作指南。

## 测试

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
```

测试使用临时目录和合成图像。GPU、权重和原实验依赖通过各模块独立环境配置；不因下载新版本而自动安装或改写原实验环境。开发遵循 AGENTS.md，每段改动保留测试及 Git commit。

最近一次完整 Windows 原生 Qt 回归为 270 项，见 [P5 验证记录](docs/P5.md)。

历史阶段证据集中在 [开发档案](docs/archive/README.md)，本次清理记录见 [发布整理记录](docs/releases/ARCHIVE_20261126.md)。
