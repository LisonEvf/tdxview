from enum import Enum, IntEnum


class TopicSetcodeEnum(str, Enum):
    """主题 setcode（板块类型编码）"""
    TOPIC = "1"           # 普通主题
    CONCEPT = "2"         # 概念板块
    STYLE = "4"           # 风格板块
    REGION = "5"          # 地域板块
    INDUSTRY = "6"        # 行业板块

    @property
    def label(self) -> str:
        return _TOPIC_SETCODE_LABELS[self]


_TOPIC_SETCODE_LABELS: dict[TopicSetcodeEnum, str] = {
    TopicSetcodeEnum.TOPIC: "普通主题",
    TopicSetcodeEnum.CONCEPT: "概念板块",
    TopicSetcodeEnum.STYLE: "风格板块",
    TopicSetcodeEnum.REGION: "地域板块",
    TopicSetcodeEnum.INDUSTRY: "行业板块",
}


class TopicRotationDays(IntEnum):
    """板块轮动统计天数"""
    D5 = 1         # 近5日
    D10 = 2        # 近10日
    D20 = 3        # 近20日
    D30 = 4        # 近30日


class TopicRotationRange(IntEnum):
    """板块轮动每日期范围"""
    TOP10_FLOP10 = 1   # 前后10条
    TOP10 = 2          # 前10条
    TOP20 = 3          # 前20条
    TOP30 = 4          # 前30条
    FLOP20 = 5         # 后20条
    FLOP30 = 6         # 后30条


class TopicCopilotDataType(IntEnum):
    """主题轮动排序类型"""
    CHANGE_PCT = 1        # 涨幅
    LIMIT_UP_COUNT = 2    # 涨停数
    TURNOVER = 3          # 成交额
    MAIN_FORCE_NET = 4    # 主力净额


class HqAction(Enum):
    """行情操作，每个成员包含 entry、req_id、modname。"""
    # 板块行情
    ZT_HQ = ("HQServ.hq_nlp", "200800", "module_misc.dll")
    # 主题轮动
    ZT_ROTATION = ("HQServ.hq_nlp_copilot", "200773", "mod_copilot.dll")

    @property
    def entry(self) -> str:
        return self.value[0]

    @property
    def req_id(self) -> str:
        return self.value[1]

    @property
    def modname(self) -> str:
        return self.value[2]


class ZttzAction(Enum):
    """主题投资操作，每个成员包含 entry（接口入口名）和 req_id（操作码）。"""
    def __init__(self, entry: str, req_id: str):
        self._entry = entry
        self._req_id = req_id

    @property
    def entry(self) -> str:
        return self._entry

    @property
    def req_id(self) -> str:
        return self._req_id

    # 功能：按主题名称搜索（如 `00102` `"有色"` `"0"`）
    ZT_SEARCH = ("CWServ.ph_tdxdatacenter_zttz_zy", "00102")
    # 功能：特色指数列表
    ZT_LIST = ("CWServ.ph_tdxdatacenter_zttz_zy", "00601")
    # 功能：主题热度
    ZT_HOT = ("CWServ.ph_tdxdatacenter_zttz_zy", "00302")
    # 功能：热门主题（领涨板块）
    ZT_HOT_TOPIC = ("CWServ.ph_tdxdatacenter_zttz_zy", "00101")
    # 功能：主题分类（特色指数）
    ZT_CATEGORY = ("CWServ.ph_tdxdatacenter_zttz_zy", "00801")
    # 功能：主题详情
    ZT_DETAIL = ("CWServ.ph_tdxdatacenter_zttz_xqy", "00301")
    # 功能：主题走势
    ZT_TREND = ("CWServ.ph_tdxdatacenter_zttz_xqy_v2_qsid", "00501")
    # 功能：主题关联个股
    ZT_STOCKS = ("CWServ.ph_tdxdatacenter_zttz_xggp", "00901")
    # 功能：新增题材
    ZT_NEW = ("DataAggregation.zttz_xzgn2", "01001")
    # 功能：近期主题事件
    ZT_EVENTS = ("DataAggregation.zttz_jhqz", "00401")
    # 功能：主题轮动列表
    ZT_ROTATION = ("CWServ.ph_tdxdatacenter_zttz_ztld", "001")
    # 功能：交易日历
    ZT_CALENDAR = ("CWServ.ph_tdxdatacenter_zttz_ztld", "002")
