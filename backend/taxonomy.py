"""章法 · 七维文学描写标签本体（v2.0.0，随应用 v1.6.0 发布）。

本模块是唯一受控词表：维、轴、标签（稳定 code / 显示名 / 父级 / 定义 /
包含与排除规则 / 启停 / 版本）均为数据。词条关联由 ``taxonomy_annotations``
预先逐词审定，运行时只查标注，不按关键词派生、不设“扩展／兜底”桶。

七个词条维度：词性、描写对象、客观领域、领域细分、意象功能、美学基调、
数值极性。短语结构 / 语境候选是报告层的另两项辅助分析，不属于七维。
"""

from __future__ import annotations

import copy
from typing import Any

TAXONOMY_VERSION = "2.0.0"
REVIEW_BATCH = "v16-review-2026-12-23"
REVIEW_METHOD = "v1.6 本体迁移初标：旧分类仅作检索线索，规则派生与显式覆写并用；medium 置信条目尚待逐词人工终审"
ANNOTATION_STATUSES = ("reviewed", "context_dependent", "not_applicable", "unrated")

# ---------------------------------------------------------------------------
# 受控标签。每行：(code, label, axis, parentId, definition, includes, excludes)
# ---------------------------------------------------------------------------

_RAW: dict[str, tuple[tuple[str, str, str, str | None, str, str, str], ...]] = {
    "pos": (
        ("pos_entity", "实体词", "base", None, "承载具体或抽象概念的词；人物、物品、地点、抽象名词均属此类。", "名词、专名、数量名短语", "动作、性质、纯关系词"),
        ("pos_action", "行为词", "base", None, "表达物理位移、生理动作、心理活动或状态变化的词。", "动词、变化动词、动作化状态", "表性质且不能带宾语的纯形容词"),
        ("pos_modifier", "修饰词", "base", None, "限定实体特征或行为方式、程度、频率的词。", "形容词、副词、限定语", "可作主干谓语的实义动词"),
        ("pos_relation", "指代与关系词", "base", None, "替代实体或建立逻辑、时空、语气连接的词。", "代词、介词、连词、助词、语气词", "具体人物、景物、动作"),
        ("noun", "名词", "subtype", "pos_entity", "表示人物、事物、地点或抽象概念，可作主语或宾语。", "普通名词、抽象名词", "代词、动词、形容词"),
        ("pronoun", "代词", "subtype", "pos_relation", "替代人物、事物或情境的指代词，须有可核对的先行语境。", "人称代词、指示代词、疑问代词、反身代词", "有独立词汇义的普通名词"),
        ("numeral", "数词", "subtype", "pos_entity", "表达数目、序数或概数的词。", "基数、序数、概数", "计量单位量词"),
        ("quantifier", "量词", "subtype", "pos_modifier", "与数词、指示词搭配表示计量单位的词。", "名量词、动量词", "普通名词"),
        ("verb", "动词", "subtype", "pos_action", "表示动作、心理活动、存在或变化的词。", "及物、不及物、趋向、心理动词", "纯性质形容词"),
        ("adjective", "形容词", "subtype", "pos_modifier", "表示性质、状态、外观或评价的修饰性词。", "性质形容词、状态形容词", "表动作的实义动词"),
        ("adverb", "副词", "subtype", "pos_modifier", "修饰动词、形容词或整句，表示程度、方式、时间、频率等。", "程度、方式、时间、范围、情态副词", "修饰名词的定语"),
        ("preposition", "介词（含方位词）", "subtype", "pos_relation", "引介处所、时间、方向、对象或工具的名词性成分。", "介词、方位词、介词框式结构成分", "充当谓语的动词"),
        ("conjunction", "连词", "subtype", "pos_relation", "连接词、短语、分句并表达并列、转折、因果、条件等逻辑关系。", "并列、转折、因果、条件连词", "可单独作状语的副词"),
        ("auxiliary", "助词", "subtype", "pos_relation", "附着于实词或短语表示结构、时态、动态或比况。", "结构助词、动态助词、比况助词", "独立充当谓语的实词"),
        ("particle", "语气词", "subtype", "pos_relation", "句末或句中表达陈述、疑问、祈使、感叹等语气的词。", "句末语气词、句中停顿语气词", "独立感叹词"),
        ("interjection", "叹词", "subtype", "pos_relation", "独立于句法结构、直接表达情绪或呼唤的感叹词。", "情绪、呼唤、应答叹词", "句末语气助词"),
        ("onomatopoeia", "拟声词", "subtype", "pos_modifier", "模拟声音的听觉描写词，可作修饰或独立成句。", "拟声、拟态声音词", "普通动作动词"),
        ("idiom", "成语／熟语", "subtype", "pos_entity", "结构定型、意义整体化的固定短语，可跨多种表达功能。", "四字成语、固定熟语", "临时自由搭配"),
        ("state_adjective", "状态词", "subtype", "pos_modifier", "描述具体状态而非单纯性质，常作状态补语或谓语。", "ABB 式、状态描写", "及物行为动词"),
        ("hedge", "模糊限制词", "function", None, "降低断言绝对性、表达不确定或近似的词。", "大概、某种程度、也许、似乎之类功能表达", "确定性强化或客观事实唯一描述"),
        ("intensifier", "强化程度词", "function", None, "放大情感、动作、性质或力度的词。", "极其、格外、彻骨之类程度表达", "仅表客观频率而无强化效果"),
        ("epistemic_modal", "情态判断词", "function", None, "表达可能性、必要性、义务或主观推测的词。", "必须、应该、未必、难道之类判断表达", "纯粹客观陈述"),
        ("negation", "否定表达", "function", None, "否定命题、动作或性质，构成极性反转的句法基础。", "不、没、未、别、无", "不含否定语义的肯定词"),
        ("register_formal", "书面正式", "register", None, "用于正式书面语、公文、典籍性叙述的语体色彩。", "典雅书面词、古雅成语", "日常口头俚语"),
        ("register_colloquial", "日常口语", "register", None, "用于日常交谈，自然、口语化的表达。", "口语句式、日常称呼、口头短语", "正式公文或纯古语"),
        ("register_slang", "小众俚语", "register", None, "网络、行业或次文化社群里流通的俚俗表达。", "网络热词、次文化用语", "规范书面语或人人皆知的中性词"),
        ("register_archaic", "古语", "register", None, "沿用古代汉语、文言或旧时称名的表达。", "文言虚词、古旧称谓", "仅因题材料古而本身仍现代通用的词"),
    ),
    "descriptionObjects": (
        ("person", "人物／主体", "base", None, "描写人物的外貌、神态、肢体、心理、声音特质或主体状态。", "人物及其身体、情感、神态、行动", "纯无人的自然或抽象概念"),
        ("environment", "客体／环境", "base", None, "描写自然景观、人造物、天气、光影、空间方位或感官环境。", "景物、器物、建筑、环境", "纯人物内心或抽象关系"),
        ("abstract", "抽象／概念", "base", None, "指向时间、命运、情感状态、哲学思辨、社会规则等非实体。", "抽象观念、关系、时间、价值", "具体物体或人物身体"),
        ("visual", "视觉意象", "sensory", None, "通过形状、颜色、光影、距离或可见动作被感知。", "外貌、形体、光线、颜色、可见场景", "无可见属性的纯嗅觉或纯心理印象"),
        ("auditory", "听觉意象", "sensory", None, "通过音色、音量、节奏、语言声或寂静被感知。", "声音、声响、叫喊、寂静", "无声的视觉描写"),
        ("tactile", "触觉／体感意象", "sensory", None, "通过温度、湿度、质地、痛觉、重量或身体内感被感知。", "冷热、软硬、疼痛、呼吸、压迫", "纯颜色或纯逻辑概念"),
        ("olfactory_gustatory", "嗅觉／味觉意象", "sensory", None, "通过气味、味道、腐败、清新等化学感官被感知。", "香气、腥臭、饮食滋味", "纯视觉形状"),
        ("kinaesthetic", "动觉／空间感意象", "sensory", None, "通过运动、速度、平衡、重力或空间的紧张关系被感知。", "移动、悬坠、旋转、扩散", "静止的纯颜色词"),
    ),
    "domains": (
        ("nature", "自然与物质", "top", None, "物理世界、生态环境、地理地貌、动植物、物质材料与物质造物。", "自然、天文、地理、生物、建筑器物等物质属性", "纯制度、心理或超自然设定"),
        ("society", "社会与人文", "top", None, "人类活动、政治权力、经济商业、文化习俗、历史事件与社会制度。", "政治、经济、军事、法律、教育、文艺、市井", "纯自然物质或纯主观梦境"),
        ("mind", "精神与意识", "top", None, "宗教信仰、哲学思想、情感体验、伦理价值、梦境幻觉等主观世界。", "情感、认知、意志、宗教、哲学", "纯社会制度或物理材质"),
        ("supernatural", "超自然与虚构", "top", None, "魔法体系、神话传说、神魔精怪、科幻设定与异界规则。", "魔法、神话、幽灵、异界、超能力", "可由常识解释的现实事件"),
        ("time_historic", "历史时代", "time", None, "指向古代、近世、旧时代或带有历史层积感的时间属性。", "历史器物、古旧建筑、旧制度遗迹", "不涉及时代指向的普通物件"),
        ("time_seasonal", "季节更替", "time", None, "与春夏秋冬、节气或季节变化相连的时间属性。", "花期、雪、秋风、物候", "与季节无涉的永久属性"),
        ("time_diurnal", "昼夜交替", "time", None, "与晨昏、昼夜、光线时段相连的时间属性。", "破晓、暮色、夜、夕阳", "不分昼夜的抽象性质"),
        ("time_ephemeral", "瞬时", "time", None, "强调转瞬即逝、片刻或刹那的时间属性。", "瞬息、乍现、一瞬", "永恒、恒常"),
        ("time_eternal", "永恒", "time", None, "强调恒久、不朽、轮回往复或超越有限时间。", "永恒、永世、轮回、不变", "一次性的短时事件"),
        ("space_macro", "宏观地理", "space", None, "面向山海、原野、天际或远距离的宏观空间。", "远景、辽阔地貌、天地", "密闭的近身小空间"),
        ("space_interior", "微观室内", "space", None, "室内、舱室、器物内部等近身有限空间。", "房间、楼内、器内", "野外或人群广场"),
        ("space_public", "公共空间", "space", None, "街市、广场、营地、厅堂等人群共享空间。", "街头、集市、厅堂", "私卧室或内心空间"),
        ("space_private", "私密空间", "space", None, "卧室、内室、衣襟之内等私密或遮蔽空间。", "闺阁、床笫、怀抱", "公开广场"),
        ("space_liminal", "边界／过渡地带", "space", None, "门槛、桥、渡口、走廊、阴阳界等两界之间或过渡位置。", "桥、门、岸、边界", "稳定封闭空间中心"),
        ("dynamic_lifecycle", "生老病死", "dynamic", None, "与出生、成长、衰老、疾病、死亡相关的动态过程。", "生命阶段、疾病、死亡", "静止物件属性"),
        ("dynamic_decay", "成长衰败", "dynamic", None, "与兴盛、衰败、腐化、磨损、复苏相关的过程。", "繁盛、凋零、腐朽、破败", "恒常不变的性质"),
        ("dynamic_creation", "创造毁灭", "dynamic", None, "与生成、建造、燃烧、破碎、毁灭相关的过程。", "新生、构建、摧毁、消逝", "无变化的状态描述"),
        ("dynamic_cycle", "循环更替", "dynamic", None, "与循环、更替、回返、再生相关的过程。", "四季轮转、轮回、周而复始", "单向不可逆终点"),
        ("dynamic_conflict", "冲突转化", "dynamic", None, "与对抗、争夺、转折、转化、突破相关的动态。", "争斗、冲突、蜕变", "静止分类或平缓状态"),
    ),
    "domainSubdomains": (
        ("geo_hydrology", "地质水文", "subdivision", "nature", "山川、河湖、海洋、岩土及其水文地质属性。", "山、河、海、石、土", "纯建筑或情绪概念"),
        ("weather_climate", "气象气候", "subdivision", "nature", "天气、气候、风雨、雷电、雪霜等大气现象。", "风雨、云雾、霜雪、雷", "地质岩土本体"),
        ("bio_ecology", "生物生态", "subdivision", "nature", "动植物、微生物及其生态关系。", "草木、花鸟、虫鱼、兽", "无生命矿物"),
        ("astronomy_cosmos", "天文宇宙", "subdivision", "nature", "日月星辰、天体运行与宇宙尺度。", "日月、星辰、银河、苍穹", "地面山水"),
        ("architecture", "人造建筑", "subdivision", "nature", "房屋、城堡、桥梁、塔楼等人工建成环境与建筑构件。", "城堡、楼阁、门墙、廊桥", "纯自然地貌"),
        ("artifact_craft", "器物工艺", "subdivision", "nature", "人工造物、器具、衣饰、工具与工艺材质。", "器物、器皿、衣饰、武器", "自然生成物"),
        ("body_medicine", "身体医学", "subdivision", "nature", "人体解剖、生理、病理、医疗与生命科学。", "身体器官、疾病、药物、医护", "纯心理感受"),
        ("substance_material", "物质材质", "subdivision", "nature", "金属、石木、水火、烟尘等物质及其材质触感。", "金属、石木、液体、烟尘", "完整生物或建筑"),
        ("politics_power", "政治体制", "subdivision", "society", "政体、统治、权力结构、公共事务与制度。", "君主、国家、官制、政策", "单纯景物或自然物"),
        ("military_war", "军事战争", "subdivision", "society", "战争、军队、武器使用、战阵与军事行动。", "军队、战阵、征伐、武器用途", "普通器具的材质属性"),
        ("economy_trade", "经济贸易", "subdivision", "society", "生产、交换、商业、货币、赋税与资源分配。", "买卖、货物、货币、经营", "单纯财富概念的情感评价"),
        ("labor_industry", "劳动生产", "subdivision", "society", "劳作、工艺制作、工业技术与产业活动。", "工种、工具使用、工坊、机器", "纯材料或成品外观"),
        ("law_order", "律法秩序", "subdivision", "society", "法律、契约、审判、惩罚与制度性秩序。", "律条、庭审、刑罚、契约", "内在道德情感"),
        ("ethics_custom", "伦理礼俗", "subdivision", "society", "伦理规范、礼制、风俗、禁忌与亲缘乡约。", "礼节、婚丧、乡俗、家规", "法律强制条文"),
        ("urban_daily", "市井生活", "subdivision", "society", "街巷、集市、衣食住行、日常作息与市民生活。", "市集、街巷、日常活动", "宫廷制度或纯自然"),
        ("class_power", "权力阶层", "subdivision", "society", "统治与服从、阶级分层、身份贵贱与社会边缘群体。", "君臣、贵族、仆从、阶层", "无论阶层的自然属性"),
        ("culture_arts", "文化文艺", "subdivision", "society", "文学、音乐、绘画、戏曲、技艺审美等文化活动。", "诗文、乐曲、绘画、戏曲", "纯自然风景"),
        ("education_knowledge", "教育求知", "subdivision", "society", "学习、科举、书院、知识传授与学术活动。", "读书、考试、师承、典籍", "本能感知"),
        ("media_comm", "传媒讯息", "subdivision", "society", "书信、告示、报章、广播、舆论与信息传播。", "书信、传讯、舆论、报刊", "口头私语或内心独白"),
        ("festival_ritual", "节庆仪式", "subdivision", "society", "节日、民俗庆典、公共仪式与礼仪活动。", "节日、庆典、婚嫁仪式", "私人祈祷或纯教义"),
        ("crime_deviance", "罪错越轨", "subdivision", "society", "犯罪、越轨、欺骗、暴力等偏离规范的行为。", "偷盗、欺诈、暴行、越狱", "合法冲突竞技"),
        ("moral_values", "道德伦理", "subdivision", "mind", "善恶、正义、良心、责任、救赎等内在伦理判断。", "善恶、良知、羞耻、责任", "纯粹法律条文"),
        ("emotion_logic", "情感逻辑", "subdivision", "mind", "情绪的发生、指向、层次、张力与内心矛盾。", "喜怒哀惧、爱恨、情绪过程", "纯生理反射或纯抽象逻辑"),
        ("cognition_consciousness", "感知认知", "subdivision", "mind", "注意、记忆、推理、理解、判断等意识活动。", "思考、记忆、判断、认知", "无意识的梦境或纯外部信息"),
        ("subconscious_dream", "潜意识梦境", "subdivision", "mind", "梦境、幻觉、潜意识、直觉与深层欲望。", "梦、幻象、直觉、潜意识", "清醒理性推理"),
        ("religious_faith", "宗教信仰", "subdivision", "mind", "神圣信仰、教义、祈祷、宗教体验与神学观念。", "神、祈祷、教义、信仰", "纯世俗仪式或超自然实体"),
        ("philosophy_thought", "哲学思辨", "subdivision", "mind", "存在、知识、必然偶然、价值与世界观等思辨。", "存在、虚无、宿命、辩证法", "具体科学事实"),
        ("aesthetic_experience", "审美体验", "subdivision", "mind", "美感、趣味、艺术感受、崇高或怪诞的审美经验。", "美、丑、雅、俗、趣味", "纯道德善恶"),
        ("will_motivation", "意志动机", "subdivision", "mind", "意愿、决心、冲动、目标、欲望与行动倾向。", "愿望、决心、动机、冲劲", "已完成的身体动作"),
        ("transcendence", "超验体验", "subdivision", "mind", "顿悟、合一、超越自我、神秘体验等超验意识状态。", "顿悟、通灵、超越、神圣体验", "普通日常感受"),
        ("ritual_symbol", "宗教仪式", "subdivision", "mind", "祈祷、献祭、诵经、礼拜等宗教性仪式实践。", "献祭、礼拜、超度、诵经", "日常民俗节庆"),
        ("magic_witchcraft", "魔法巫术", "subdivision", "supernatural", "咒术、巫术、炼金、法阵、魔药等超自然施术体系。", "咒语、法阵、巫术、魔药", "现实技术或宗教仪式"),
        ("myth_legend", "神话传说", "subdivision", "supernatural", "神话谱系、传说异闻、史诗起源与民间神怪故事。", "神话、传说、神兽、异闻", "信史记录或原创科幻"),
        ("spirits_deities", "神魔精怪", "subdivision", "supernatural", "神灵、魔鬼、妖精、精怪等超自然存在。", "神、魔、妖、鬼、精灵", "现实动物或宗教抽象概念"),
        ("afterlife_spectral", "亡灵鬼域", "subdivision", "supernatural", "亡灵、幽灵、冥界、轮回、诅咒与死后世界。", "幽灵、亡灵、冥府、鬼火", "现实医疗死亡"),
        ("sci_fi_spec", "科幻设定", "subdivision", "supernatural", "未来科技、空间航行、机械智能、基因变异等架设。", "星舰、机器人、赛博、克隆", "已有现实技术"),
        ("alternate_world", "异界规则", "subdivision", "supernatural", "异世界、虚空、领域、位面、穿越及其独立法则。", "异界、秘境、位面、规则怪谈", "现实地理空间"),
        ("curse_prophecy", "诅咒预言", "subdivision", "supernatural", "预言、天机、命运诅咒、契约与宿命法力。", "预言、诅咒、天谴、命格", "普通人生规划"),
        ("anomaly_power", "异变超能", "subdivision", "supernatural", "超能力、变异、附身、觉醒、时间回溯等异常能力。", "异能、附身、变异、觉醒", "普通学习技能"),
        ("unknown_horror", "未知恐怖", "subdivision", "supernatural", "不可名状、宇宙恐怖、诡异规则与不可解释的恐惧。", "不可名状、诡异、深渊低语", "可由现实解释的惊吓"),
    ),
    "imageryFunctions": (
        ("rhetorical_carrier", "修辞载体", "core", None, "用于构建隐喻、明喻、借代、象征等修辞的具体名词或动词，是可被指向的载体。", "可充当喻体的具体物象", "抽象语法连接词或单纯标签"),
        ("symbol", "象征符号", "core", None, "在特定文化或文本语境中承载约定或反复指代意义的词。", "玫瑰、十字架、乌鸦、镜子等象征物", "仅字面功能且无指代延伸的普通词"),
        ("synaesthesia", "通感转换", "core", None, "把一种感官的词用于另一种感官维度，形成跨通道修辞。", "刺眼的声音、冰冷的目光、甜腻的乐句", "没有跨通道使用的普通单感官描写"),
        ("atmosphere", "氛围渲染", "core", None, "主要功能为烘托环境气氛、情绪温度或空间压力的词。", "阴森、寂静、压抑、暮色氛围", "仅陈述客观事实且无气氛效果"),
        ("irony_paradox", "反讽／悖论", "core", None, "字面与实际语境相反，或内部并置矛盾、形成反讽张力。", "反语、荒诞、悲壮式并置", "普通褒贬或单一情绪"),
        ("metonymy_synecdoche", "提喻／转喻", "core", None, "以局部代整体、特征代本体、相关物代本体的借代机制。", "以王冠代王权、以刀锋代战意", "单纯列举身体部位或物件的字面用法"),
        ("silence_subtext", "留白／潜台词", "core", None, "不把意思说尽，以未言、停顿、迟疑引发联想或潜台词。", "沉默、未尽之言、欲言又止、留白", "完整直陈且无未说余意的语句"),
        ("metaphor", "隐喻", "mechanism", None, "以源域映射目标域的持续喻证，不出现明确喻词。", "暗喻、拟物化比喻", "带“像”的明喻或纯字面陈述"),
        ("simile", "明喻", "mechanism", None, "以像、如、似等喻词连接喻体和本体的比拟。", "好像、宛如、仿佛引出的比喻", "无喻词的暗指"),
        ("personification", "拟人", "mechanism", None, "将非人事物赋予人的意志、情感或动作。", "风低语、夜色拥抱、花微笑", "把真实人物写活的外貌描写"),
        ("hyperbole", "夸张", "mechanism", None, "故意超越事实尺度以强化感受或评价。", "泪如雨下、万箭穿心、天塌地陷", "严格计量的事实陈述"),
        ("contrast", "对照反衬", "mechanism", None, "把相对、相反或远近不同的事物并置以突出特征。", "明暗、冷暖、盛衰对照", "同向并列而无反差"),
        ("juxtaposition", "并置拼贴", "mechanism", None, "将异质意象、时间或感官片段并置产生新的意义。", "蒙太奇、意象并置、时空拼贴", "单一顺序叙事"),
        ("motif", "母题复现", "mechanism", None, "在文本中反复出现并贯穿主题的形象、物件或动作。", "反复的钟声、镜子、雨", "只出现一次且无变奏的偶发细节"),
        ("allusion", "用典互文", "mechanism", None, "引用或暗指经典、神话、历史、前作文本以激活互文含义。", "神话典故、经史旧事、经典化用", "无出处的日常自述"),
        ("defamiliarization", "陌生化", "mechanism", None, "使习见之物失去熟悉外观、延长感知过程的描写。", "把日常物件写得陌生奇异", "惯常直白的指称"),
        ("objective_correlative", "客观对应物", "mechanism", None, "以一组具体物象、事件叠加对应一种抽象情绪的写法。", "以枯叶、钟声、灰烬对应失落", "直接说出情绪名称而无意象承载"),
        ("allegory", "寓言讽喻", "mechanism", None, "以整套人物、情节或意象稳定映射另一层道理或现实。", "寓言体、讽喻故事", "局部单句比喻"),
        ("pun", "双关", "mechanism", None, "一词多义、谐音或同形异义同时激活两层含义。", "谐音、语义双关、多义复指", "无意造成的歧义"),
        ("oxymoron", "矛盾修辞", "mechanism", None, "将表面矛盾的词并置，制造复杂而统一的语义张力。", "残酷的美、甜蜜的痛、冰冷的火", "没有矛盾关系的一般并列"),
        ("rhetorical_question", "反问", "mechanism", None, "以疑问形式表达确定判断或强烈情绪，不期待回答。", "难道不是吗、何尝不是", "真正索取答案的询问"),
        ("understatement", "曲言淡写", "mechanism", None, "以克制、轻描淡写或委婉的措辞减弱或反衬强烈情绪。", "轻描淡写的反衬、委婉语", "详细铺陈的强烈直陈"),
        ("aposiopesis", "顿断留缺", "mechanism", None, "话到紧要处突然中断、吞回或转开，让空缺承担意义。", "欲言又止、半句咽回", "完整结束的陈述"),
        ("ambiguity", "含混多义", "mechanism", None, "描写有意保留多种可能解读且无法被单一解释穷尽。", "多义意象、开放结局", "信息不足造成的误读"),
    ),
    "aestheticTones": (
        ("sublime_grand", "崇高与宏大", "style_family", None, "以壮阔、庄严、神圣感、史诗感或悲壮的超越性为风格的风格族群。", "史诗、崇高、庄严、悲壮、神圣", "琐屑日常或轻佻滑稽"),
        ("gothic_dark", "阴郁与暗黑", "style_family", None, "以神秘、压抑、堕落、恐怖、不可名状为核心的风格族群。", "哥特、暗黑浪漫、诡异恐怖", "单纯低落的自然情绪"),
        ("realist_cold", "写实与冷峻", "style_family", None, "客观、克制、粗粝、极简、批判性的写实风格族群。", "写实、自然主义、冷峻白描", "浪漫化或奇幻化"),
        ("aesthetic_decadent", "唯美与颓废", "style_family", None, "以感官化、病态美、浪漫、腐朽、理想化为核心的风格族群。", "唯美主义、颓废、浪漫、感官化", "功利说理或极简纪实"),
        ("pastoral_elegiac", "田园与挽歌", "style_family", None, "以乡野、牧歌、怀乡、哀挽和自然归宿感为主的风格族群。", "田园、挽歌、乡愁、隐逸", "都市工业或恐怖"),
        ("grotesque_absurd", "荒诞与怪诞", "style_family", None, "以扭曲、滑稽恐怖并置、意义失序和黑色幽默为特征的风格族群。", "荒诞、怪诞、黑色幽默、表现主义", "端庄崇高或平实写实"),
        ("gothic", "哥特式", "style_school", "gothic_dark", "古堡、墓园、幽闭空间、超自然恐怖与衰败贵族感并存的流派。", "哥特建筑、幽灵、古堡、血月、修道院", "仅夜里出现而无哥特意象的普通描写"),
        ("dark_romantic", "暗黑浪漫", "style_school", "gothic_dark", "把强烈爱欲、毁灭、死亡与美凝为一体的浪漫化阴郁风格。", "致命吸引、凋谢玫瑰、堕落爱情", "单纯悲伤或普通爱情"),
        ("baroque", "巴洛克式", "style_school", "aesthetic_decadent", "繁复装饰、强烈动势、戏剧性明暗和感官铺张的华丽风格。", "繁复、华丽、雕饰、宏大戏剧", "极简或冷峻白描"),
        ("romanticism", "浪漫主义", "style_school", "aesthetic_decadent", "强调理想、激情、想象、个性与自然崇高的风格。", "热烈理想、自然抒情、夜莺、玫瑰", "冷峻写实或反讽"),
        ("decadence", "颓废主义", "style_school", "aesthetic_decadent", "以病态美、感官沉溺、文明衰败和人工造境为趣味的风格。", "颓废、靡丽、病态、颓唐", "昂扬向上或朴素现实"),
        ("critical_realism", "批判现实主义", "style_school", "realist_cold", "以细节真实揭露社会矛盾、人性困境与制度压迫的写实流派。", "市井、小人物、社会矛盾、冷眼", "奇幻虚构或纯粹抒情"),
        ("naturalism", "自然主义", "style_school", "realist_cold", "以近乎科学记录的细节写环境、本能和命运对人的决定。", "冷酷环境、生理本能、宿命境遇", "理想化或神魔题材"),
        ("minimalism", "极简主义", "style_school", "realist_cold", "以少词、留白、并列短句和抑制抒情营造张力。", "白描、极短句、克制、留白", "繁复装饰或强烈抒情"),
        ("classicism", "古典主义", "style_school", "sublime_grand", "崇尚秩序、和谐、节制、庄重和高雅典范的风格。", "古典、雅正、节制、均衡", "怪诞、口语俚俗"),
        ("tragic_heroism", "悲剧英雄式", "style_school", "sublime_grand", "崇高目标与不可避免的毁灭相冲突，以受难显出英雄尊严。", "悲剧、殉道、孤勇、宿命", "轻松喜剧或寻常挫折"),
        ("epic_grandeur", "史诗感", "style_school", "sublime_grand", "以壮阔时空、重大事件、群体命运和庄重叙述撑起的宏大风格。", "史诗、创世、战争、远征", "琐屑私语或喜剧"),
        ("pastoral", "田园牧歌", "style_school", "pastoral_elegiac", "以乡村自然、纯朴生活、悠闲和谐为理想化图景。", "田野、牧歌、炊烟、农家", "工业都市或哥特恐怖"),
        ("elegiac", "挽歌式", "style_school", "pastoral_elegiac", "以哀悼逝去、怀旧和淡淡惆怅回望旧日或生命消逝。", "挽歌、悼亡、斜阳、故地", "庆典欢腾或冷静讽刺"),
        ("grotesque", "怪诞风格", "style_school", "grotesque_absurd", "将畸形、丑陋、滑稽与恐怖混合，使熟悉秩序变得怪异。", "畸形、诡异、丑怪、戏仿", "自然写实或纯粹神圣"),
        ("absurdism", "荒诞派", "style_school", "grotesque_absurd", "揭示存在无意义、语言失能与行动徒劳的荒诞处境。", "无意义、循环、等待、失语", "有明确因果和目的的行动"),
        ("expressionism", "表现主义", "style_school", "grotesque_absurd", "以扭曲变形、强烈色彩和主观投射外化内在焦虑。", "变形、尖叫、撕裂、扭曲", "客观白描或自然主义"),
        ("surrealism", "超现实主义", "style_school", "grotesque_absurd", "以梦境、潜意识、偶然并置和反逻辑组合突破现实。", "梦、错位、异变、非逻辑", "严格写实或日常物理"),
        ("impressionism", "印象派", "style_school", "aesthetic_decadent", "以瞬间光色、感官印象和氛围颤动优先于清晰轮廓。", "浮光、碎片、瞬间感受", "钢铁般精确的写实"),
        ("cyberpunk", "赛博朋克", "style_school", "grotesque_absurd", "高科技与低生活、霓虹雨夜、义体与巨型企业并置的近未来风格。", "霓虹、义体、黑客、雨夜", "传统田园或古典神话"),
        ("steampunk", "蒸汽朋克", "style_school", "gothic_dark", "以蒸汽机械、齿轮、煤烟与维多利亚式复古未来构成的幻想风格。", "齿轮、蒸汽、飞艇、机械", "纯数字科技或无机械的古代"),
        ("fairy_tale", "童话式", "style_school", "aesthetic_decadent", "以童稚想象、善恶分明、魔法奇遇和理想化为特征的叙事风格。", "童话、仙子、国王、魔法森林", "冷硬写实或犬儒反讽"),
        ("slice_of_life", "日常系", "style_school", "realist_cold", "聚焦平凡日常、细微情绪与生活质感的轻写实风格。", "日常、便当、午后、琐事", "宏大史诗或超自然恐怖"),
        ("cold_alienated", "冰冷／疏离", "temperature", None, "情感温度偏冷，表现距离、克制、漠然或寒意。", "冷眼、疏离、寂静、霜雪", "热烈亲密或狂躁"),
        ("gentle_restrained", "温和／克制", "temperature", None, "以温柔、含蓄、节制的分寸传递情感，不烈不冷。", "柔和、微光、细语、恬淡", "冰冷厌弃或狂热爆发"),
        ("ardent_passionate", "热烈／奔放", "temperature", None, "以热情、明朗、生命力和主动表达为温度取向。", "炙热、欢腾、盛开、拥抱", "冷淡疏离或压抑死寂"),
        ("fanatic_extreme", "狂热／极端", "temperature", None, "以偏执、过度、走火入魔般的强度为温度取向。", "疯狂、偏执、燃烧、沉溺", "温和克制或平静"),
        ("calm_soothing", "平静／舒缓", "tension", None, "低张力、节奏舒缓、令人安定的审美状态。", "宁静、安详、柔风、静水", "激烈冲突或骤然崩溃"),
        ("undercurrent", "暗流涌动", "tension", None, "表面平静下潜伏未爆的紧张、危险或情绪。", "暗涌、压迫、屏息、潜伏", "已爆发的正面冲突或真正安宁"),
        ("intense_conflict", "激烈冲突", "tension", None, "对立、追逐、对抗、挣扎等明显高张力状态。", "冲突、撕裂、战斗、拉扯", "舒缓平静或单方面陈述"),
        ("collapse_burst", "崩溃／爆发", "tension", None, "张力越过临界点后的失控、崩解或瞬间爆发。", "爆发、崩溃、崩裂、失控", "稳定的暗流或平和"),
        ("classic_nostalgia", "古典／怀旧", "spacetime", None, "回望旧时、古雅、传统器物或带有乡愁的时空美学。", "旧物、故园、古诗、泛黄", "未来科技或纯现代街头"),
        ("modern_urban", "现代／都市", "spacetime", None, "现代都市生活、玻璃钢铁、写字楼与街头速度感。", "霓虹、地铁、楼宇、写字楼", "古堡或田园"),
        ("future_wasteland", "未来／废土", "spacetime", None, "未来科技或灾后废土、文明残骸与重构秩序。", "星舰、废土、机械、末世", "古典或温馨日常"),
        ("eternal_moment", "永恒／刹那", "spacetime", None, "把瞬间凝固为永恒，或强调超越时间的一刻。", "永恒、一瞬、刹那、永世", "线性历史或日常流水"),
        ("transient_moment", "瞬时／流逝", "spacetime", None, "强调短暂、易逝、正在流走的时间质感。", "短暂、一瞥、过眼、消逝", "永恒或恒常"),
    ),
    "polarityValue": (
        ("p4", "极度正面", "value", None, "明确标定为 +4 的正面极性；见极性维 +3 为上限，此标签保留为治理扩展占位。", "仅限受控标注流程显式取值", "未评定或中性"),
        ("p3", "极度正面", "value", None, "有明确证据的极强正面：救赎、极乐、神圣狂喜，不等于普通喜欢。", "狂喜、极乐、救赎、神圣", "一般喜悦或平静"),
        ("p2", "强烈正面", "value", None, "有明确证据的强正面：喜悦、热爱、希望、激动。", "热爱、希望、激动", "轻微愉快或困境中的复杂情绪"),
        ("p1", "轻微正面", "value", None, "有明确证据的轻微正面：愉悦、平静、好奇、期待。", "愉悦、平静、好奇、期待", "中性事实或强烈情感"),
        ("p0", "绝对中性", "value", None, "词义本身是平衡的极值 0，不承载情感方向；仅明确中性可标，不用作默认值。", "客观事实、无情感方向", "未评定、语境依赖、褒贬同现"),
        ("n1", "轻微负面", "value", None, "有明确证据的轻微负面：失落、不满、忧虑、烦躁。", "失落、不满、忧虑、烦躁", "中性事实或强烈哀恸"),
        ("n2", "强烈负面", "value", None, "有明确证据的强负面：悲伤、愤怒、恐惧、压抑。", "悲伤、愤怒、恐惧、压抑", "轻微不快或复杂美感"),
        ("n3", "极度负面", "value", None, "有明确证据的极强负面：绝望、毁灭、憎恶、痛苦。", "绝望、毁灭、憎恶、极端痛苦", "一般悲伤或中性事实"),
        ("unrated", "未标注／语境依赖", "value", None, "词本身无固定极性、须依赖上下文动态判定，或尚未能给出可靠数值；与 0 严格不同。", "无固定极性、多义、语境依赖", "有依据的绝对中性 0"),
        ("trait_mixed", "褒贬同现", "composite", None, "词义同时包含可辨的正面与负面成分，不能压成单向数值。", "悲壮、残酷的美丽、甜蜜的痛", "只有单一好恶或无褒贬"),
        ("trait_context_reversal", "语境反转", "composite", None, "通常极性可在反讽、否定、特殊语境下完全反转，须携带触发条件。", "反语、反讽、欲扬先抑", "极性始终稳定"),
        ("trait_bittersweet", "苦乐交织", "composite", None, "同时具有怀念与失落、温柔与哀伤等并行的复合感受。", "乡愁、欣慰的泪、旧日回忆", "单一方向情绪"),
        ("trait_dependent", "语境依赖", "composite", None, "本词无固定方向，必须依据上下文。", "中性物象发生在事件中的褒贬", "词本身有固定正向或负向"),
        ("arousal_high", "高唤醒", "arousal", None, "情绪强度/波动高、接近爆发或强烈激动；与正负方向无关。", "狂怒、狂喜、惊惧、崩溃", "宁静、麻木、轻微惆怅"),
        ("arousal_medium", "中唤醒", "arousal", None, "紧张度和情绪波动中等，有情感力度但未走极端。", "期待、愤慨、热烈的爱", "彻底平静或极端爆发"),
        ("arousal_low", "低唤醒", "arousal", None, "情绪强度低、接近睡眠、麻木或平静的唤醒状态；不等于负面。", "安然、恍神、麻木、细微惆怅", "惊叫、爆发、狂喜"),
    ),
}

# 数值极性：主标量（-3..+3 或 None）+ 并列的复合 / 反转 / 唤醒标签。
POLARITY_VALUE_CODES = ("n3", "n2", "n1", "p0", "p1", "p2", "p3")
POLARITY_CODE_VALUE = {"n3": -3, "n2": -2, "n1": -1, "p0": 0, "p1": 1, "p2": 2, "p3": 3}
POLARITY_VALUE_LABEL = {"n3": "极度负面", "n2": "强烈负面", "n1": "轻微负面", "p0": "绝对中性", "p1": "轻微正面", "p2": "强烈正面", "p3": "极度正面"}
_NUMERIC_TAGS = {"n3", "n2", "n1", "p0", "p1", "p2", "p3", "unrated", "p4"}
_TRAIT_TAGS = {"trait_mixed", "trait_context_reversal", "trait_bittersweet", "trait_dependent"}
_AROUSAL_TAGS = {"arousal_high", "arousal_medium", "arousal_low"}

AXIS_LABELS: dict[str, dict[str, str]] = {
    "pos": {"base": "基础词性", "subtype": "语法二级类型", "function": "表达功能", "register": "语体色彩"},
    "descriptionObjects": {"base": "基础对象", "sensory": "感官通道"},
    "domains": {"top": "一级主领域", "time": "时间维度（横向）", "space": "空间维度（横向）", "dynamic": "动态过程（横向）"},
    "domainSubdomains": {"subdivision": "二级细分"},
    "imageryFunctions": {"core": "基础修辞功能", "mechanism": "扩充修辞机制"},
    "aestheticTones": {"style_family": "风格族群", "style_school": "具体流派", "temperature": "情感温度", "tension": "情感张力", "spacetime": "时空美学"},
    "polarityValue": {"value": "基础极性（-3～+3／未标注）", "composite": "复合与语境", "arousal": "情感唤醒度"},
}
AXIS_ORDER: dict[str, tuple[str, ...]] = {k: tuple(v.keys()) for k, v in AXIS_LABELS.items()}

DIMENSION_LABELS = {
    "pos": "词性", "descriptionObjects": "描写对象", "domains": "客观领域",
    "domainSubdomains": "领域细分", "imageryFunctions": "意象功能",
    "aestheticTones": "美学基调", "polarityValue": "数值极性",
}
DIMENSION_KEYS = tuple(DIMENSION_LABELS)

_DIMENSION_DESCRIPTIONS = {
    "pos": "四类文学功能基础词性（实体／行为／修饰／指代与关系）与语法二级类型，并叠加表达功能、语体色彩；同一词可多选。",
    "descriptionObjects": "词在文本中指向的客体（人物主体／客体环境／抽象概念），同时可叠加视觉、听觉、触觉体感、嗅味觉、动觉等感官通道。",
    "domains": "知识体系与世界观的一级主领域（自然与物质／社会与人文／精神与意识／超自然与虚构），并并列时间、空间、动态过程横向轴，不重复计作一级领域。",
    "domainSubdomains": "客观领域的二级细分；每个值通过 parentId 恰好绑定一个一级领域，按受控词表父子关系级联。",
    "imageryFunctions": "词在具体语境中承担的修辞作用：修辞载体、象征、通感、氛围、反讽、转喻、潜台词及扩充机制；允许一词多能、记录语境条件与可信度。",
    "aestheticTones": "宏观审美风格族群与具体流派，叠加独立的情感温度、张力、时空美学轴；风格、温度、张力不互相替代。",
    "polarityValue": "数值极性以 -3…+3 或 null 表示；另以并列标签记录褒贬同现、语境反转、苦乐交织、语境依赖与独立唤醒度，null 与绝对中性 0 严格区分。",
}

# 维度之外仍是受控数据的辅助编码（只用于报告短语结构，不计入七维）。
PHRASE_VALUES = (
    {"code": "subject_predicate", "label": "主谓短语"},
    {"code": "verb_object", "label": "动宾短语"},
    {"code": "modifier_head", "label": "偏正短语"},
    {"code": "verb_complement", "label": "中补短语"},
    {"code": "coordinate", "label": "联合短语"},
)


def _validate_controlled() -> None:
    seen: set[str] = set()
    for dim, rows in _RAW.items():
        codes = [row[0] for row in rows]
        if len(codes) != len(set(codes)):
            raise ValueError(f"duplicate taxonomy code in {dim}")
        for code in codes:
            if code in seen:
                raise ValueError(f"duplicate controlled code across dimensions: {code}")
            seen.add(code)
        _RAW_VALUES[dim] = {row[0]: row for row in rows}
        # 父子关系必须指向同维合法标签；只有领域细分可以绑定主领域。
        for code, label, axis, parent, *_ in rows:
            if parent is None:
                continue
            valid_parents = _RAW["domains"] if dim == "domainSubdomains" else rows
            if parent not in {row[0] for row in valid_parents}:
                raise ValueError(f"unknown taxonomy parent {dim}/{code} -> {parent}")


_RAW_VALUES: dict[str, dict[str, tuple]] = {}
_validate_controlled()


def _public_row(dim: str, row: tuple) -> dict[str, Any]:
    code, label, axis, parent, definition, includes, excludes = row
    return {
        "code": code, "label": label, "axis": axis, "axisLabel": AXIS_LABELS[dim][axis],
        "parentId": parent, "definition": definition, "includes": includes, "excludes": excludes,
        "active": code != "p4", "version": TAXONOMY_VERSION,
    }


def dimension_defs() -> list[dict[str, Any]]:
    """七维定义（含轴与每个标签的治理元数据），作为新副本返回。"""
    result: list[dict[str, Any]] = []
    for dim in DIMENSION_KEYS:
        rows = _RAW[dim]
        values = [_public_row(dim, row) for row in rows]
        axes = [
            {"id": axis, "label": AXIS_LABELS[dim][axis], "order": index}
            for index, axis in enumerate(AXIS_ORDER[dim])
        ]
        order = {code: i for i, code in enumerate(row[0] for row in rows)}
        result.append({
            "key": dim, "label": DIMENSION_LABELS[dim], "kind": "multi" if dim != "polarityValue" else "polarity",
            "scope": "word", "version": TAXONOMY_VERSION, "description": _DIMENSION_DESCRIPTIONS[dim],
            "axes": axes, "values": values,
            "allowsNull": dim == "polarityValue", "cascade": dim in ("domains", "domainSubdomains"),
            "order": order,
        })
    return copy.deepcopy(result)


def value_map(dim: str) -> dict[str, dict[str, Any]]:
    return {row[0]: _public_row(dim, row) for row in _RAW[dim]}


def value_codes(dim: str) -> list[str]:
    return [row[0] for row in _RAW[dim]]


def value_label(dim: str, code: str) -> str:
    row = _RAW.get(dim, {}).get(code)
    return row[1] if row else code


def subdomain_parent(code: str) -> str | None:
    row = _RAW["domainSubdomains"].get(code)
    return row[3] if row else None


def subdomains_of(domain: str) -> list[str]:
    return [row[0] for row in _RAW["domainSubdomains"] if row[3] == domain]


def polar_tag_for(value: int | None) -> str:
    if value is None:
        return "unrated"
    for code, candidate in POLARITY_CODE_VALUE.items():
        if candidate == value:
            return code
    raise ValueError(f"polarity out of range: {value!r}")


def polarity_code_for(value: int | None) -> str:
    return polar_tag_for(value)


def all_tags() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for dim in DIMENSION_KEYS:
        for row in _RAW[dim]:
            item = _public_row(dim, row)
            item["dimension"] = dim
            item["dimensionLabel"] = DIMENSION_LABELS[dim]
            rows.append(item)
    return copy.deepcopy(rows)


__all__ = [
    "TAXONOMY_VERSION", "REVIEW_BATCH", "REVIEW_METHOD", "ANNOTATION_STATUSES",
    "DIMENSION_KEYS", "DIMENSION_LABELS", "AXIS_LABELS", "AXIS_ORDER", "PHRASE_VALUES",
    "POLARITY_VALUE_CODES", "POLARITY_CODE_VALUE", "POLARITY_VALUE_LABEL",
    "dimension_defs", "value_map", "value_codes", "value_label", "subdomain_parent",
    "subdomains_of", "polar_tag_for", "polarity_code_for", "all_tags",
]
