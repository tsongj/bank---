"""抽奖服务：奖项管理、概率自动调节、随机抽奖。

核心规则：
1. 所有 enabled 奖项的概率之和必须为 1；
2. 修改某一项概率时，其余 enabled 项按原比例自动缩放，使总和回到 1；
3. 抽奖按概率加权随机选取一个奖项，并执行对应的奖励/处罚入账。
"""
import random
import re
from datetime import datetime

from database.db import session_scope
from database.models import LotteryItem, SystemConfig, Transaction, TxType
from services.bank_service import BankError, BankService

# 奖项名称智能解析：从名称里识别金币增减
#   「奖励10金币」「获得 5 币」「加5币」「中奖8币」 → 加币（正）
#   「扣5币」「减 5 币」「罚款10币」「惩罚5币」      → 扣币（负）
#   其余（无关键词，如「小鱼一袋」「谢谢参与」）      → 0
_AMOUNT_RE = re.compile(
    r"(奖励|获得|得到|中奖|中了|赠送|送|赢|加|扣除|扣|减|惩罚|罚款|罚|没收|丢失)"
    r"\s*(\d+(?:\.\d+)?)"
)
_PENALTY_WORDS = {"扣除", "扣", "减", "惩罚", "罚款", "罚", "没收", "丢失"}

# 独立的高质量随机源，避免被子进程 / 库调用 random.seed 影响
_rand = random.SystemRandom()

# 默认奖项（首次运行时写入，等概率）
DEFAULT_LOTTERY = [
    ("奖励 5 币", "🎁", 5, "reward"),
    ("奖励 10 币", "🎉", 10, "reward"),
    ("奖励 20 币", "🎊", 20, "reward"),
    ("扣 5 币", "💸", -5, "penalty"),
    ("扣 10 币", "😢", -10, "penalty"),
    ("谢谢参与", "🍀", 0, "reward"),
]


class LotteryService:
    # ------------------------------------------------------------------ #
    # 初始化
    # ------------------------------------------------------------------ #
    @staticmethod
    def seed_default_lottery(session):
        """首次运行写入默认奖项和配置，等概率。"""
        # 写入抽奖单价配置
        if not session.query(SystemConfig).filter_by(key="lottery_cost").first():
            session.add(SystemConfig(key="lottery_cost", value="10.0"))
        # 写入抽奖单价币种（coin 金币 / cny 人民币）
        if not session.query(SystemConfig).filter_by(key="lottery_cost_currency").first():
            session.add(SystemConfig(key="lottery_cost_currency", value="coin"))
        # 抽奖功能开关（1 开启 / 0 关闭），关闭后孩子端不显示抽奖
        if not session.query(SystemConfig).filter_by(key="lottery_enabled").first():
            session.add(SystemConfig(key="lottery_enabled", value="1"))
        # 每月抽奖次数上限（0 表示不限制），由家长端调整
        if not session.query(SystemConfig).filter_by(key="lottery_monthly_limit").first():
            session.add(SystemConfig(key="lottery_monthly_limit", value="0"))

        if session.query(LotteryItem).count() > 0:
            return
        n = len(DEFAULT_LOTTERY)
        for title, icon, amount, category in DEFAULT_LOTTERY:
            session.add(
                LotteryItem(
                    title=title,
                    icon=icon,
                    amount=amount,
                    category=category,
                    probability=round(1.0 / n, 4),
                    enabled=True,
                )
            )

    # ------------------------------------------------------------------ #
    # 查询
    # ------------------------------------------------------------------ #
    @staticmethod
    def list_items(only_enabled: bool = False):
        with session_scope() as s:
            q = s.query(LotteryItem)
            if only_enabled:
                q = q.filter(LotteryItem.enabled.is_(True))
            return q.order_by(LotteryItem.id).all()

    @staticmethod
    def get_item(item_id: int):
        with session_scope() as s:
            return s.get(LotteryItem, item_id)

    # ------------------------------------------------------------------ #
    # 新增 / 删除
    # ------------------------------------------------------------------ #
    @staticmethod
    def add_item(title: str, icon: str, amount: float, category: str = "reward"):
        """新增奖项，默认给 0 概率，由 normalize 分配。"""
        with session_scope() as s:
            item = LotteryItem(
                title=title,
                icon=icon or "🎁",
                amount=float(amount),
                category=category,
                probability=0.0,
                enabled=True,
            )
            s.add(item)
            s.flush()
            LotteryService._normalize(s)

    @staticmethod
    def delete_item(item_id: int):
        with session_scope() as s:
            item = s.get(LotteryItem, item_id)
            if item:
                s.delete(item)
                s.flush()
                LotteryService._normalize(s)

    @staticmethod
    def toggle_item(item_id: int):
        with session_scope() as s:
            item = s.get(LotteryItem, item_id)
            if item:
                item.enabled = not item.enabled
                s.flush()
                LotteryService._normalize(s)

    @staticmethod
    def update_item(item_id: int, title: str, icon: str, amount: float, category: str):
        with session_scope() as s:
            item = s.get(LotteryItem, item_id)
            if item:
                item.title = title
                item.icon = icon
                item.amount = float(amount)
                item.category = category

    # ------------------------------------------------------------------ #
    # 概率调节
    # ------------------------------------------------------------------ #
    @staticmethod
    def update_probability(item_id: int, new_prob: float):
        """修改某一项概率，其余 enabled 项按比例自动缩放使总和为 1。"""
        new_prob = float(new_prob)
        if new_prob < 0:
            new_prob = 0.0
        if new_prob > 1:
            new_prob = 1.0

        with session_scope() as s:
            target = s.get(LotteryItem, item_id)
            if target is None:
                return
            items = s.query(LotteryItem).filter(LotteryItem.enabled.is_(True)).all()
            if target not in items:
                # 目标项未启用，先启用它
                target.enabled = True
                items.append(target)

            others = [it for it in items if it.id != target.id]
            old_others_sum = sum(it.probability for it in others)

            # 目标项设为新概率
            target.probability = round(new_prob, 4)
            remaining = round(1.0 - target.probability, 4)

            if not others:
                # 只有一项，强制为 1
                target.probability = 1.0
                return

            if old_others_sum <= 0:
                # 其余项原来概率都是 0，平均分配剩余
                share = round(remaining / len(others), 4)
                for it in others:
                    it.probability = share
            else:
                # 按原比例缩放
                for it in others:
                    it.probability = round(it.probability / old_others_sum * remaining, 4)

            LotteryService._normalize(s)

    @staticmethod
    def _normalize(session):
        """归一化所有 enabled 项的概率，使总和精确为 1。

        用「最大余额法」分摊舍入误差，等概率时各项依旧保持相等，
        不会让某一项独吞误差而变得不公平。
        """
        items = (
            session.query(LotteryItem)
            .filter(LotteryItem.enabled.is_(True))
            .order_by(LotteryItem.id)
            .all()
        )
        if not items:
            return

        weights = [max(0.0, float(it.probability)) for it in items]
        total = sum(weights)
        if total <= 0:
            weights = [1.0] * len(items)
            total = float(len(items))

        # 以 1/10000 为单位取整，再把余数补给小数部分最大的项
        scaled = [w / total * 10000 for w in weights]
        units = [int(x) for x in scaled]
        remainder = 10000 - sum(units)
        if remainder:
            order = sorted(
                range(len(items)),
                key=lambda i: scaled[i] - units[i],
                reverse=remainder > 0,
            )
            for k in range(abs(remainder)):
                units[order[k % len(order)]] += 1 if remainder > 0 else -1

        for it, u in zip(items, units):
            it.probability = round(max(0, u) / 10000.0, 4)

    @staticmethod
    def reset_equal_probability():
        """一键恢复所有 enabled 项为等概率。"""
        with session_scope() as s:
            items = (
                s.query(LotteryItem)
                .filter(LotteryItem.enabled.is_(True))
                .all()
            )
            if not items:
                return
            share = 1.0 / len(items)
            for it in items:
                it.probability = share
            LotteryService._normalize(s)

    # ------------------------------------------------------------------ #
    # 抽奖
    # ------------------------------------------------------------------ #
    @staticmethod
    def _reward_from_title(title: str) -> float:
        """从奖项名称智能解析金币增减。

        「奖励10金币」「获得 5 币」「加5币」→ 正数（加币）；
        「扣5币」「减 5 币」「罚款10币」→ 负数（扣币）；
        其余奖项（如「小鱼一袋」「谢谢参与」）→ 0。
        """
        for match in _AMOUNT_RE.finditer(title or ""):
            word, num = match.group(1), float(match.group(2))
            return -num if word in _PENALTY_WORDS else num
        return 0.0

    @staticmethod
    def draw() -> LotteryItem | None:
        """按概率加权随机抽取一个奖项。

        - 所有奖项概率相同时，直接等概率随机，保证绝对公平；
        - 概率不同时，按各自权重加权随机（权重为 0 的项不会被抽到）。
        """
        with session_scope() as s:
            items = (
                s.query(LotteryItem)
                .filter(LotteryItem.enabled.is_(True))
                .order_by(LotteryItem.id)
                .all()
            )
            if not items:
                return None

            probs = [max(0.0, float(it.probability)) for it in items]
            total = sum(probs)
            if total <= 0:
                # 兜底：全部为 0 时等概率
                chosen = _rand.choice(items)
            elif max(probs) - min(probs) <= 1e-3:
                # 等概率：均匀随机，不受浮点误差影响
                chosen = _rand.choice(items)
            else:
                chosen = _rand.choices(items, weights=probs, k=1)[0]

            # 返回一个脱离 session 的副本（取关键字段）
            # 金币数量由奖项名称决定：仅「奖励 X 金币」加币，其余为 0
            return {
                "id": chosen.id,
                "title": chosen.title,
                "icon": chosen.icon,
                "amount": LotteryService._reward_from_title(chosen.title),
                "category": chosen.category,
                "probability": chosen.probability,
            }

    @staticmethod
    def get_cost() -> float:
        """获取抽奖单价（金币）。"""
        with session_scope() as s:
            cfg = s.get(SystemConfig, "lottery_cost")
            return float(cfg.value) if cfg else 10.0  # 默认 10 币

    @staticmethod
    def set_cost(cost: float):
        """设置抽奖单价。"""
        with session_scope() as s:
            cfg = s.get(SystemConfig, "lottery_cost")
            if not cfg:
                cfg = SystemConfig(key="lottery_cost", value=str(float(cost)))
                s.add(cfg)
            else:
                cfg.value = str(float(cost))

    @staticmethod
    def get_cost_currency() -> str:
        """获取抽奖单价币种：coin 金币 / cny 人民币。"""
        with session_scope() as s:
            cfg = s.get(SystemConfig, "lottery_cost_currency")
            return cfg.value if cfg else "coin"

    @staticmethod
    def set_cost_currency(currency: str):
        """设置抽奖单价币种。"""
        with session_scope() as s:
            cfg = s.get(SystemConfig, "lottery_cost_currency")
            if not cfg:
                s.add(SystemConfig(key="lottery_cost_currency", value=currency))
            else:
                cfg.value = currency

    @staticmethod
    def get_enabled() -> bool:
        """抽奖功能是否对孩子端开放（家长用眼睛开关控制）。"""
        with session_scope() as s:
            cfg = s.get(SystemConfig, "lottery_enabled")
            return True if cfg is None else cfg.value != "0"

    @staticmethod
    def set_enabled(enabled: bool):
        """开启 / 关闭抽奖功能。"""
        with session_scope() as s:
            value = "1" if enabled else "0"
            cfg = s.get(SystemConfig, "lottery_enabled")
            if not cfg:
                s.add(SystemConfig(key="lottery_enabled", value=value))
            else:
                cfg.value = value

    @staticmethod
    def get_monthly_limit() -> int:
        """每月抽奖次数上限；0 表示不限制。"""
        with session_scope() as s:
            cfg = s.get(SystemConfig, "lottery_monthly_limit")
            try:
                return int(float(cfg.value)) if cfg else 0
            except (TypeError, ValueError):
                return 0

    @staticmethod
    def set_monthly_limit(limit: int):
        """设置每月抽奖次数上限（0 表示不限制）。"""
        value = str(max(0, int(limit)))
        with session_scope() as s:
            cfg = s.get(SystemConfig, "lottery_monthly_limit")
            if not cfg:
                s.add(SystemConfig(key="lottery_monthly_limit", value=value))
            else:
                cfg.value = value

    @staticmethod
    def monthly_draw_count(account_id: int) -> int:
        """统计本自然月内该账户的抽奖次数（按抽奖扣费流水计数）。"""
        now = datetime.now()
        start = datetime(now.year, now.month, 1)
        end = datetime(now.year + 1, 1, 1) if now.month == 12 else datetime(now.year, now.month + 1, 1)
        with session_scope() as s:
            return (
                s.query(Transaction)
                .filter(
                    Transaction.account_id == account_id,
                    Transaction.type == TxType.LOTTERY,
                    Transaction.created_at >= start,
                    Transaction.created_at < end,
                )
                .count()
            )

    @staticmethod
    def deduct_cost(account_id: int, operator: str = "抽奖"):
        """按设定的币种扣除抽奖费用。"""
        cost = LotteryService.get_cost()
        if cost <= 0:
            return
        currency = LotteryService.get_cost_currency()
        BankService.penalty(account_id, cost, "抽奖扣费", operator, currency=currency, tx_type=TxType.LOTTERY)

    @staticmethod
    def apply_draw(account_id: int, item: dict, operator: str = "抽奖"):
        """把抽中的奖项执行入账（奖励或扣款）。"""
        amount = item["amount"]
        if amount > 0:
            BankService.reward(account_id, amount, f"抽奖中奖：{item['title']}", operator)
        elif amount < 0:
            BankService.penalty(account_id, abs(amount), f"抽奖惩罚：{item['title']}", operator)
        # amount == 0 时为“谢谢参与”，无需入账
        return amount
