"""奖惩规则库与任务审批。

奖惩闭环：
  孩子提交申请(pending 黄灯) -> 家长输入密码审批 -> 通过则入账 / 驳回则作废。
这样做既能防止孩子误触直接加分，也让“奖励来之不易”。
"""
from datetime import datetime

from database.db import session_scope
from database.models import Account, TaskRequest, TaskRule
from services.bank_service import BankError, BankService

# 3-8 岁预设习惯任务（amount 正=奖励，负=处罚）
DEFAULT_RULES = [
    ("按时完成作业", "📚", 10, "good"),
    ("按时上床睡觉", "🛏️", 8, "good"),
    ("自己整理玩具", "🧸", 5, "good"),
    ("认真刷牙洗脸", "🦷", 3, "good"),
    ("主动阅读 20 分钟", "📖", 8, "good"),
    ("帮家人做家务", "🧹", 5, "good"),
    ("主动说谢谢", "🙇", 3, "good"),
    ("拖延不写作业", "⏰", -15, "bad"),
    ("发脾气摔东西", "😡", -15, "bad"),
    ("说脏话", "🤬", -10, "bad"),
    ("熬夜不肯睡觉", "🌙", -8, "bad"),
]

# 学习激励规则库：默认给一条「斑马英语 2 个金币」，家长可自行增删。
DEFAULT_STUDY_RULES = [
    ("斑马英语", "🦓", 2, "study"),
]

# 常用图标词库：家长录入任务名称时，按关键词自动匹配一个 emoji 图标。
# 顺序即优先级，命中越靠前越优先。
ICON_KEYWORDS = [
    (("作业", "功课", "写作业", "学习"), "📚"),
    (("阅读", "看书", "读书", "绘本"), "📖"),
    (("睡觉", "上床", "早睡", "作息"), "🛏️"),
    (("起床", "早起"), "⏰"),
    (("刷牙", "洗脸", "洗漱"), "🦷"),
    (("洗澡", "沐浴"), "🛁"),
    (("玩具", "整理", "收拾", "收纳"), "🧸"),
    (("家务", "打扫", "扫地", "擦桌", "拖地"), "🧹"),
    (("洗碗", "餐具"), "🍽️"),
    (("做饭", "煮饭", "烹饪", "下厨"), "🍳"),
    (("吃饭", "用餐", "不挑食", "光盘"), "🍚"),
    (("喝水", "饮水"), "🥤"),
    (("运动", "锻炼", "跑步"), "🏃"),
    (("跳绳",), "🤸"),
    (("游泳",), "🏊"),
    (("篮球",), "🏀"),
    (("足球",), "⚽"),
    (("乒乓",), "🏓"),
    (("骑车", "自行车"), "🚲"),
    (("画画", "绘画", "美术"), "🎨"),
    (("钢琴", "弹琴"), "🎹"),
    (("唱歌", "音乐", "唱"), "🎤"),
    (("跳舞", "舞蹈"), "💃"),
    (("书法", "写字", "练字"), "✍️"),
    (("数学", "算数", "口算"), "➗"),
    (("英语", "单词"), "🔤"),
    (("科学", "实验"), "🔬"),
    (("手工", "折纸"), "✂️"),
    (("拼图", "积木", "乐高"), "🧩"),
    (("礼貌", "谢谢", "问好", "打招呼"), "🙇"),
    (("分享", "帮助", "帮忙", "互助"), "🤝"),
    (("诚实", "不说谎", "守信"), "✅"),
    (("守时", "准时"), "⏱️"),
    (("发脾气", "生气", "闹脾气"), "😡"),
    (("打架", "动手"), "🥊"),
    (("脏话", "骂人"), "🤬"),
    (("拖延", "磨蹭", "拖拉"), "⏳"),
    (("熬夜",), "🌙"),
    (("手机", "电视", "游戏", "平板"), "📱"),
    (("乱扔", "乱放", "邋遢"), "🗑️"),
    (("撒谎", "说谎"), "🚫"),
    (("省钱", "存钱", "理财"), "🏦"),
    (("零花钱", "攒钱", "花钱"), "💰"),
    (("上课", "课堂", "培训"), "🏫"),
    (("遛狗", "宠物", "喂狗", "狗"), "🐶"),
    (("浇花", "植物", "种花"), "🌱"),
    (("喂鱼", "养鱼", "动物"), "🐟"),
    (("洗手", "卫生", "干净"), "🧼"),
    (("护眼", "眼睛", "眼保健操"), "👀"),
    (("早餐",), "🥣"),
    (("水果",), "🍎"),
    (("牛奶",), "🥛"),
    (("微笑", "开心", "好心情"), "😊"),
]


class TaskService:
    # ------------------------------------------------------------------ #
    # 规则库
    # ------------------------------------------------------------------ #
    @staticmethod
    def seed_default_rules(session):
        if session.query(TaskRule).count() == 0:
            for title, icon, amount, category in DEFAULT_RULES:
                session.add(TaskRule(title=title, icon=icon, amount=amount, category=category))
        # 学习激励规则库单独幂等补种：老库升级后也能自动补上默认内容。
        if session.query(TaskRule).filter(TaskRule.category == "study").count() == 0:
            for title, icon, amount, category in DEFAULT_STUDY_RULES:
                session.add(TaskRule(title=title, icon=icon, amount=amount, category=category))

    @staticmethod
    def guess_icon(title: str) -> str:
        """根据任务名称的关键词，猜一个合适的 emoji 图标；无匹配返回空串。"""
        text = (title or "").strip()
        if not text:
            return ""
        for keywords, emoji in ICON_KEYWORDS:
            if any(k in text for k in keywords):
                return emoji
        return ""

    @staticmethod
    def list_rules(only_enabled: bool = True, category: str | None = None):
        with session_scope() as s:
            q = s.query(TaskRule)
            if only_enabled:
                q = q.filter(TaskRule.enabled.is_(True))
            if category:
                q = q.filter(TaskRule.category == category)
            return q.order_by(TaskRule.category, TaskRule.id).all()

    @staticmethod
    def add_rule(title: str, icon: str, amount: float, category: str = "good"):
        with session_scope() as s:
            s.add(TaskRule(title=title, icon=icon or "⭐", amount=float(amount), category=category))

    @staticmethod
    def update_rule(rule_id: int, title: str, icon: str, amount: float, category: str):
        with session_scope() as s:
            rule = s.get(TaskRule, rule_id)
            if rule:
                rule.title = title
                rule.icon = icon
                rule.amount = float(amount)
                rule.category = category

    @staticmethod
    def delete_rule(rule_id: int):
        with session_scope() as s:
            rule = s.get(TaskRule, rule_id)
            if rule:
                s.delete(rule)

    @staticmethod
    def toggle_rule(rule_id: int):
        with session_scope() as s:
            rule = s.get(TaskRule, rule_id)
            if rule:
                rule.enabled = not rule.enabled

    # ------------------------------------------------------------------ #
    # 任务申请与审批
    # ------------------------------------------------------------------ #
    @staticmethod
    def submit_request(account_id: int, rule_id: int) -> int:
        """孩子提交任务申请，生成一条 pending 记录（不直接入账）。"""
        with session_scope() as s:
            rule = s.get(TaskRule, rule_id)
            if rule is None or not rule.enabled:
                raise BankError("该任务不存在或已停用")
            pending = (
                s.query(TaskRequest)
                .filter(
                    TaskRequest.account_id == account_id,
                    TaskRequest.rule_id == rule_id,
                    TaskRequest.status == "pending",
                )
                .first()
            )
            if pending:
                raise BankError("这个任务已经提交过了，等待家长确认哦")

            req = TaskRequest(
                account_id=account_id,
                rule_id=rule_id,
                title=rule.title,
                amount=rule.amount,
                status="pending",
            )
            s.add(req)
            s.flush()
            return req.id

    @staticmethod
    def list_requests(status: str | None = None, account_id: int | None = None, limit: int = 100):
        with session_scope() as s:
            q = s.query(TaskRequest)
            if status:
                q = q.filter(TaskRequest.status == status)
            if account_id:
                q = q.filter(TaskRequest.account_id == account_id)
            return (
                q.order_by(TaskRequest.status, TaskRequest.created_at.desc())
                .limit(limit)
                .all()
            )

    @classmethod
    def approve_request(cls, request_id: int, reviewer: str = "家长") -> int:
        """审批通过：正式触发入账（奖励）或扣款（处罚）。"""
        with session_scope() as s:
            req = s.get(TaskRequest, request_id)
            if req is None:
                raise BankError("该申请不存在")
            if req.status != "pending":
                raise BankError("该申请已被处理")
            account_id, amount, title = req.account_id, req.amount, req.title
            req.status = "approved"
            req.reviewed_at = datetime.now()

        if amount >= 0:
            tx_id = BankService.reward(account_id, amount, f"任务通过：{title}", reviewer)
        else:
            tx_id = BankService.penalty(account_id, amount, f"违规记录：{title}", reviewer)
        return tx_id

    @staticmethod
    def reject_request(request_id: int):
        with session_scope() as s:
            req = s.get(TaskRequest, request_id)
            if req is None:
                raise BankError("该申请不存在")
            if req.status != "pending":
                raise BankError("该申请已被处理")
            req.status = "rejected"
            req.reviewed_at = datetime.now()

    @staticmethod
    def pending_count() -> int:
        with session_scope() as s:
            return s.query(TaskRequest).filter(TaskRequest.status == "pending").count()

    @staticmethod
    def kid_requests(account_id: int, limit: int = 20):
        with session_scope() as s:
            return (
                s.query(TaskRequest)
                .filter(TaskRequest.account_id == account_id)
                .order_by(TaskRequest.created_at.desc())
                .limit(limit)
                .all()
            )

    @staticmethod
    def list_kids():
        from sqlalchemy.orm import joinedload
        with session_scope() as s:
            return s.query(Account).options(
                joinedload(Account.investments),
                joinedload(Account.holdings)
            ).filter(Account.role == "kid").order_by(Account.id).all()
