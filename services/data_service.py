"""数据导入 / 导出服务。

目的：把整套数据库（账户、流水、规则、奖品、理财、股票等）序列化到一个 JSON 文件，
便于在不同设备 / 不同安装之间备份与同步。

设计要点：
1. 导出时保留原 id，方便人工核对；
2. 导入时采用 "合并" 策略：
   - 账户按 (name, role) 匹配，已存在则复用并建立 id 映射；
   - 规则按 title、奖品按 name、股票按 code、理财按 code 等自然键去重；
   - 流水 / 申请 / 持仓 等明细按 (账户映射后, 金额, 类型, 原因, 时间) 去重，避免重复入账；
3. 所有写操作在一个事务中完成，失败整体回滚。
"""
import json
from datetime import datetime

from database.db import session_scope
from database.models import (
    Account,
    CurrencyRate,
    Deposit,
    DepositProduct,
    FundHolding,
    FundNavHistory,
    FundProduct,
    FxTrade,
    Investment,
    InvestmentRequest,
    LoanRequest,
    Stock,
    StockGrade,
    StockHolding,
    StockTrade,
    TaskRequest,
    TaskRule,
    Transaction,
    WishItem,
)

EXPORT_VERSION = "1.0"


# --------------------------------------------------------------------------- #
# 通用：ORM <-> dict
# --------------------------------------------------------------------------- #
def _to_dict(obj) -> dict:
    """把一个 SQLAlchemy 实例转成可 JSON 序列化的 dict。"""
    d = {}
    for col in obj.__table__.columns:
        v = getattr(obj, col.name)
        if isinstance(v, datetime):
            v = v.isoformat()
        d[col.name] = v
    return d


def _parse_dt(value):
    """把字符串还原成 datetime，兼容 None / 已是 datetime。"""
    if value is None or isinstance(value, datetime):
        return value
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def _clean_kwargs(model_cls, data: dict) -> dict:
    """只保留模型表里存在的列，去掉 id（由数据库自增分配）。"""
    valid = {c.name for c in model_cls.__table__.columns}
    return {k: v for k, v in data.items() if k in valid and k != "id"}


def _apply_balance_delta(acc, currency: str, sub_account: str, amount) -> None:
    """把一笔新导入流水的金额增量累加到账户对应余额字段。

    Account.balance 等只是流水累加的缓存，导入新流水时必须同步更新缓存，
    否则会出现“有流水但总余额不变”的问题。真实世界账户（real_balance）不属于
    流水体系（其变动不写独立流水），因此这里不处理。
    """
    if not amount:
        return
    if sub_account == "welfare":
        acc.welfare_balance = round((acc.welfare_balance or 0.0) + amount, 2)
    elif sub_account == "loan":
        acc.loan_balance = round((acc.loan_balance or 0.0) + amount, 2)
    elif currency == "cny":
        acc.cny_balance = round((acc.cny_balance or 0.0) + amount, 2)
    else:
        acc.balance = round((acc.balance or 0.0) + amount, 2)


# --------------------------------------------------------------------------- #
# 导出
# --------------------------------------------------------------------------- #
class DataService:
    @staticmethod
    def _build_payload() -> dict:
        """把全部业务表读出来组成一个可序列化的 dict。"""
        with session_scope() as s:
            return {
                "version": EXPORT_VERSION,
                "exported_at": datetime.now().isoformat(),
                "accounts": [_to_dict(a) for a in s.query(Account).order_by(Account.id).all()],
                "transactions": [_to_dict(t) for t in s.query(Transaction).order_by(Transaction.id).all()],
                "task_rules": [_to_dict(r) for r in s.query(TaskRule).order_by(TaskRule.id).all()],
                "task_requests": [_to_dict(r) for r in s.query(TaskRequest).order_by(TaskRequest.id).all()],
                "wish_items": [_to_dict(w) for w in s.query(WishItem).order_by(WishItem.id).all()],
                "deposits": [_to_dict(d) for d in s.query(Deposit).order_by(Deposit.id).all()],
                "investments": [_to_dict(i) for i in s.query(Investment).order_by(Investment.id).all()],
                "investment_requests": [_to_dict(i) for i in s.query(InvestmentRequest).order_by(InvestmentRequest.id).all()],
                "loan_requests": [_to_dict(i) for i in s.query(LoanRequest).order_by(LoanRequest.id).all()],
                "deposit_products": [_to_dict(d) for d in s.query(DepositProduct).order_by(DepositProduct.id).all()],
                "fund_products": [_to_dict(f) for f in s.query(FundProduct).order_by(FundProduct.id).all()],
                "fund_holdings": [_to_dict(f) for f in s.query(FundHolding).order_by(FundHolding.id).all()],
                "fund_nav_histories": [_to_dict(f) for f in s.query(FundNavHistory).order_by(FundNavHistory.id).all()],
                "currency_rates": [_to_dict(c) for c in s.query(CurrencyRate).order_by(CurrencyRate.id).all()],
                "fx_trades": [_to_dict(f) for f in s.query(FxTrade).order_by(FxTrade.id).all()],
                "stocks": [_to_dict(st) for st in s.query(Stock).order_by(Stock.id).all()],
                "stock_holdings": [_to_dict(st) for st in s.query(StockHolding).order_by(StockHolding.id).all()],
                "stock_grades": [_to_dict(st) for st in s.query(StockGrade).order_by(StockGrade.id).all()],
                "stock_trades": [_to_dict(st) for st in s.query(StockTrade).order_by(StockTrade.id).all()],
            }

    @staticmethod
    def export_text() -> tuple[str, dict]:
        """把全部业务表导出为 JSON 文本。返回 (文本, 各表条数统计)。"""
        payload = DataService._build_payload()
        text = json.dumps(payload, ensure_ascii=False, indent=2)
        stats = {k: len(v) for k, v in payload.items() if isinstance(v, list)}
        return text, stats

    @staticmethod
    def export_all(filepath: str) -> dict:
        """把全部业务表导出到 filepath（JSON）。返回统计信息。"""
        text, stats = DataService.export_text()
        with open(filepath, "w", encoding="utf-8") as f:
            f.write(text)
        return stats

    # ------------------------------------------------------------------ #
    # 导入（合并策略）
    # ------------------------------------------------------------------ #
    @staticmethod
    def import_all(filepath: str) -> dict:
        """从 JSON 文件合并导入。返回各表新增条数统计。"""
        with open(filepath, "r", encoding="utf-8") as f:
            text = f.read()
        return DataService.import_text(text)

    @staticmethod
    def import_text(text: str) -> dict:
        """从 JSON 文本合并导入。返回各表新增条数统计。"""
        payload = json.loads(text)

        stats = {}
        with session_scope() as s:
            # ---- 1. 账户：按 (name, role) 匹配 ----
            acc_map = {}  # old_id -> new_id
            acc_is_new = {}  # old_id -> 是否为本次新建（新建账户余额已来自文件快照）
            existing_acc = {(a.name, a.role): a for a in s.query(Account).all()}
            added = 0
            for item in payload.get("accounts", []):
                key = (item.get("name"), item.get("role"))
                if key in existing_acc:
                    acc_map[item["id"]] = existing_acc[key].id
                    acc_is_new[item["id"]] = False
                else:
                    kw = _clean_kwargs(Account, item)
                    kw["created_at"] = _parse_dt(kw.get("created_at"))
                    acc = Account(**kw)
                    s.add(acc)
                    s.flush()
                    acc_map[item["id"]] = acc.id
                    acc_is_new[item["id"]] = True
                    added += 1
            stats["accounts"] = added

            # ---- 2. 规则库：按 title 匹配 ----
            rule_map = {}
            existing_rules = {r.title: r for r in s.query(TaskRule).all()}
            added = 0
            for item in payload.get("task_rules", []):
                title = item.get("title")
                if title in existing_rules:
                    rule_map[item["id"]] = existing_rules[title].id
                else:
                    kw = _clean_kwargs(TaskRule, item)
                    obj = TaskRule(**kw)
                    s.add(obj)
                    s.flush()
                    rule_map[item["id"]] = obj.id
                    added += 1
            stats["task_rules"] = added

            # ---- 3. 心愿商品：按 name 匹配 ----
            wish_map = {}
            existing_wishes = {w.name: w for w in s.query(WishItem).all()}
            added = 0
            for item in payload.get("wish_items", []):
                name = item.get("name")
                if name in existing_wishes:
                    wish_map[item["id"]] = existing_wishes[name].id
                else:
                    kw = _clean_kwargs(WishItem, item)
                    obj = WishItem(**kw)
                    s.add(obj)
                    s.flush()
                    wish_map[item["id"]] = obj.id
                    added += 1
            stats["wish_items"] = added

            # ---- 4. 定期产品：按 title 匹配 ----
            dp_map = {}
            existing_dp = {d.title: d for d in s.query(DepositProduct).all()}
            added = 0
            for item in payload.get("deposit_products", []):
                title = item.get("title")
                if title in existing_dp:
                    dp_map[item["id"]] = existing_dp[title].id
                else:
                    kw = _clean_kwargs(DepositProduct, item)
                    obj = DepositProduct(**kw)
                    s.add(obj)
                    s.flush()
                    dp_map[item["id"]] = obj.id
                    added += 1
            stats["deposit_products"] = added

            # ---- 5. 股票：按 code 匹配 ----
            stock_map = {}
            existing_stocks = {st.code: st for st in s.query(Stock).all()}
            added = 0
            for item in payload.get("stocks", []):
                code = item.get("code")
                if code in existing_stocks:
                    stock_map[item["id"]] = existing_stocks[code].id
                else:
                    kw = _clean_kwargs(Stock, item)
                    kw["created_at"] = _parse_dt(kw.get("created_at"))
                    obj = Stock(**kw)
                    s.add(obj)
                    s.flush()
                    stock_map[item["id"]] = obj.id
                    added += 1
            stats["stocks"] = added

            # ---- 6. 理财产品：按 code 匹配 ----
            fund_map = {}
            existing_funds = {f.code: f for f in s.query(FundProduct).all()}
            added = 0
            for item in payload.get("fund_products", []):
                code = item.get("code")
                if code in existing_funds:
                    fund_map[item["id"]] = existing_funds[code].id
                else:
                    kw = _clean_kwargs(FundProduct, item)
                    kw["created_at"] = _parse_dt(kw.get("created_at"))
                    obj = FundProduct(**kw)
                    s.add(obj)
                    s.flush()
                    fund_map[item["id"]] = obj.id
                    added += 1
            stats["fund_products"] = added

            # ---- 7. 流水：按 (账户, 金额, 类型, 原因, 时间) 去重 ----
            existing_tx = {
                (t.account_id, t.amount, t.type, t.reason or "", t.created_at)
                for t in s.query(Transaction).all()
            }
            added = 0
            for item in payload.get("transactions", []):
                old_aid = item.get("account_id")
                new_aid = acc_map.get(old_aid)
                if new_aid is None:
                    continue
                created_at = _parse_dt(item.get("created_at"))
                key = (new_aid, item.get("amount"), item.get("type"), item.get("reason") or "", created_at)
                if key in existing_tx:
                    continue
                kw = _clean_kwargs(Transaction, item)
                kw["account_id"] = new_aid
                kw["created_at"] = created_at
                s.add(Transaction(**kw))
                existing_tx.add(key)
                added += 1
                # 账户是本次新建的，其余额已按文件快照写入，避免重复累加；
                # 账户为既有账户时，把新流水金额同步累加到余额缓存，保证
                # “有流水则总余额随之变化”。
                if not acc_is_new.get(old_aid, False):
                    acc = s.get(Account, new_aid)
                    if acc is not None:
                        _apply_balance_delta(
                            acc,
                            item.get("currency", "coin"),
                            item.get("sub_account", "main"),
                            item.get("amount", 0.0),
                        )
            stats["transactions"] = added

            # ---- 8. 任务申请：按 (账户, 规则, 标题, 状态, 时间) 去重 ----
            existing_req = {
                (r.account_id, r.rule_id, r.title, r.status, r.created_at)
                for r in s.query(TaskRequest).all()
            }
            added = 0
            for item in payload.get("task_requests", []):
                old_aid = item.get("account_id")
                new_aid = acc_map.get(old_aid)
                if new_aid is None:
                    continue
                old_rid = item.get("rule_id")
                new_rid = rule_map.get(old_rid) if old_rid is not None else None
                created_at = _parse_dt(item.get("created_at"))
                key = (new_aid, new_rid, item.get("title", ""), item.get("status"), created_at)
                if key in existing_req:
                    continue
                kw = _clean_kwargs(TaskRequest, item)
                kw["account_id"] = new_aid
                kw["rule_id"] = new_rid
                kw["created_at"] = created_at
                kw["reviewed_at"] = _parse_dt(kw.get("reviewed_at"))
                s.add(TaskRequest(**kw))
                existing_req.add(key)
                added += 1
            stats["task_requests"] = added

            # ---- 9. 定期存款：按 (账户, 金额, 开始时间) 去重 ----
            existing_dep = {
                (d.account_id, d.amount, d.start_at) for d in s.query(Deposit).all()
            }
            added = 0
            for item in payload.get("deposits", []):
                old_aid = item.get("account_id")
                new_aid = acc_map.get(old_aid)
                if new_aid is None:
                    continue
                start_at = _parse_dt(item.get("start_at"))
                key = (new_aid, item.get("amount"), start_at)
                if key in existing_dep:
                    continue
                kw = _clean_kwargs(Deposit, item)
                kw["account_id"] = new_aid
                kw["start_at"] = start_at
                kw["mature_at"] = _parse_dt(kw.get("mature_at"))
                s.add(Deposit(**kw))
                existing_dep.add(key)
                added += 1
            stats["deposits"] = added

            # ---- 10. 投资记录：按 (账户, 金额, 用途, 时间) 去重 ----
            existing_inv = {
                (i.account_id, i.amount, i.purpose or "", i.invested_at)
                for i in s.query(Investment).all()
            }
            added = 0
            for item in payload.get("investments", []):
                old_aid = item.get("account_id")
                new_aid = acc_map.get(old_aid)
                if new_aid is None:
                    continue
                invested_at = _parse_dt(item.get("invested_at"))
                key = (new_aid, item.get("amount"), item.get("purpose") or "", invested_at)
                if key in existing_inv:
                    continue
                kw = _clean_kwargs(Investment, item)
                kw["account_id"] = new_aid
                kw["invested_at"] = invested_at
                kw["created_at"] = _parse_dt(kw.get("created_at"))
                s.add(Investment(**kw))
                existing_inv.add(key)
                added += 1
            stats["investments"] = added

            # ---- 11. 投资申请 ----
            existing_ireq = {
                (r.account_id, r.amount, r.purpose, r.status, r.created_at)
                for r in s.query(InvestmentRequest).all()
            }
            added = 0
            for item in payload.get("investment_requests", []):
                old_aid = item.get("account_id")
                new_aid = acc_map.get(old_aid)
                if new_aid is None:
                    continue
                created_at = _parse_dt(item.get("created_at"))
                key = (new_aid, item.get("amount"), item.get("purpose"), item.get("status"), created_at)
                if key in existing_ireq:
                    continue
                kw = _clean_kwargs(InvestmentRequest, item)
                kw["account_id"] = new_aid
                kw["created_at"] = created_at
                kw["reviewed_at"] = _parse_dt(kw.get("reviewed_at"))
                s.add(InvestmentRequest(**kw))
                existing_ireq.add(key)
                added += 1
            stats["investment_requests"] = added

            # ---- 11b. 贷款申请 ----
            existing_lreq = {
                (r.account_id, r.request_type, r.amount, r.status, r.created_at)
                for r in s.query(LoanRequest).all()
            }
            added = 0
            for item in payload.get("loan_requests", []):
                old_aid = item.get("account_id")
                new_aid = acc_map.get(old_aid)
                if new_aid is None:
                    continue
                created_at = _parse_dt(item.get("created_at"))
                key = (new_aid, item.get("request_type"), item.get("amount"), item.get("status"), created_at)
                if key in existing_lreq:
                    continue
                kw = _clean_kwargs(LoanRequest, item)
                kw["account_id"] = new_aid
                kw["created_at"] = created_at
                kw["reviewed_at"] = _parse_dt(kw.get("reviewed_at"))
                kw["due_at"] = _parse_dt(kw.get("due_at"))
                s.add(LoanRequest(**kw))
                existing_lreq.add(key)
                added += 1
            stats["loan_requests"] = added

            # ---- 12. 汇率快照：按时间去重 ----
            existing_rate = {r.created_at for r in s.query(CurrencyRate).all()}
            added = 0
            for item in payload.get("currency_rates", []):
                created_at = _parse_dt(item.get("created_at"))
                if created_at in existing_rate:
                    continue
                kw = _clean_kwargs(CurrencyRate, item)
                kw["created_at"] = created_at
                s.add(CurrencyRate(**kw))
                existing_rate.add(created_at)
                added += 1
            stats["currency_rates"] = added

            # ---- 13. 外汇交易 ----
            existing_fx = {
                (t.account_id, t.direction, t.coin_amount, t.rate, t.created_at)
                for t in s.query(FxTrade).all()
            }
            added = 0
            for item in payload.get("fx_trades", []):
                old_aid = item.get("account_id")
                new_aid = acc_map.get(old_aid)
                if new_aid is None:
                    continue
                created_at = _parse_dt(item.get("created_at"))
                key = (new_aid, item.get("direction"), item.get("coin_amount"), item.get("rate"), created_at)
                if key in existing_fx:
                    continue
                kw = _clean_kwargs(FxTrade, item)
                kw["account_id"] = new_aid
                kw["created_at"] = created_at
                s.add(FxTrade(**kw))
                existing_fx.add(key)
                added += 1
            stats["fx_trades"] = added

            # ---- 14. 股票持仓：按 (账户, 股票) 匹配 ----
            existing_hold = {(h.account_id, h.stock_id): h for h in s.query(StockHolding).all()}
            added = 0
            for item in payload.get("stock_holdings", []):
                old_aid = item.get("account_id")
                new_aid = acc_map.get(old_aid)
                old_sid = item.get("stock_id")
                new_sid = stock_map.get(old_sid)
                if new_aid is None or new_sid is None:
                    continue
                key = (new_aid, new_sid)
                if key in existing_hold:
                    continue
                kw = _clean_kwargs(StockHolding, item)
                kw["account_id"] = new_aid
                kw["stock_id"] = new_sid
                s.add(StockHolding(**kw))
                existing_hold[key] = True
                added += 1
            stats["stock_holdings"] = added

            # ---- 15. 股票成绩 ----
            existing_grade = {
                (g.stock_id, g.account_id, g.subject, g.score, g.created_at)
                for g in s.query(StockGrade).all()
            }
            added = 0
            for item in payload.get("stock_grades", []):
                old_sid = item.get("stock_id")
                new_sid = stock_map.get(old_sid)
                old_aid = item.get("account_id")
                new_aid = acc_map.get(old_aid) if old_aid is not None else None
                if new_sid is None:
                    continue
                created_at = _parse_dt(item.get("created_at"))
                key = (new_sid, new_aid, item.get("subject", ""), item.get("score"), created_at)
                if key in existing_grade:
                    continue
                kw = _clean_kwargs(StockGrade, item)
                kw["stock_id"] = new_sid
                kw["account_id"] = new_aid
                kw["created_at"] = created_at
                s.add(StockGrade(**kw))
                existing_grade.add(key)
                added += 1
            stats["stock_grades"] = added

            # ---- 16. 股票交易 ----
            existing_strade = {
                (t.account_id, t.stock_id, t.direction, t.shares, t.price, t.created_at)
                for t in s.query(StockTrade).all()
            }
            added = 0
            for item in payload.get("stock_trades", []):
                old_aid = item.get("account_id")
                new_aid = acc_map.get(old_aid)
                old_sid = item.get("stock_id")
                new_sid = stock_map.get(old_sid)
                if new_aid is None or new_sid is None:
                    continue
                created_at = _parse_dt(item.get("created_at"))
                key = (new_aid, new_sid, item.get("direction"), item.get("shares"), item.get("price"), created_at)
                if key in existing_strade:
                    continue
                kw = _clean_kwargs(StockTrade, item)
                kw["account_id"] = new_aid
                kw["stock_id"] = new_sid
                kw["created_at"] = created_at
                s.add(StockTrade(**kw))
                existing_strade.add(key)
                added += 1
            stats["stock_trades"] = added

            # ---- 17. 理财持仓：按 (账户, 理财) 匹配 ----
            existing_fund_hold = {(h.account_id, h.fund_id): h for h in s.query(FundHolding).all()}
            added = 0
            for item in payload.get("fund_holdings", []):
                old_aid = item.get("account_id")
                new_aid = acc_map.get(old_aid)
                old_fid = item.get("fund_id")
                new_fid = fund_map.get(old_fid)
                if new_aid is None or new_fid is None:
                    continue
                key = (new_aid, new_fid)
                if key in existing_fund_hold:
                    continue
                kw = _clean_kwargs(FundHolding, item)
                kw["account_id"] = new_aid
                kw["fund_id"] = new_fid
                s.add(FundHolding(**kw))
                existing_fund_hold[key] = True
                added += 1
            stats["fund_holdings"] = added

            # ---- 18. 理财净值历史 ----
            existing_nav = {(h.fund_id, h.created_at) for h in s.query(FundNavHistory).all()}
            added = 0
            for item in payload.get("fund_nav_histories", []):
                old_fid = item.get("fund_id")
                new_fid = fund_map.get(old_fid)
                if new_fid is None:
                    continue
                created_at = _parse_dt(item.get("created_at"))
                key = (new_fid, created_at)
                if key in existing_nav:
                    continue
                kw = _clean_kwargs(FundNavHistory, item)
                kw["fund_id"] = new_fid
                kw["created_at"] = created_at
                s.add(FundNavHistory(**kw))
                existing_nav.add(key)
                added += 1
            stats["fund_nav_histories"] = added

        return stats
