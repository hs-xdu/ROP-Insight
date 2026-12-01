# ROP-Insight P5-R3 结构化辅助分析报告集成实施计划

> 历史实施计划，以下内容保留形成计划时的状态。后续实施与验收见 [P5 实施记录](P5.md)。

状态：待批准。本轮在 e00338e 上进行只读核查，仅新增本计划。A、B、C、D 均需独立验收和人工确认，后一阶段才可启动。

规则依据：[P5-R 需求](P5_R_SPEC.md)、[最终签核](P5_R2_SIGNOFF.md)、[文字规范](P5_R2_TEXT_POLICY.md)、[正式规则表](P5_R2_RULES.json)、[接入准备](P5_R3_READINESS.md)、[P5 实现记录](P5.md)、[路线图](IMPLEMENTATION_ROADMAP.md)。实读规则为 schema 1、P5-R2-text-policy-v4、P5-R2-signoff-20261130。当前工作树规则原始字节 SHA-256 为 8033b43b98c926ef55b23f2f4271585e9de7eaebebce5bc669668a9e3103aa03。发布应规定 Git 归一后的字节或规范化 JSON 摘要，避免不同 checkout 的行尾差异。

## 1. 现有架构及可复用部分

|环节|已核实的入口|拟采用方式|
|---|---|---|
|分析捕获|[AnalysisRun、AnalysisOutput](../src/rop_insight/models/analysis_result.py) 持有同次结果及模块错误。[ExportSnapshot.capture](../src/rop_insight/services/result_exporter.py) 检查 image_id、终态及原图有效性，复制图像并深拷贝运行|沿用快照捕获|
|统一构建|[report_builder.py](../src/rop_insight/services/report_builder.py) 的 build_report 经 snapshot_result 调用 report_from_result。后者也接受已结束的 P4 schema 1，不打开所链接的文件。原来源摘要先于派生内容计算|仅在公共构建入口新增一次描述判定|
|描述对象|[feature_descriptions.py](../src/rop_insight/services/feature_descriptions.py) 目前为 VD、FD、最大局部密度变化提供 common-three-factual-1，尚无分档。[ReportDocument](../src/rop_insight/models/report.py) 持有不可变 JSON 字符串，data 返回独立副本|扩展现有描述模块，报告对象保持|
|预览与渲染|[main_window.py](../src/rop_insight/ui/main_window.py) 生成报告，[report_dialog.py](../src/rop_insight/ui/report_dialog.py) 用同一文档渲染两页签。[report_template.py](../src/rop_insight/services/report_template.py) 的 report_sections 被纯文字和 HTML 共用|复用 UI，简详只在选择和展开内容上不同|
|导出|[report_exporter.py](../src/rop_insight/services/report_exporter.py) 用同一 ReportDocument 写 JSON、简详 TXT、HTML、PDF，读回 JSON 并校验后原子发布。[pdf_report_layout.py](../src/rop_insight/services/pdf_report_layout.py) 共用章节，对“量化特征（固定11项）”标题直接绘制原数值表|保留数值表结构，描述放入共用段落。先验收版式，再决定是否修改布局|
|历史|[local_records.py](../src/rop_insight/services/local_records.py) 校验运行、图像、源哈希和文件。[record_history.py](../src/rop_insight/services/record_history.py) 读取已保存的 TXT/PDF，另存校验原 PDF 字节|沿用历史入口，不调用新版 builder，不重新生成历史正文|

目标数据流：当前图像终态快照或 P4 → 公共来源投影与原来源摘要 → 特征及评分投影 → 一次描述判定 → ReportDocument → 两类预览和各格式导出。规则读取出错按指标安全回退。报告构建异常沿用现有错误反馈，导出失败只清理本次暂存目录，任何派生步骤均不修改原分析。

## 2. 快照完整性审查

只读检查了本机历史真实 P4 导出 .runtime/p4-validation/real/rop-20261125T074124Z-317e718791ed4b2880a1ddf7cf7fd155/result.json 的结构。该记录的量化 prepare.py 摘要、full26 后验摘要均与阶段二口径登记相符。这两个锚点不能单独证明五项都能分档。

|对象|现有证据|缺失字段、核对方式与回退|
|---|---|---|
|十项常规量化特征|成功模块的 values.metrics 含 value、status、reason、unit、grid，feature_values 有原精度数值。P4 白名单保留这些字段|旧记录可缺字段。失败模块错误消息可能已被替换为脱敏通用说明，只能使用保留的状态、错误码和原因。缺少明细则说明原因未记录，不读取本地日志或工件补证|
|T1|feature_values.T1，模块成功且有限时可显示；builder 从定义补单位和 1024|没有独立 T1 status/reason 或本次 grid 字段。报告生成的 1024 标签不是计算证据。须确认冻结 Vessel、分段及原生计算的源码和协议|
|512 分支|geometry_512、逐指标网格、量化 source_hashes 和同次 Vessel 变换与来源|32×32 窗、步长 16、固定扫描序列、FD 盒尺度并非逐项字段。不能靠同名指标或网格证明。需把核准的提取代码摘要映射到这些固定参数，并核对同次 FOV 几何及契约。快照没有实际 FOV 掩膜或独立面积/有效标志，不能通过当前版本契约证明有效时按项回退|
|Vessel|真实样例有版本、权重、backend_sha256、protocol、packages、transform、bounds、native_mask_sha256、aligned_mask_sha256。经确认的冻结后端检查原生 1024 二值输出|真实样例无显式 native_size。是否可用绑定了确切版本和协议的成功输出作为尺寸证据，须在 A 确认。任何非空摘要不等于版本匹配，不重开原生工件|
|Ridge|同次 user_imported_ridge 来源、导入文件摘要、模块 Mask 关联和量化状态。导入器校验二值及尺寸|无单独轮廓有效性标记。要核实被冻结提取器的成功与该项有效状态是否证明最大分量有效，尤其有限零值不足以单独证明。无法证明的有效实心度照实展示但不分档。空 Ridge 不补零，尺寸和编码校验不证明医学标注质量|
|版本与计算配置|模块 adapter、model_version、weights_sha256、source_hashes，量化后端验证的原文件摘要、posterior_config_sha256、text_exclusion 和 Vessel 版本材料|规则 JSON 的 applicability 是文字列表，尚无机器可执行的允许摘要矩阵。portable 将绝对路径键改为不透明键。按同次核准角色、可移植键及确切摘要匹配，不依赖本机路径、版本名或任意摘要集合|
|评分和后验区间|score.status、reason、median、lower、upper、ci95_width、valid_segments、posterior_sha256，量化另有 posterior_config_sha256 和同次 metrics.S_median|没有独立区间状态/原因。当前 builder 将评分与区间合并验证。源端也可能整体拒绝部分结果，详见第 5 节|

A 阶段应先形成“指标 → 证据角色 → 核准冻结摘要或配置 → 快照提取字段 → 缺失/冲突回退码”矩阵。核对已签核计算口径与可证明的当前来源，不能据图像所属中心、医院名、文件名、指标值或 A6 推断。若无法证明一个指标的条件，可按项给出实值与定义。若需要新增关键来源字段，先确定现有 P4 契约的能力，再单独提请审批。没有 UI 开关或逐图人工确认。

## 3. 规则加载和完整精度

- 验证根级 schema_version、rule_version、signoff_id、threshold_encoding、banding、reference 及 metrics。逐项检查指标键唯一、共十一项，五项为 approved_statistical_rule 且 mode 为 banded 或 score_banded。其余六项为 approved_without_statistical_bands，阈值和参考 ID 均为 null。检查单位、网格、特殊状态和模板占位符。S_median 是正式批准的条件式分档，区别于历史候选。签核表中的 p5_r3_authorized:false 是归档的审批状态，接入授权来自人工批准，不转换为程序中的用户开关。
- 直接以 Decimal(原阈值字符串) 存储及比较，验证有限且 P25＜P75，追溯记录保留原字符串。当前源值是 int/float，拟用 Decimal(str(value)) 将未格式化的存储数值转换为可往返十进制表示。拒绝 bool、NaN、Infinity 和任意非源契约字符串，不用 Decimal(float) 引入 IEEE 尾数改变边界约定，也不从已显示的 12 位数反取。P4 浮点读入前若已丢失精度，不能从快照恢复更早的精度。低档 x＜P25，中档 P25≤x≤P75，高档 x＞P75；仅渲染采用当前 .12g。
- 建议把核准版本做成受控的随包规则资源，使用 importlib.resources。当前 setuptools 从 src 发现包，docs/ 不保证安装时存在。A 阶段批准后再加入最小 package-data 及发布一致性校验，运行时从唯一已核准版本加载，可缓存已校验的只读结果。不能从工作目录或研究输出选取规则，不引入可变配置或额外依赖。
- 全局资源缺失、结构损坏、摘要未知或签核不匹配时停止分档，报告仍可保留原数值、单位和实际原因。定义只能使用已核准的内置定义或既有 P5 描述。可信资源下，单项状态或计算证据不足只影响该项。缺规则或不匹配须记录可查原因，不泄露本机路径。
- **发布文本待核对**：S_median 的 templates.banded 在获签核的统计正文之后，还包含“与下列相应的评分正文并列，是否附加不依赖区间状态。”这句实施说明。建议人工确认发布副本中只保留前一句统计位置正文，说明留在开发文档。不能直接将编辑说明输出给用户，也不能静默改写签核 JSON。本轮只提出建议。

## 4. 描述模块与统一输出

扩展 feature_descriptions.py，保持少量纯函数：校验规则、匹配计算证据、判定状态与档位、组装固定文案。输入是构建器已校验的十一项特征、同一次来源和评分投影。判定顺序为已知失败、不可用、有效零专用、计算口径可证的已批准分档、数值回退。模块非成功的残留输出不能进入描述。未签核阈值或跨 Run 工件不参与。

- Ridge 实心度仅在有效对齐的 Ridge、有效最大分量轮廓及冻结 512 几何可证明时分档。空 Ridge 面积保持不可用。
- Ridge 外环有效零用专用句，正值用数值和定义，空 Ridge、无有效外环、计算失败按实际保存原因区分。B3 有效零用三度节点专用句，正值保留原单位与定义，均无统计档。
- T3、VD、Ridge 面积比例及最大径向位置只走数值描述，状态异常按实际原因。径向位置不映射临床 Zone。其余五项仅在批准及证据匹配时附档，区间等值入中档。

以现有 feature_descriptions 派生对象为入口，新增描述格式版本用于兼容早期 common-three-factual-1。建议顶层记录规则版本、签核 ID、规则资源摘要。每项记录 key、status、原 value、unit、grid、definition、reason、grade、reference_id、thresholds_used、evidence/result、fallback_reason、text。仅实际分档时写所用阈值原字符串与参考 ID，证据仅保留角色、版本/摘要和原因码。失败或口径缺失不从显示值猜测。原 features、source 保留。

report_sections 消费已冻结的 items。简要版选取摘要，详细版展开十一项数值、含义、统计位置和原因，同一指标用同一判定及对应措辞。每份报告的研究参考限制只提示一次。S_median 的统计位置紧邻评分章并避免重复。A6、SVM、评分分别展示，不做结果融合。所有格式只渲染 ReportDocument，PDF 的固定数值表标题及结构保留，文字置共享章节。HTML 保持转义和现有脱敏处理。

## 5. S_median 的独立状态和上游限制

保留现有 score 对象的必需字段，建议 B 阶段在派生投影中显式增加评分有效性、interval_status 和 interval_reason，渲染端按派生状态分别读取。若为兼容旧消费端必须保留 score.status 的旧语义，再使用独立派生字段表示新状态。评分有效性基于同次已验证来源、明确状态、有限的原中位数及其与 S_median 的关联。分档另验原质控、至少五条有效段、冻结 full26 配置和后验匹配。区间独立验证原两端有限有序、包含中位数及宽度一致。原因未记录时不猜测。

|评分|区间|输出及分档|
|---|---|---|
|有效|有效|保留原评分及 95% 后验区间，符合质控和计算口径才附档|
|有效|不可用|保留原评分，单列区间原因，仍按评分本身及口径判断档位。无虚构端点|
|不可用|不可用|保留原评分状态及原因，无档位|
|不可用|带有效端点或残留区间|按评分不可用处理，不由区间还原评分，不当作有效评分区间展示|

**无法由报告层恢复的证据。** [quantification.py](../src/rop_insight/inference/quantification.py) 的 validate_score 目前只允许有效评分与完整区间同时存在，或不可用且四项数值均空。[quantification_backend.py](../src/rop_insight/inference/quantification_backend.py) 在后验回放不一致时也可能整体终止。当前 build_report 又使用单一 valid_score 连带清空所有字段。最小 B 只能对“源快照已明确保留有效评分但区间不可用”实现报告独立处理，并以构造材料验收。对于上游拒绝、丢弃或不足以证明有效的结果，不可只靠 S_median 数字或端点反推。若要求当前计算流程真实产生并保留部分评分状态，须另行批准适配层及输出状态契约扩展，并审查 P4/P5 兼容，保持算法与原质控。

## 6. 兼容与执行阶段

保持 P4 schema 1、VALUE_FIELDS、source 规范化及 source_snapshot_sha256，派生信息不写回 P4。相同来源的实时和 P4 构建结果之来源哈希与原版本一致。P5 优先保持 report_schema_version=1 及既有必需字段，通过新 template_version、rule_version 及可选派生字段区分。旧格式渲染沿用其字段，不重新判定已保存报告。若旧消费端要求不同的评分字段语义，再由 B/C 提交版本或别名方案审核。P7 仅装载、校验和原样另存旧文件，新规则只作用于新生成报告。

|阶段|拟改文件及实施范围|本阶段验收与门槛|
|---|---|---|
|A 文字描述模块|feature_descriptions.py，必要时新增包内受控规则资源及 pyproject.toml package-data。新增 tests/test_feature_descriptions.py 或纳入 tests/test_reports.py。先完成规则证据矩阵与文本勘误审核|11 项定义、5 项签核分档、6 项不分档、精度、零、缺失、失败以及规则与来源不可信回退通过。人工审 A 后方可进 B|
|B 报告构建和预览|report_builder.py、report_template.py、tests/test_reports.py。保持 ReportDocument、现有 GUI 对话框，与统一来源投影及评分独立状态衔接|四种评分/区间状态及简详一致通过。入口同源哈希和快照隔离通过。真实快照不能证明的字段明确列出。人工审 B 后方可进 C|
|C 导出和历史兼容|优先 tests/test_reports.py、tests/test_history_restore.py 与测试夹具。实际发现分页问题时再改 pdf_report_layout.py。现有写出/清单确有缺口才改 report_exporter.py。历史与 P4 默认复用|PDF、JSON、HTML、TXT 同源，中文可搜索、长原因不丢失、失败原子性、旧件哈希与另存字节一致、新旧读取通过。人工审 C 后方可进 D|
|D 端到端与验收|复用已有授权的真实 P4 JSON 以及已保存的失败案例。仅确有必要时新增验证工具。交付后补 docs/P5.md、路线图及验收记录，按 AGENTS.md 完整回归并提交获准的实施|逐项复核原值、口径证据、档位/回退、PDF 版式及历史兼容。附产物哈希及人工视觉检查，完成后等待最终验收|

## 7. 测试设计

|用例|材料与验收结果|
|---|---|
|五项签核阈值与精度|合成纯函数用例，各项 P25/P75 下侧、等值、上侧，共至少 30 组边界，含区间内值。等值进中档。另测 float 往返和舍入显示相同但跨边界的两个原值|
|十一项内容对应，六项无分档|合成逐项值与签核文案/定义/单位比对，用极小、极大哨兵数确认没有阈值串用，研究限制提示每份一次|
|外环和 B3|合成外环有效零、正、不可用及失败，B3 有效零和正值分别检查专用句、无档和原始状态。笼统原因保持笼统，不推断空环|
|Ridge|合成空 Ridge、无效轮廓、有效实心度但缺轮廓证明。不可用不显示 0，数值有效而口径不充分时显示实值而无档|
|S_median 四种组合|合成四状态及 4/5 段、后验摘要不符、S_median 与 median 冲突、空/非有限/反序端点和宽度冲突。仅区间无效仍显示合法评分。分别测口径通过有档和缺证据无档|
|口径与版本|合成缺失/冲突来源摘要、错误单位、网格或掩膜角色。缺规则、未知版本/签核、重复键、非字符串/损坏阈值、非法占位符、发布副本不一致必须安全回退|
|报告形式和失败隔离|合成快照，Qt 简详预览、TXT、HTML、PDF 中文提取和 JSON 读回。确认统计判定一次并在多格式一致复用。已有文件写失败、重试、同名、防转义和换图隔离测试仍有效|
|历史兼容|临时资料库装载新旧报告，验证 TXT/PDF/JSON/清单哈希、历史重开不调用 builder、另存 PDF 原字节、失败不改历史文件|
|真实应用快照|使用已授权的真实 P4 JSON 与历史部分失败结果的副本离线生成报告，逐项比对哪些确实匹配、哪些有意回退。用本机字体检查中文、分页、数值与原来源哈希。真实部分评分缺失组合无现成材料则由合成补测并说明。无需重跑模型|

各阶段先跑相关测试，D 跑完整回归。真实案例验证工程行为和展示，不据此引申临床有效性。

## 8. 待确认事项

1. 批准 A 的文件范围、版本化规则资源和计算证据矩阵。尤其确认无独立轮廓、FOV、T1 网格字段时，哪些确切冻结版本和模块契约可作为凭据。无凭据始终按项回退。
2. 批准 S_median 发布正文排除编辑说明，并明确本期仅做报告兼容还是另行批准上游部分评分状态。后一项超出现有报告层计划。
3. 确认规则/模板版本与兼容派生字段。若将来不得不扩展 P4 或更改既有字段含义，先审新方案，不回写旧 JSON。
4. 本轮到此停止，等待明确批准 P5-R3-A；规则文件、程序、配置、模型、数据库、历史报告和 Git 提交都保持原状态。
