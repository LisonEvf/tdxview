"""ICFQS 统一客户端 — 组合 hq、zttz、lhb、mrfp 子客户端。"""
from .icfqs_client.hq_client import HqClient
from .icfqs_client.lhb_client import LhbClient
from .icfqs_client.mrfp_client import MrfpClient
from .icfqs_client.zttz_client import ZttzClient
from .baseWebClient import ICFQS_TQL_DEFAULT_HOST


class IcfqsClient:
    """ICFQS 统一客户端，按业务域暴露子客户端。

    示例：icfqs_client.hq.get_topics_rotation()、icfqs_client.zttz.get_topic_list()、icfqs_client.lhb.get_detail()、icfqs_client.mrfp.get_base()。
    """

    def __init__(self, host: str = "", fakedb_root: str = "/tmp") -> None:
        self._tql_host = host or ICFQS_TQL_DEFAULT_HOST
        self._fakedb_root = fakedb_root
        self._hq: HqClient | None = None
        self._zttz: ZttzClient | None = None
        self._lhb: LhbClient | None = None
        self._mrfp: MrfpClient | None = None

    @property
    def hq(self) -> HqClient:
        """行情客户端 — 获取板块轮动、个股行情等实时/历史数据。"""
        if self._hq is None:
            self._hq = HqClient(host=self._tql_host)
        return self._hq

    @property
    def zttz(self) -> ZttzClient:
        """主题投资客户端 — 查询主题列表、主题成分股、主题轮动等。"""
        if self._zttz is None:
            self._zttz = ZttzClient(host=self._tql_host, fakedb_root=self._fakedb_root)
        return self._zttz

    @property
    def lhb(self) -> LhbClient:
        """龙虎榜客户端 — 查询个股龙虎榜详情、营业部榜单、游资动向。"""
        if self._lhb is None:
            self._lhb = LhbClient()
        return self._lhb

    @property
    def mrfp(self) -> MrfpClient:
        """每日复盘客户端 — 获取今日盘面热度、涨跌分布、涨停分析、热点概览等。"""
        if self._mrfp is None:
            self._mrfp = MrfpClient()
        return self._mrfp

