"""决策引擎：口味问卷 -> 打分排序 -> 遵守忌口的非重复抽取。"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

from app.services.cook_lessons import ingredient_evidence

MAX_DRAWS = 5


@dataclass
class Step:
    key: str
    question: str
    options: list[tuple[str, str, str]]


@dataclass
class Mode:
    key: str
    label: str
    steps: list[Step] = field(default_factory=list)


TAKEOUT_STEPS = [
    Step(
        "taste",
        "今天想吃哪种口味？",
        [
            ("sweet", "甜的", "糖醋、蜜汁"),
            ("salty", "咸鲜", "家常、酱香"),
            ("spicy", "辣的", "川湘、麻辣"),
            ("light", "清淡", "少油少盐"),
            ("any", "都行", "你替我挑"),
        ],
    ),
    Step(
        "staple",
        "主食倾向哪一种？",
        [
            ("rice", "米饭", "盖饭、炒饭"),
            ("noodle", "面食", "面、粉、饺子"),
            ("nocarb", "不要碳水", "菜和蛋白质"),
            ("any", "都行", "你帮我决定"),
        ],
    ),
    Step(
        "heaviness",
        "想吃得丰盛，还是简单点？",
        [
            ("heavy", "丰盛", "有肉有菜"),
            ("simple", "简单", "一份就够"),
        ],
    ),
]

COOK_STEPS = [
    Step(
        "time",
        "现在有多少时间做饭？",
        [("15", "15 分钟以内", "快手菜"), ("30", "半小时", "一到两道"), ("60", "一小时以上", "慢慢做")],
    ),
    Step(
        "style",
        "想要什么口感？",
        [("stir", "炒菜", "下饭"), ("soup", "汤水", "暖胃"), ("steam", "蒸煮", "少油烟")],
    ),
]

CONDITIONS: dict[str, dict[str, str]] = {
    "": {"label": "常规", "tip": ""},
    "fitness": {"label": "健身", "tip": "蛋白质给够，主食拳头大小，油控制在两勺以内。"},
    "diabetes": {"label": "控糖", "tip": "主食减半换杂粮，先吃菜再吃饭，避开勾芡和甜口。"},
    "hypertension": {"label": "低盐", "tip": "少盐少酱，避开腌制品，汤底别喝完。"},
}

COND_TAGS: dict[str, set[str]] = {
    "fitness": {"high-protein", "low-fat"},
    "diabetes": {"low-gi", "low-fat"},
    "hypertension": {"low-salt", "low-fat"},
}

# 忌口词 -> 同类食材。用户说“不吃牛肉”，牛腩、肥牛、牛柳也要一起排掉。
BLOCK_ALIASES: dict[str, tuple[str, ...]] = {
    "牛肉": ("牛肉", "牛腩", "牛排", "肥牛", "牛柳", "牛肚", "牛百叶", "牛尾"),
    "猪肉": ("猪肉", "五花", "排骨", "里脊", "叉烧", "猪脚", "猪肚", "肉丝", "肉末", "腊肉", "香肠", "培根", "卤肉", "回锅肉", "红烧肉", "扣肉", "狮子头", "大排", "猪肘"),
    "羊肉": ("羊肉", "羊排", "羊蝎子", "羊杂"),
    "鸡肉": ("鸡肉", "鸡胸", "鸡腿", "鸡翅", "鸡排", "鸡丁", "鸡丝", "鸡块", "鸡米花", "鸡柳"),
    "鸭肉": ("鸭肉", "烤鸭", "鸭腿", "板鸭", "鸭血"),
    "鱼": ("鱼", "鲈鱼", "三文鱼", "鱼头", "鱼片", "鱼丸"),
    "虾": ("虾", "虾仁", "虾滑"),
    "海鲜": ("海鲜", "虾", "蟹", "贝", "蛤", "鱿鱼", "生蚝", "蚝油", "三文鱼", "鲈鱼", "鱼"),
    "辣": ("辣", "麻辣", "香辣", "酸辣", "水煮", "剁椒", "泡椒", "椒麻", "藤椒", "小米椒", "朝天椒", "郫县豆瓣"),
    "香菜": ("香菜", "芫荽"),
    "花生": ("花生", "花生米", "花生酱"),
    "鸡蛋": ("鸡蛋", "蛋", "炒蛋", "蒸蛋", "蛋花", "蛋饺", "卤蛋", "煎蛋", "蛋饼", "滑蛋", "蛋包"),
    "牛奶": ("牛奶", "芝士", "奶酪", "奶油", "黄油", "奶盖", "酸奶"),
    "大豆": ("大豆", "黄豆", "豆腐", "豆浆", "香干", "腐竹", "豆皮", "豆豉", "豆瓣", "生抽", "老抽", "酱油", "甜面酱"),
    "芝麻": ("芝麻", "麻酱", "香油"),
    "小麦": ("小麦", "面粉", "面条", "面包", "馒头", "饺", "馄饨", "生抽", "老抽", "酱油", "甜面酱"),
    "葱": ("葱", "葱花", "洋葱"),
    "蒜": ("蒜", "蒜蓉", "蒜香"),
}

# 菜品库：(名称, 口味集合, 主食, 分量, 标签)
DISHES: list[tuple[str, set[str], str, str, set[str]]] = [
    ("黄焖鸡米饭", {"salty"}, "rice", "heavy", {"high-protein"}),
    ("猪脚饭", {"salty"}, "rice", "heavy", set()),
    ("盐煎肉盖饭", {"salty"}, "rice", "heavy", set()),
    ("酱爆鸡丁饭", {"salty"}, "rice", "heavy", {"high-protein"}),
    ("烤鸭饭", {"salty"}, "rice", "heavy", set()),
    ("鸭腿饭", {"salty"}, "rice", "heavy", set()),
    ("台式卤肉饭", {"salty"}, "rice", "heavy", set()),
    ("腊味煲仔饭", {"salty"}, "rice", "heavy", set()),
    ("排骨年糕", {"salty"}, "rice", "heavy", set()),
    ("咖喱鸡饭", {"salty"}, "rice", "heavy", {"high-protein"}),
    ("番茄牛腩饭", {"salty"}, "rice", "heavy", set()),
    ("水煮牛肉饭", {"spicy"}, "rice", "heavy", set()),
    ("辣子鸡丁饭", {"spicy"}, "rice", "heavy", {"high-protein"}),
    ("剁椒鱼头饭", {"spicy"}, "rice", "heavy", set()),
    ("麻婆豆腐盖饭", {"spicy"}, "rice", "heavy", set()),
    ("宫保鸡丁饭", {"spicy"}, "rice", "heavy", {"high-protein"}),
    ("红烧肉盖饭", {"sweet"}, "rice", "heavy", set()),
    ("糖醋里脊盖饭", {"sweet"}, "rice", "heavy", set()),
    ("糖醋排骨饭", {"sweet"}, "rice", "heavy", set()),
    ("蜜汁叉烧饭", {"sweet"}, "rice", "heavy", set()),
    ("照烧鸡腿饭", {"sweet"}, "rice", "heavy", {"high-protein"}),
    ("清蒸鱼套餐配米饭", {"light"}, "rice", "heavy", {"low-fat", "high-protein"}),
    ("番茄牛腩汤饭", {"light", "salty"}, "rice", "heavy", set()),
    ("虾仁蒸蛋配米饭", {"light"}, "rice", "heavy", {"low-fat", "high-protein"}),
    ("蛋炒饭配紫菜汤", {"salty"}, "rice", "simple", set()),
    ("鸡肉盖饭", {"salty"}, "rice", "simple", {"high-protein"}),
    ("青椒肉丝盖饭", {"salty"}, "rice", "simple", set()),
    ("便利店饭团配豆浆", {"light"}, "rice", "simple", {"low-fat"}),
    ("皮蛋瘦肉粥", {"light"}, "rice", "simple", {"low-fat"}),
    ("鸡肉粥配小菜", {"light"}, "rice", "simple", {"low-fat", "high-protein"}),
    ("酱油炒饭", {"salty"}, "rice", "simple", set()),
    ("煲仔饭小份", {"salty"}, "rice", "simple", set()),
    ("兰州牛肉面", {"salty"}, "noodle", "heavy", set()),
    ("大盘鸡配面", {"spicy"}, "noodle", "heavy", {"high-protein"}),
    ("重庆小面", {"spicy"}, "noodle", "heavy", set()),
    ("酸辣粉", {"spicy"}, "noodle", "heavy", set()),
    ("螺蛳粉", {"spicy"}, "noodle", "heavy", set()),
    ("红烧牛肉面", {"salty"}, "noodle", "heavy", set()),
    ("猪脚面", {"salty"}, "noodle", "heavy", set()),
    ("番茄鸡蛋面", {"salty", "light"}, "noodle", "heavy", {"low-fat"}),
    ("猪肉白菜饺子", {"salty"}, "noodle", "heavy", set()),
    ("酸汤水饺", {"spicy"}, "noodle", "heavy", set()),
    ("鸡丝荞麦面", {"light"}, "noodle", "heavy", {"low-fat", "high-protein", "low-gi"}),
    ("菌菇汤面", {"light"}, "noodle", "heavy", {"low-fat"}),
    ("葱油拌面", {"sweet", "salty"}, "noodle", "heavy", set()),
    ("小馄饨", {"light"}, "noodle", "simple", {"low-fat"}),
    ("清汤面配青菜", {"light"}, "noodle", "simple", {"low-fat"}),
    ("鸡丝凉面", {"salty"}, "noodle", "simple", {"high-protein"}),
    ("牛肉粉丝汤", {"salty"}, "noodle", "simple", set()),
    ("鸡蛋灌饼", {"salty"}, "noodle", "simple", set()),
    ("烤鸡胸配时蔬", {"light"}, "nocarb", "heavy", {"low-fat", "high-protein"}),
    ("白灼虾配西兰花", {"light"}, "nocarb", "heavy", {"low-fat", "high-protein"}),
    ("香煎三文鱼配芦笋", {"light"}, "nocarb", "heavy", {"high-protein"}),
    ("白切鸡拼盘", {"light", "salty"}, "nocarb", "heavy", {"low-fat", "high-protein"}),
    ("口水鸡配黄瓜", {"spicy"}, "nocarb", "heavy", {"high-protein"}),
    ("麻辣香锅", {"spicy"}, "nocarb", "heavy", set()),
    ("猪肚鸡火锅", {"salty"}, "nocarb", "heavy", {"high-protein"}),
    ("蒜蓉西兰花配鸡胸", {"light"}, "nocarb", "heavy", {"low-fat", "high-protein"}),
    ("凉拌黄瓜配白切鸡", {"salty"}, "nocarb", "heavy", {"low-fat", "high-protein"}),
    ("清蒸鲈鱼配时蔬", {"light"}, "nocarb", "heavy", {"low-fat", "high-protein"}),
    ("番茄豆腐汤", {"light"}, "nocarb", "heavy", {"low-fat", "low-salt"}),
    ("冬瓜排骨汤", {"light"}, "nocarb", "heavy", {"low-fat"}),
    ("鸡肉沙拉", {"light"}, "nocarb", "simple", {"low-fat", "high-protein"}),
    ("蔬菜沙拉配鸡胸", {"light"}, "nocarb", "simple", {"low-fat", "high-protein"}),
    ("关东煮", {"light"}, "nocarb", "simple", {"low-fat", "low-salt"}),
    ("茶叶蛋配无糖豆浆", {"light"}, "nocarb", "simple", {"low-fat", "low-gi"}),
    ("凉拌豆腐", {"light"}, "nocarb", "simple", {"low-fat", "low-salt"}),
    ("蒜蓉油麦菜配煎蛋", {"light"}, "nocarb", "simple", {"low-fat"}),
    ("照烧鸡排饭", {"sweet"}, "any", "heavy", {"high-protein"}),
    ("炒河粉", {"salty"}, "any", "heavy", set()),
    ("清汤麻辣烫", {"light", "spicy"}, "any", "heavy", {"low-fat"}),
    ("双层鸡肉堡套餐", {"salty"}, "any", "heavy", set()),
    ("三明治配咖啡", {"light"}, "any", "simple", {"low-fat"}),
    ("鸡肉卷饼", {"salty"}, "any", "simple", {"high-protein"}),
    ("小米粥配鸡蛋", {"light"}, "any", "simple", {"low-fat", "low-gi"}),
    ("红豆汤配全麦面包", {"sweet"}, "any", "simple", {"low-fat", "low-gi"}),
    # ---- 盖饭/米饭 扩充 ----
    ("香菇滑鸡饭", {"salty"}, "rice", "heavy", {"high-protein"}),
    ("咖喱牛肉饭", {"salty"}, "rice", "heavy", {"high-protein"}),
    ("黑椒牛柳饭", {"salty"}, "rice", "heavy", {"high-protein"}),
    ("铁板牛肉饭", {"salty"}, "rice", "heavy", set()),
    ("回锅肉盖饭", {"salty", "spicy"}, "rice", "heavy", set()),
    ("鱼香肉丝盖饭", {"sweet", "salty"}, "rice", "heavy", set()),
    ("梅菜扣肉饭", {"salty"}, "rice", "heavy", set()),
    ("红烧狮子头饭", {"salty"}, "rice", "heavy", set()),
    ("菠萝咕咾肉饭", {"sweet"}, "rice", "heavy", set()),
    ("锅包肉盖饭", {"sweet"}, "rice", "heavy", set()),
    ("溜肉段盖饭", {"salty"}, "rice", "heavy", set()),
    ("小鸡炖蘑菇饭", {"salty"}, "rice", "heavy", set()),
    ("猪肉炖粉条盖饭", {"salty"}, "rice", "heavy", set()),
    ("板栗烧鸡饭", {"salty", "sweet"}, "rice", "heavy", {"high-protein"}),
    ("香辣鸡翅饭", {"spicy"}, "rice", "heavy", set()),
    ("奥尔良烤鸡饭", {"sweet"}, "rice", "heavy", {"high-protein"}),
    ("豉汁排骨饭", {"salty"}, "rice", "heavy", set()),
    ("可乐排骨饭", {"sweet"}, "rice", "heavy", set()),
    ("红烧大排饭", {"salty"}, "rice", "heavy", set()),
    ("萝卜牛腩饭", {"salty"}, "rice", "heavy", set()),
    ("金汤肥牛饭", {"spicy"}, "rice", "heavy", set()),
    ("番茄肥牛饭", {"sweet", "salty"}, "rice", "heavy", set()),
    ("泡菜五花肉饭", {"spicy", "salty"}, "rice", "heavy", set()),
    ("韩式石锅拌饭", {"salty"}, "rice", "heavy", set()),
    ("日式咖喱猪排饭", {"salty", "sweet"}, "rice", "heavy", set()),
    ("猪排蛋包饭", {"salty"}, "rice", "heavy", set()),
    ("亲子丼", {"salty"}, "rice", "heavy", {"high-protein"}),
    ("鳗鱼饭", {"sweet", "salty"}, "rice", "heavy", {"high-protein"}),
    ("烧鹅饭", {"salty"}, "rice", "heavy", set()),
    ("白切鸡饭", {"salty", "light"}, "rice", "simple", {"low-fat", "high-protein"}),
    ("盐焗鸡饭", {"salty"}, "rice", "simple", {"high-protein"}),
    ("手撕鸡饭", {"salty"}, "rice", "simple", {"high-protein"}),
    ("藤椒鸡饭", {"spicy"}, "rice", "simple", {"high-protein"}),
    ("滑蛋虾仁饭", {"salty"}, "rice", "simple", {"high-protein"}),
    ("西红柿鸡蛋盖饭", {"sweet", "salty"}, "rice", "simple", set()),
    ("红烧茄子盖饭", {"sweet", "salty"}, "rice", "simple", set()),
    ("鱼香茄子盖饭", {"salty", "spicy"}, "rice", "simple", set()),
    ("干煸四季豆盖饭", {"salty"}, "rice", "simple", set()),
    ("蚂蚁上树盖饭", {"spicy", "salty"}, "rice", "simple", set()),
    ("地三鲜盖饭", {"salty"}, "rice", "simple", set()),
    ("榨菜肉丝汤饭", {"salty"}, "rice", "simple", set()),
    ("腊肠煲仔饭", {"salty"}, "rice", "heavy", set()),
    ("羊肉抓饭", {"salty"}, "rice", "heavy", set()),
    ("酸菜鱼米饭", {"spicy", "salty"}, "rice", "heavy", set()),
    ("冒菜配米饭", {"spicy"}, "rice", "heavy", set()),
    ("芝士焗饭", {"salty"}, "rice", "heavy", set()),
    ("小米南瓜粥", {"light"}, "rice", "simple", {"low-gi", "low-fat"}),
    ("八宝粥", {"sweet"}, "rice", "simple", {"low-fat"}),
    ("南瓜粥配小菜", {"light"}, "rice", "simple", {"low-gi"}),
    ("紫菜蛋花汤配米饭", {"light"}, "rice", "simple", {"low-fat"}),
    # ---- 面食 扩充 ----
    ("武汉热干面", {"salty"}, "noodle", "simple", set()),
    ("炸酱面", {"salty"}, "noodle", "heavy", set()),
    ("刀削面", {"salty"}, "noodle", "heavy", set()),
    ("茄子肉丁面", {"salty"}, "noodle", "heavy", set()),
    ("西红柿鸡蛋打卤面", {"salty", "light"}, "noodle", "simple", {"low-fat"}),
    ("肥肠面", {"spicy", "salty"}, "noodle", "heavy", set()),
    ("担担面", {"spicy"}, "noodle", "simple", set()),
    ("甜水面", {"sweet", "spicy"}, "noodle", "simple", set()),
    ("宜宾燃面", {"salty", "spicy"}, "noodle", "heavy", set()),
    ("油泼面", {"spicy", "salty"}, "noodle", "simple", set()),
    ("岐山臊子面", {"salty", "spicy"}, "noodle", "heavy", set()),
    ("羊肉泡馍", {"salty"}, "noodle", "heavy", set()),
    ("鸡杂面", {"spicy"}, "noodle", "heavy", set()),
    ("肥肠粉", {"spicy"}, "noodle", "simple", set()),
    ("红油抄手", {"spicy"}, "noodle", "simple", set()),
    ("虾仁馄饨", {"light"}, "noodle", "simple", {"low-fat", "high-protein"}),
    ("牛肉板面", {"salty", "spicy"}, "noodle", "heavy", set()),
    ("河南烩面", {"salty"}, "noodle", "heavy", set()),
    ("豆角焖面", {"salty"}, "noodle", "heavy", set()),
    ("什锦炒面", {"salty"}, "noodle", "simple", set()),
    ("韩式炸酱面", {"salty"}, "noodle", "heavy", set()),
    ("日式豚骨拉面", {"salty"}, "noodle", "heavy", set()),
    ("咖喱乌冬面", {"salty"}, "noodle", "simple", set()),
    ("朝鲜冷面", {"sweet", "light"}, "noodle", "simple", set()),
    ("小锅米线", {"spicy", "salty"}, "noodle", "heavy", set()),
    ("过桥米线", {"salty"}, "noodle", "heavy", set()),
    ("桂林米粉", {"salty"}, "noodle", "heavy", set()),
    ("新疆炒米粉", {"spicy"}, "noodle", "heavy", set()),
    ("砂锅米线", {"spicy", "salty"}, "noodle", "heavy", set()),
    ("砂锅土豆粉", {"spicy", "salty"}, "noodle", "heavy", set()),
    ("番茄肥牛面", {"sweet", "salty"}, "noodle", "heavy", set()),
    ("意大利肉酱面", {"salty", "sweet"}, "noodle", "heavy", set()),
    ("奶油培根意面", {"salty"}, "noodle", "heavy", set()),
    ("肠粉", {"light", "salty"}, "rice", "simple", {"low-fat"}),
    # ---- 硬菜/无主食 扩充 ----
    ("酸菜鱼", {"spicy", "salty"}, "nocarb", "heavy", {"high-protein"}),
    ("水煮鱼", {"spicy"}, "nocarb", "heavy", {"high-protein"}),
    ("水煮肉片", {"spicy"}, "nocarb", "heavy", {"high-protein"}),
    ("毛血旺", {"spicy"}, "nocarb", "heavy", set()),
    ("烤鱼", {"spicy", "salty"}, "nocarb", "heavy", set()),
    ("小龙虾", {"spicy"}, "nocarb", "heavy", set()),
    ("蒜蓉粉丝虾", {"salty"}, "nocarb", "heavy", {"high-protein"}),
    ("辣炒花蛤", {"spicy"}, "nocarb", "simple", set()),
    ("盐酥鸡", {"salty"}, "nocarb", "simple", set()),
    ("酱牛肉", {"salty"}, "nocarb", "simple", {"high-protein"}),
    ("卤味拼盘", {"salty"}, "nocarb", "simple", set()),
    ("无骨鸡爪", {"spicy"}, "nocarb", "simple", set()),
    ("麻辣拌", {"spicy"}, "nocarb", "simple", set()),
    ("酱大骨", {"salty"}, "nocarb", "heavy", set()),
    ("韩式部队火锅", {"spicy", "salty"}, "nocarb", "heavy", set()),
    ("冬阴功汤", {"spicy", "light"}, "nocarb", "simple", set()),
    ("上汤娃娃菜", {"light"}, "nocarb", "simple", {"low-fat", "low-salt"}),
    ("白灼菜心", {"light"}, "nocarb", "simple", {"low-fat"}),
    ("凉拌木耳", {"light", "salty"}, "nocarb", "simple", {"low-fat"}),
    ("皮蛋豆腐", {"light"}, "nocarb", "simple", {"low-fat"}),
    # ---- 早餐/小吃/西式 扩充 ----
    ("豆浆油条", {"salty"}, "any", "simple", set()),
    ("生煎包", {"salty"}, "any", "simple", set()),
    ("小笼包", {"salty"}, "any", "simple", set()),
    ("烧麦", {"salty"}, "any", "simple", set()),
    ("杂粮煎饼", {"salty"}, "any", "simple", set()),
    ("手抓饼", {"salty"}, "any", "simple", set()),
    ("烤冷面", {"sweet", "salty"}, "any", "simple", set()),
    ("钟水饺", {"sweet", "spicy"}, "noodle", "simple", set()),
    ("牛肉汉堡", {"salty"}, "any", "heavy", set()),
    ("芝士汉堡", {"salty"}, "any", "heavy", set()),
    ("炸鸡汉堡", {"salty"}, "any", "heavy", set()),
    ("披萨", {"salty"}, "any", "heavy", set()),
    ("寿司拼盘", {"light", "salty"}, "rice", "simple", {"low-fat"}),
]

# 特殊模式只在该清单里选，避免关键词黑名单漏网。
SAFE_CATALOG: dict[str, list[tuple[str, set[str], str, str, set[str]]]] = {
    "fitness": [
        ("烤鸡胸配时蔬", {"light"}, "nocarb", "heavy", {"high-protein", "low-fat"}),
        ("白灼虾配西兰花", {"light"}, "nocarb", "heavy", {"high-protein", "low-fat"}),
        ("香煎三文鱼配芦笋", {"light"}, "nocarb", "heavy", {"high-protein"}),
        ("虾仁蒸蛋配杂粮饭", {"light"}, "rice", "heavy", {"high-protein", "low-fat"}),
        ("香菇滑鸡配糙米饭", {"salty"}, "rice", "heavy", {"high-protein", "low-gi"}),
        ("番茄牛腩汤配杂粮饭", {"salty"}, "rice", "heavy", {"high-protein"}),
        ("鸡丝荞麦面", {"salty"}, "noodle", "heavy", {"high-protein", "low-gi"}),
        ("蒜蓉西兰花配水煮蛋", {"light"}, "nocarb", "simple", {"low-fat"}),
        ("清蒸鲈鱼配藜麦", {"light"}, "rice", "heavy", {"high-protein", "low-gi"}),
        ("鸡肉蔬菜卷饼", {"salty"}, "any", "simple", {"high-protein"}),
        ("希腊酸奶配蓝莓", {"sweet"}, "any", "simple", {"high-protein", "low-gi"}),
        ("鸡胸肉沙拉碗", {"light"}, "nocarb", "simple", {"high-protein", "low-fat"}),
        ("牛肉西兰花配糙米", {"salty"}, "rice", "heavy", {"high-protein", "low-gi"}),
        ("蒸红薯配水煮蛋", {"sweet"}, "any", "simple", {"low-fat", "low-gi"}),
    ],
    "diabetes": [
        ("清蒸鲈鱼配杂粮饭", {"light"}, "rice", "heavy", {"low-gi", "low-fat"}),
        ("白灼虾配西兰花", {"light"}, "nocarb", "heavy", {"low-gi", "low-fat"}),
        ("番茄豆腐汤配荞麦面", {"salty"}, "noodle", "heavy", {"low-gi", "low-fat"}),
        ("蒜蓉西兰花配鸡胸", {"light"}, "nocarb", "heavy", {"low-gi", "low-fat"}),
        ("香菇滑鸡配糙米", {"salty"}, "rice", "heavy", {"low-gi"}),
        ("凉拌黄瓜配白切鸡", {"salty"}, "nocarb", "heavy", {"low-gi", "low-fat"}),
        ("虾仁蒸蛋配杂粮饭", {"light"}, "rice", "heavy", {"low-gi", "low-fat"}),
        ("清炒时蔬配煎鸡腿", {"salty"}, "nocarb", "simple", {"low-gi"}),
        ("菌菇汤配荞麦面", {"light"}, "noodle", "simple", {"low-gi", "low-fat"}),
        ("番茄牛腩配杂粮饭", {"salty"}, "rice", "heavy", {"low-gi"}),
        ("小米粥配水煮蛋", {"light"}, "any", "simple", {"low-gi", "low-fat"}),
        ("凉拌木耳配鸡丝", {"light"}, "nocarb", "simple", {"low-gi", "low-fat"}),
        ("清蒸南瓜配鸡胸", {"light"}, "nocarb", "simple", {"low-gi", "low-fat"}),
        ("杂粮饭配清炒虾仁", {"salty"}, "rice", "heavy", {"low-gi", "high-protein"}),
    ],
    "hypertension": [
        ("清蒸鲈鱼配米饭", {"light"}, "rice", "heavy", {"low-salt", "low-fat"}),
        ("白灼虾配西兰花", {"light"}, "nocarb", "heavy", {"low-salt", "low-fat"}),
        ("番茄豆腐汤", {"light"}, "nocarb", "simple", {"low-salt", "low-fat"}),
        ("蒜蓉西兰花", {"light"}, "nocarb", "simple", {"low-salt"}),
        ("香菇滑鸡配米饭", {"salty"}, "rice", "heavy", {"low-salt"}),
        ("清炒时蔬配鸡胸", {"light"}, "nocarb", "heavy", {"low-salt", "low-fat"}),
        ("虾仁蒸蛋", {"light"}, "nocarb", "simple", {"low-salt", "low-fat"}),
        ("番茄鸡蛋面少盐", {"light"}, "noodle", "heavy", {"low-salt"}),
        ("冬瓜排骨汤配米饭", {"light"}, "rice", "heavy", {"low-salt", "low-fat"}),
        ("手撕包菜配杂粮饭", {"salty"}, "rice", "heavy", {"low-salt", "low-gi"}),
        ("清蒸南瓜配鸡胸", {"light"}, "nocarb", "simple", {"low-salt", "low-fat"}),
        ("凉拌黄瓜", {"light"}, "nocarb", "simple", {"low-salt", "low-fat"}),
        ("杂粮饭配白灼菜心", {"light"}, "rice", "simple", {"low-salt", "low-gi"}),
        ("香菇青菜面少盐", {"salty"}, "noodle", "heavy", {"low-salt"}),
    ],
}

COOK_DISHES: list[tuple[str, set[str], int, set[str]]] = [
    # ---- 15 分钟：快手炒菜/凉拌 ----
    ("番茄炒蛋", {"stir"}, 15, {"low-fat"}),
    ("青椒肉丝", {"stir"}, 15, set()),
    ("蒜蓉西兰花", {"stir"}, 15, {"low-fat", "low-salt"}),
    ("手撕包菜", {"stir"}, 15, {"low-fat", "low-salt"}),
    ("清炒油麦菜", {"stir"}, 15, {"low-fat", "low-salt"}),
    ("香菇青菜", {"stir"}, 15, {"low-fat"}),
    ("酸辣土豆丝", {"stir"}, 15, {"low-fat"}),
    ("醋溜白菜", {"stir"}, 15, {"low-fat", "low-salt"}),
    ("蚝油生菜", {"stir"}, 15, {"low-fat", "low-salt"}),
    ("清炒菠菜", {"stir"}, 15, {"low-fat", "low-salt"}),
    ("蒜蓉空心菜", {"stir"}, 15, {"low-fat", "low-salt"}),
    ("韭菜炒鸡蛋", {"stir"}, 15, {"low-fat"}),
    ("木耳炒鸡蛋", {"stir"}, 15, {"low-fat"}),
    ("洋葱炒鸡蛋", {"stir"}, 15, {"low-fat"}),
    ("西葫芦炒鸡蛋", {"stir"}, 15, {"low-fat"}),
    ("蒜苗炒肉", {"stir"}, 15, set()),
    ("芹菜炒香干", {"stir"}, 15, {"low-fat"}),
    ("小葱拌豆腐", {"stir"}, 10, {"low-fat", "low-salt"}),
    ("凉拌黄瓜", {"stir"}, 15, {"low-fat", "low-salt"}),
    ("凉拌木耳", {"stir"}, 15, {"low-fat", "low-salt"}),
    ("凉拌海带丝", {"stir"}, 15, {"low-fat", "low-salt"}),
    ("皮蛋豆腐", {"stir"}, 10, {"low-fat"}),
    ("虾仁蒸蛋", {"steam"}, 15, {"low-fat", "high-protein"}),
    ("白灼虾", {"steam"}, 15, {"high-protein", "low-fat"}),
    ("清炒虾仁", {"stir"}, 15, {"high-protein", "low-fat"}),
    ("番茄豆腐汤", {"soup"}, 15, {"low-fat", "low-salt"}),
    ("紫菜蛋花汤", {"soup"}, 15, {"low-fat", "low-salt"}),
    ("番茄鸡蛋汤", {"soup"}, 15, {"low-fat", "low-salt"}),
    ("丝瓜蛋汤", {"soup"}, 15, {"low-fat", "low-salt"}),
    ("菠菜蛋花汤", {"soup"}, 15, {"low-fat", "low-salt"}),
    # ---- 20~30 分钟：家常硬菜 ----
    ("蒜香虾仁", {"stir"}, 30, {"high-protein", "low-fat"}),
    ("香菇滑鸡", {"steam", "stir"}, 30, {"high-protein"}),
    ("清蒸鲈鱼", {"steam"}, 30, {"high-protein", "low-fat", "low-salt"}),
    ("西红柿炖豆腐", {"soup"}, 30, {"low-fat"}),
    ("麻婆豆腐", {"stir"}, 20, {"high-protein"}),
    ("家常豆腐", {"stir"}, 20, set()),
    ("番茄烧豆腐", {"stir"}, 20, {"low-fat"}),
    ("蒜苔炒肉", {"stir"}, 20, set()),
    ("木须肉", {"stir"}, 20, {"high-protein"}),
    ("京酱肉丝", {"stir"}, 20, set()),
    ("蚂蚁上树", {"stir"}, 20, set()),
    ("洋葱炒牛肉", {"stir"}, 25, {"high-protein"}),
    ("西兰花炒虾仁", {"stir"}, 20, {"high-protein", "low-fat"}),
    ("番茄龙利鱼", {"stir"}, 20, {"high-protein", "low-fat"}),
    ("干煸豆角", {"stir"}, 25, {"low-fat"}),
    ("干锅花菜", {"stir"}, 25, {"low-fat"}),
    ("地三鲜", {"stir"}, 25, set()),
    ("鱼香茄子", {"stir"}, 25, set()),
    ("红烧茄子", {"stir"}, 25, {"low-fat"}),
    ("宫保鸡丁", {"stir"}, 25, {"high-protein"}),
    ("回锅肉", {"stir"}, 25, set()),
    ("水煮肉片", {"stir"}, 30, set()),
    ("可乐鸡翅", {"stir"}, 30, {"high-protein"}),
    ("红烧鸡翅", {"stir"}, 30, {"high-protein"}),
    ("糖醋里脊", {"stir"}, 30, set()),
    ("黑椒牛柳", {"stir"}, 30, {"high-protein"}),
    ("蒜蓉粉丝蒸娃娃菜", {"steam"}, 20, {"low-fat"}),
    ("剁椒蒸鱼", {"steam"}, 25, {"high-protein", "low-fat"}),
    ("蒜蓉茄子", {"steam"}, 20, {"low-fat"}),
    ("白菜豆腐汤", {"soup"}, 20, {"low-fat", "low-salt"}),
    ("菌菇汤", {"soup"}, 20, {"low-fat", "low-salt"}),
    ("酸辣汤", {"soup"}, 20, {"low-fat"}),
    # ---- 40~60 分钟：炖菜和汤 ----
    ("土豆炖鸡", {"soup"}, 60, {"high-protein"}),
    ("冬瓜排骨汤", {"soup"}, 60, {"low-fat", "low-salt"}),
    ("番茄牛腩", {"soup"}, 60, set()),
    ("土豆炖牛肉", {"soup"}, 60, set()),
    ("小鸡炖蘑菇", {"soup"}, 60, {"high-protein"}),
    ("红烧肉", {"soup"}, 60, {"high-protein"}),
    ("板栗烧鸡", {"soup"}, 60, {"high-protein"}),
    ("萝卜排骨汤", {"soup"}, 60, {"low-fat", "low-salt"}),
    ("玉米排骨汤", {"soup"}, 60, {"low-fat"}),
    ("山药排骨汤", {"soup"}, 60, {"low-fat"}),
    ("鲫鱼豆腐汤", {"soup"}, 40, {"high-protein", "low-fat"}),
    ("酸菜鱼", {"soup"}, 40, {"high-protein"}),
    ("粉蒸肉", {"steam"}, 60, {"high-protein"}),
]

TASTE_LABEL = {"sweet": "甜口", "salty": "咸鲜", "spicy": "辣的", "light": "清淡", "any": "口味随意"}
# 忌口词 -> 需要整体排除的口味标签。菜名不带“辣”字的川湘菜靠这个兜住。
BLOCKED_TASTES: dict[str, set[str]] = {
    "辣": {"spicy"}, "麻辣": {"spicy"}, "香辣": {"spicy"}, "酸辣": {"spicy"}, "辣椒": {"spicy"},
    "甜": {"sweet"}, "糖": {"sweet"},
    "油腻": {"sweet"}, "油": set(),
}
# 这些常见做法可能用青椒、泡椒、豆瓣酱或干辣椒，忌辣时保守排除。
SPICY_COOK_DISHES = {
    "青椒肉丝", "手撕包菜", "酸辣土豆丝", "凉拌黄瓜", "凉拌木耳", "凉拌海带丝",
    "麻婆豆腐", "家常豆腐", "蚂蚁上树", "干煸豆角", "干锅花菜", "鱼香茄子",
    "宫保鸡丁", "回锅肉", "水煮肉片", "剁椒蒸鱼", "酸辣汤", "酸菜鱼",
}

STAPLE_LABEL = {"rice": "米饭", "noodle": "面食", "nocarb": "不要主食", "any": "主食随意"}
HEAVY_LABEL = {"heavy": "丰盛一点", "simple": "简单一份"}
TIME_LABEL = {"15": "15 分钟内", "30": "半小时", "60": "一小时以上"}
STYLE_LABEL = {"stir": "炒菜", "soup": "汤水", "steam": "蒸煮"}


def condition_profile(key: str) -> dict[str, str]:
    return CONDITIONS.get(key, CONDITIONS[""])


def mode_for(mode: str) -> Mode:
    if mode == "cook":
        return Mode(key="cook", label="在家做", steps=COOK_STEPS)
    return Mode(key="takeout", label="点外卖", steps=TAKEOUT_STEPS)


def next_step(mode: str, answers: dict[str, str]) -> Step | None:
    for step in mode_for(mode).steps:
        if step.key not in answers:
            return step
    return None


def expand_blocked(words: list[str] | None) -> list[str]:
    """把“牛肉”这类粗粒度忌口展开成具体食材，供名称匹配。"""
    out: list[str] = []
    for word in words or []:
        word = (word or "").strip()
        if not word:
            continue
        if word not in out:
            out.append(word)
        for alias in BLOCK_ALIASES.get(word, ()):
            if alias not in out:
                out.append(alias)
    return out


def is_blocked(name: str, blocked: list[str] | None) -> bool:
    """统一检查名称和已收录食材；缺少证据不代表无过敏原。"""
    banned = expand_blocked(blocked)
    if not banned:
        return False
    texts = (name, *ingredient_evidence(name))
    return any(word in text for word in banned for text in texts)


def blocked_tastes(blocked: list[str] | None) -> set[str]:
    return {taste for word in blocked or [] for taste in BLOCKED_TASTES.get(word.strip(), ())}


def dish_conflicts(name: str, blocked: list[str] | None) -> bool:
    """检查菜名/配料与菜库已有的口味证据，不把未知做法视作确认无禁项。"""
    if is_blocked(name, blocked):
        return True
    tastes = blocked_tastes(blocked)
    if not tastes:
        return False
    return ("spicy" in tastes and any(dish in name for dish in SPICY_COOK_DISHES)
            or any(dish in name and tags & tastes for dish, tags, *_ in DISHES))


def condition_conflicts(name: str, condition: str,
                        ingredients: list[str] | None = None,
                        steps: list[str] | None = None) -> bool:
    """落实既有提示词里的明确禁项，不推断用量、营养值或临床适宜性。

    控糖：避免加糖；低盐：避免腌制食品。健身的“优先”仍是排序偏好。
    有实际菜谱时检查实际食材/步骤，否则检查本地菜库证据。
    """
    foods = ingredient_evidence(name) if ingredients is None else ingredients
    texts = (name, *foods, *(steps or []))
    if condition == "diabetes":
        sugars = ("白糖", "冰糖", "砂糖", "红糖", "蜂蜜", "糖浆")
        sweet_preparations = ("糖醋", "糖拌", "蜜汁", "可乐", "加糖", "撒糖", "拌糖", "放糖")
        return "糖" in foods or any(
            word in text for word in sugars + sweet_preparations for text in texts
        )
    if condition == "hypertension":
        preserved = ("腌制", "腌菜", "咸菜", "榨菜", "腊肉", "腊肠", "酸菜", "泡菜", "咸鱼", "咸蛋")
        return any(word in text for word in preserved for text in texts)
    return False


def takeout_condition_allows(name: str, condition: str) -> bool:
    """本地/城市外卖路径与 ranked 共用现有健康白名单，未知菜不放行。"""
    return condition not in SAFE_CATALOG or any(
        name == row[0] for row in SAFE_CATALOG[condition]
    )


def is_recent(name: str, recent: list[str] | None) -> bool:
    """最近吃过的不再推荐：菜名出现在记录里，或记录本身是这道菜的简称。"""
    for text in recent or []:
        text = (text or "").strip()
        if not text:
            continue
        if name in text:
            return True
        if len(text) >= 3 and text in name:
            return True
    return False


def _score(tastes: set[str], staple: str, heavy: str, want_taste: str, want_staple: str, want_heavy: str) -> int:
    score = 0
    if want_taste and want_taste != "any":
        score += 4 if want_taste in tastes else -3
    elif want_taste == "any":
        score += 1
    if want_staple and want_staple != "any":
        if want_staple == staple:
            score += 4
        elif staple == "any":
            score += 1
        else:
            score -= 3
    elif want_staple == "any":
        score += 1
    if want_heavy:
        score += 3 if heavy == want_heavy else -1
    return score


def ranked(mode: str, answers: dict[str, str], condition: str,
           blocked: list[str] | None = None, recent: list[str] | None = None,
           exclude: set[str] | None = None,
           feedback_weights: dict[str, int] | None = None) -> list[tuple[str, int]]:
    """返回 (菜名, 分数) 降序列表。忌口和近期记录在这里统一过滤。"""
    banned = expand_blocked(blocked)
    skip = exclude or set()
    banned_tastes = blocked_tastes(blocked)
    result: list[tuple[str, int]] = []

    if mode == "cook":
        raw = str(answers.get("time", "60") or "60")
        minutes = int(raw) if raw.isdigit() else 60
        style = answers.get("style", "")
        for name, styles, need, tags in COOK_DISHES:
            if need > minutes or name in skip:
                continue
            if (is_blocked(name, banned) or is_recent(name, recent)
                    or ("spicy" in banned_tastes and name in SPICY_COOK_DISHES)
                    or condition_conflicts(name, condition)):
                continue
            score = 3 if style and style in styles else 0
            score += 2 if need <= max(minutes - 15, 15) else 0
            if condition in COND_TAGS:
                score += 2 if tags & COND_TAGS[condition] else -4
            score += (feedback_weights or {}).get(name, 0)
            result.append((name, score))
        result.sort(key=lambda item: (-item[1], item[0]))
        return result

    rows = SAFE_CATALOG[condition] if condition in SAFE_CATALOG else DISHES
    want_taste = answers.get("taste", "")
    want_staple = answers.get("staple", "")
    want_heavy = answers.get("heaviness", "")
    for name, tastes, staple, heavy, tags in rows:
        if name in skip or is_blocked(name, banned) or is_recent(name, recent):
            continue
        if banned_tastes and tastes & banned_tastes:
            continue
        score = _score(tastes, staple, heavy, want_taste, want_staple, want_heavy)
        if condition in COND_TAGS:
            score += 2 if tags & COND_TAGS[condition] else -4
        score += (feedback_weights or {}).get(name, 0)
        result.append((name, score))
    result.sort(key=lambda item: (-item[1], item[0]))
    return result


def ranked_cook_options(minutes: int | None, condition: str,
                        blocked: list[str] | None = None) -> list[tuple[str, int]]:
    answers = {"time": str(minutes)} if minutes is not None else {}
    times = {name: need for name, _, need, _ in COOK_DISHES}
    return [(name, times[name]) for name, _ in ranked("cook", answers, condition, blocked)]


def candidates(mode: str, answers: dict[str, str], condition: str,
               blocked: list[str] | None = None, recent: list[str] | None = None) -> list[str]:
    return [name for name, _ in ranked(mode, answers, condition, blocked, recent)]


def prefer_ingredients(
    ranking: list[tuple[str, int]], ingredients: list[str] | None
) -> list[tuple[str, int]]:
    """有食材时，把名字能对上的菜排到前面；对不上就保持原排序。

    只调整顺序，不删除候选：用户手里的食材不一定覆盖整道菜。
    """
    words = [name.strip() for name in (ingredients or []) if name and name.strip()]
    if not words or not ranking:
        return ranking
    matched = [
        item for item in ranking
        if any(word in item[0] or item[0] in word for word in words)
    ]
    rest = [item for item in ranking if item not in matched]
    return matched + rest


def draw(mode: str, answers: dict[str, str], drawn: list[str], condition: str,
         blocked: list[str] | None = None, recent: list[str] | None = None,
         feedback_weights: dict[str, int] | None = None) -> str:
    """只在当前最高分档里抽；这一档抽完了自然退到下一档，忌口全程生效。"""
    ranking = ranked(mode, answers, condition, blocked, recent, set(drawn or []), feedback_weights)
    if not ranking:
        # 近期记录太多时放开“最近吃过”，但绝不放宽忌口
        ranking = ranked(mode, answers, condition, blocked, None, set(drawn or []), feedback_weights)
    if not ranking:
        return ""
    best = ranking[0][1]
    band = [name for name, score in ranking if score >= best - 1]
    return random.choice(band)


def alternatives(mode: str, answers: dict[str, str], drawn: list[str], condition: str,
                 blocked: list[str] | None = None, recent: list[str] | None = None,
                 limit: int = 3, pick: str = "", feedback_weights: dict[str, int] | None = None) -> list[str]:
    """结果卡下方的备选：和主结果同档，换着看也不跑偏。"""
    ranking = ranked(mode, answers, condition, blocked, recent, set(drawn or []), feedback_weights)
    if len(ranking) < limit:
        ranking = ranked(mode, answers, condition, blocked, None, set(drawn or []), feedback_weights)
    if pick and ranking:
        score_of = {name: score for name, score in ranking}
        target = score_of.get(pick, ranking[0][1])
        same = [name for name, score in ranking if abs(score - target) <= 1]
        if len(same) >= limit:
            ranking = [(name, score) for name, score in ranking if name in set(same)]
    return [name for name, _ in ranking[:limit]]


TASTE_WORDS = {"spicy": "辣", "sweet": "甜", "light": "清淡"}


def taste_conflict(answers: dict[str, str], blocked: list[str] | None) -> str:
    """用户想吃辣，但辣在忌口里：明说出来，别让结果看起来像没听懂。"""
    taste = answers.get("taste", "")
    word = TASTE_WORDS.get(taste, "")
    if not word or not blocked:
        return ""
    if any(taste in BLOCKED_TASTES.get((item or "").strip(), set()) for item in blocked):
        return f"你想吃{word}的，但这条和你的忌口冲突，先给你挑不{word}的。"
    return ""


def reason_line(mode: str, answers: dict[str, str], blocked: list[str] | None) -> str:
    parts: list[str] = []
    if mode == "cook":
        for key, labels in (("time", TIME_LABEL), ("style", STYLE_LABEL)):
            value = answers.get(key, "")
            if value in labels:
                parts.append(labels[value])
    else:
        for key, labels in (("taste", TASTE_LABEL), ("staple", STAPLE_LABEL), ("heaviness", HEAVY_LABEL)):
            value = answers.get(key, "")
            if value not in labels or value == "any":
                continue
            if key == "taste" and any(
                value in BLOCKED_TASTES.get((word or "").strip(), set()) for word in (blocked or [])
            ):
                continue
            parts.append(labels[value])
    reason = ("按你选的 " + "、".join(parts)) if parts else "按你的口味"
    if blocked:
        reason += f"，避开了{'、'.join(blocked[:4])}"
    return reason


def result_line(mode: str, answers: dict[str, str], choice: str, condition: str,
                blocked: list[str] | None = None) -> str:
    reason = reason_line(mode, answers, None)
    head = f"今天就做「{choice}」" if mode == "cook" else f"推荐你吃「{choice}」"
    text = f"{head}，{reason}。"
    conflict = taste_conflict(answers, blocked)
    return f"{conflict}{text}" if conflict else text


COND_TIP = {
    "fitness": "高蛋白、少油，主食按拳头量。",
    "diabetes": "主食换杂粮、减半，先吃菜再吃饭。",
    "hypertension": "少盐少酱，汤别喝完。",
}


def explain(mode: str, answers: dict[str, str], choice: str, condition: str,
            blocked: list[str] | None = None, recent: list[str] | None = None) -> list[str]:
    """把“为什么推这道”拆成几条可核对的短句。"""
    out: list[str] = []
    rows = SAFE_CATALOG.get(condition) or DISHES
    row = next((item for item in rows if item[0] == choice), None)
    if row is not None:
        tastes = row[1] if mode != "cook" else set()
        staple = row[2] if mode != "cook" else ""
        heavy = row[3] if mode != "cook" else ""
        tastes = tastes or set()
        want_taste = answers.get("taste", "")
        want_staple = answers.get("staple", "")
        want_heavy = answers.get("heaviness", "")
        if want_taste and want_taste != "any" and want_taste in tastes:
            out.append(f"对上了你想吃的{TASTE_LABEL.get(want_taste, '')}")
        if want_staple and want_staple != "any" and staple == want_staple:
            out.append(f"主食是{STAPLE_LABEL.get(want_staple, '')}")
        if want_staple == "nocarb" and staple == "nocarb":
            out.append("没有额外主食")
        if want_heavy and heavy == want_heavy:
            out.append("分量合适")
    if mode == "cook":
        raw = str(answers.get("time", "") or "")
        if raw.isdigit():
            out.append(f"{raw} 分钟内能做完")
        style = answers.get("style", "")
        if style in STYLE_LABEL:
            out.append(STYLE_LABEL[style])
    if blocked:
        out.append("避开 " + "、".join(blocked[:3]))
    if condition in COND_TIP:
        out.append(COND_TIP[condition])
    if recent:
        out.append("最近没重复")
    return out[:4]


def exhausted_hint(draws: int, last: str = "") -> str:
    if draws < MAX_DRAWS:
        return ""
    prefix = f"上一次抽到「{last}」，但显然不是你想要的。" if last else ""
    return (
        f"{prefix}已经抽了 {draws} 次，可能你现在不是真的饿。"
        "可以先喝杯水、歇一会儿，过一会再决定。"
    )
