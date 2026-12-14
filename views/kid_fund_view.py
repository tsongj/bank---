"""孩子端理财视图：查看理财产品、持仓及净值走势。"""
import flet as ft
from services.bank_service import BankService, BankError
from views import PRIMARY, ACCENT, DANGER, BLUE, MUTED, card, section, fmt, money

class KidFundView:
    def __init__(self, app):
        self.app = app

    def build(self) -> ft.Control:
        account = BankService.get_account(self.app.current.id)
        funds = BankService.list_funds()
        holdings = {h.fund_id: h for h in account.holdings}

        return ft.Container(
            expand=True,
            padding=14,
            content=ft.Column(
                [
                    section("我的持仓"),
                    self._holding_section(holdings, funds),
                    self._loan_section(account),
                    section("理财超市"),
                    ft.Column([self._fund_card(f, holdings.get(f.id)) for f in funds], spacing=10),
                ],
                scroll=ft.ScrollMode.AUTO,
                spacing=14,
                expand=True,
            ),
        )

    def _holding_section(self, holdings, funds) -> ft.Control:
        if not holdings:
            return card(ft.Text("还没有持有任何理财产品，去超市看看吧", size=13, color=MUTED))
        
        total_market_value = 0
        total_profit = 0
        for fund_id, h in holdings.items():
            fund = next((f for f in funds if f.id == fund_id), None)
            if fund:
                market_value = h.shares * fund.nav
                profit = market_value - h.cost
                total_market_value += market_value
                total_profit += profit

        return card(
            ft.Column(
                [
                    ft.Row(
                        [
                            ft.Column([ft.Text("总市值", size=12, color=MUTED), ft.Text(money(total_market_value), size=20, weight=ft.FontWeight.BOLD)]),
                            ft.VerticalDivider(),
                            ft.Column([ft.Text("昨日收益", size=12, color=MUTED), ft.Text(f"+{fmt(total_profit)}", size=20, weight=ft.FontWeight.BOLD, color=ACCENT)]),
                        ],
                        alignment=ft.MainAxisAlignment.SPACE_AROUND
                    )
                ]
            )
        )

    def _fund_card(self, fund, holding) -> ft.Control:
        profit_pct = 0
        if holding and holding.cost > 0:
            profit_pct = (holding.shares * fund.nav - holding.cost) / holding.cost * 100

        return card(
            ft.Column(
                [
                    ft.Row(
                        [
                            ft.Text(fund.icon, size=24),
                            ft.Column([ft.Text(fund.name, size=16, weight=ft.FontWeight.BOLD), ft.Text(fund.code, size=11, color=MUTED)], spacing=0),
                            ft.Container(expand=True),
                            ft.Column(
                                [
                                    ft.Text(f"净值 {fund.nav:.4f}", size=14, weight=ft.FontWeight.W_600),
                                    ft.Text(f"持有: {holding.shares:.2f}份" if holding else "未持有", size=11, color=MUTED),
                                ],
                                horizontal_alignment=ft.CrossAxisAlignment.END
                            )
                        ]
                    ),
                    ft.Divider(height=1, color="#F0F0F0"),
                    ft.Row(
                        [
                            ft.FilledButton("买入", icon=ft.Icons.ADD, on_click=lambda e: self._buy_dlg(fund), expand=True),
                            ft.OutlinedButton("卖出", icon=ft.Icons.REMOVE, on_click=lambda e: self._sell_dlg(fund, holding), expand=True, disabled=not holding or holding.shares <= 0),
                        ],
                        spacing=10
                    )
                ],
                spacing=12
            )
        )

    def _buy_dlg(self, fund):
        amount = ft.TextField(label="买入金额 (金币)", keyboard_type=ft.KeyboardType.NUMBER, border=ft.OutlineInputBorder(border_radius=12))
        def submit(e):
            try:
                BankService.buy_fund(self.app.current.id, fund.id, float(amount.value))
                self.app.page.pop_dialog()
                self.app.snack(f"成功买入 {fund.name}", PRIMARY)
                self.app.refresh()
            except Exception as exc:
                self.app.snack(str(exc), DANGER)

        dlg = ft.AlertDialog(
            title=ft.Text(f"买入 {fund.name}"),
            content=amount,
            actions=[ft.TextButton("取消", on_click=lambda e: self.app.page.pop_dialog()), ft.FilledButton("确定买入", on_click=submit)],
        )
        self.app.page.show_dialog(dlg)

    def _sell_dlg(self, fund, holding):
        shares = ft.TextField(label=f"卖出份额 (最多 {holding.shares:.2f})", value=str(holding.shares), keyboard_type=ft.KeyboardType.NUMBER, border=ft.OutlineInputBorder(border_radius=12))
        def submit(e):
            try:
                BankService.sell_fund(self.app.current.id, fund.id, float(shares.value))
                self.app.page.pop_dialog()
                self.app.snack(f"成功赎回 {fund.name}", PRIMARY)
                self.app.refresh()
            except Exception as exc:
                self.app.snack(str(exc), DANGER)

        dlg = ft.AlertDialog(
            title=ft.Text(f"卖出 {fund.name}"),
            content=shares,
            actions=[ft.TextButton("取消", on_click=lambda e: self.app.page.pop_dialog()), ft.FilledButton("确定卖出", on_click=submit)],
        )
        self.app.page.show_dialog(dlg)

    # ------------------------------------------------------------------ #
    # 贷款（申请贷款 / 申请还款，提交后由家长审批）
    # ------------------------------------------------------------------ #
    def _loan_section(self, account) -> ft.Control:
        debt = BankService.get_loan_debt(account.id)
        # 授信额度：按征信分估算（征信分越高可贷越多）
        limit = round(max(0, account.credit_score or 0) * 10, 2)
        reqs = BankService.list_loan_requests(status="", account_id=account.id)

        header = ft.Row(
            [
                ft.Column(
                    [
                        ft.Text("当前负债", size=12, color=MUTED),
                        ft.Text(f"¥ {debt:.2f}", size=20, weight=ft.FontWeight.BOLD, color=DANGER),
                    ],
                    spacing=0,
                ),
                ft.Container(expand=True),
                ft.Column(
                    [
                        ft.Text("授信额度", size=12, color=MUTED),
                        ft.Text(f"¥ {limit:.2f}", size=20, weight=ft.FontWeight.BOLD, color=BLUE),
                    ],
                    spacing=0,
                    horizontal_alignment=ft.CrossAxisAlignment.END,
                ),
                ft.Column(
                    [
                        ft.Text("征信分", size=12, color=MUTED),
                        ft.Text(f"{account.credit_score}", size=20, weight=ft.FontWeight.BOLD, color=PRIMARY),
                    ],
                    spacing=0,
                    horizontal_alignment=ft.CrossAxisAlignment.END,
                ),
            ],
            spacing=12,
        )

        buttons = ft.Row(
            [
                ft.FilledButton(
                    "申请贷款",
                    icon=ft.Icons.REQUEST_QUOTE,
                    on_click=lambda e: self._loan_apply_dlg(account, limit),
                    expand=True,
                ),
                ft.OutlinedButton(
                    "申请还款",
                    icon=ft.Icons.PAYMENTS_OUTLINED,
                    on_click=lambda e: self._loan_repay_dlg(account, debt),
                    expand=True,
                    disabled=debt <= 0,
                ),
            ],
            spacing=10,
        )

        body = [header, buttons]
        if reqs:
            body.append(ft.Divider(height=1, color=ft.Colors.BLACK_12))
            body.append(ft.Text("我的贷款 / 还款申请", size=12, color=MUTED))
            body.extend([self._loan_req_row(r) for r in reqs[:8]])

        return ft.Column([section("贷款"), card(ft.Column(body, spacing=12))], spacing=10)

    def _loan_req_row(self, r) -> ft.Control:
        kind = "申请贷款" if r.request_type == "borrow" else "申请还款"
        unit = "元" if r.currency == "cny" else "金币"
        status_map = {"pending": ("待家长审批", ACCENT), "approved": ("已通过", PRIMARY), "rejected": ("已驳回", DANGER)}
        status_txt, color = status_map.get(r.status, (r.status, MUTED))
        icon = "🏦" if r.request_type == "borrow" else "💵"
        return ft.Row(
            [
                ft.Text(icon, size=18),
                ft.Column(
                    [
                        ft.Text(f"{kind} · {fmt(r.amount)} {unit}", size=14, weight=ft.FontWeight.W_600),
                        ft.Text(f"{r.purpose or '-'} · {r.created_at.strftime('%m-%d %H:%M')}", size=11, color=MUTED),
                    ],
                    spacing=2,
                    expand=True,
                ),
                ft.Text(status_txt, size=12, color=color, weight=ft.FontWeight.W_600),
            ],
            spacing=8,
        )

    def _loan_apply_dlg(self, account, limit: float):
        amount = ft.TextField(
            label="贷款金额", value="100", width=150,
            keyboard_type=ft.KeyboardType.NUMBER, border=ft.OutlineInputBorder(border_radius=12),
        )
        purpose = ft.TextField(
            label="贷款用途", hint_text="如：购买学习用品", expand=True,
            border=ft.OutlineInputBorder(border_radius=12),
        )
        currency = ft.Dropdown(
            options=[ft.dropdown.Option("cny", "人民币"), ft.dropdown.Option("coin", "金币")],
            value="cny", width=110, border=ft.OutlineInputBorder(border_radius=12),
        )
        term = ft.Dropdown(
            label="贷款期限",
            options=[ft.dropdown.Option(str(d), f"{d} 天") for d in (7, 14, 30, 90, 180)],
            value="30", width=130, border=ft.OutlineInputBorder(border_radius=12),
        )

        def submit(e):
            try:
                amt = float(amount.value or 0)
                if amt <= 0:
                    raise ValueError
            except ValueError:
                self.app.snack("请输入有效金额", DANGER)
                return
            if amt > limit:
                self.app.snack(f"超出授信额度 ¥{limit:.2f}", DANGER)
                return
            try:
                BankService.submit_loan_request(
                    account.id, "borrow", amt,
                    currency=currency.value, purpose=purpose.value or "申请贷款",
                    term_days=int(term.value or 30),
                )
            except BankError as exc:
                self.app.snack(str(exc), DANGER)
                return
            self.app.page.pop_dialog()
            self.app.snack("贷款申请已提交，等待家长审批放款", PRIMARY)
            self.app.refresh()

        self.app.page.show_dialog(
            ft.AlertDialog(
                title=ft.Text("申请贷款"),
                content=ft.Column(
                    [
                        ft.Text(f"可贷额度：¥ {limit:.2f}", size=12, color=MUTED),
                        ft.Row([currency, amount], spacing=10),
                        purpose,
                        term,
                    ],
                    tight=True, spacing=12, width=320,
                ),
                actions=[
                    ft.TextButton("取消", on_click=lambda e: self.app.page.pop_dialog()),
                    ft.FilledButton("提交申请", on_click=submit),
                ],
            )
        )

    def _loan_repay_dlg(self, account, debt: float):
        amount = ft.TextField(
            label="还款金额", value=f"{debt:.2f}", width=150,
            keyboard_type=ft.KeyboardType.NUMBER, border=ft.OutlineInputBorder(border_radius=12),
        )
        currency = ft.Dropdown(
            options=[ft.dropdown.Option("cny", "人民币"), ft.dropdown.Option("coin", "金币")],
            value="cny", width=110, border=ft.OutlineInputBorder(border_radius=12),
        )
        note = ft.TextField(
            label="备注", hint_text="如：用零花钱还款", expand=True,
            border=ft.OutlineInputBorder(border_radius=12),
        )

        def submit(e):
            try:
                amt = float(amount.value or 0)
                if amt <= 0:
                    raise ValueError
            except ValueError:
                self.app.snack("请输入有效金额", DANGER)
                return
            try:
                BankService.submit_loan_request(
                    account.id, "repay", amt,
                    currency=currency.value, purpose=note.value or "申请还款",
                )
            except BankError as exc:
                self.app.snack(str(exc), DANGER)
                return
            self.app.page.pop_dialog()
            self.app.snack("还款申请已提交，等待家长审批核销", PRIMARY)
            self.app.refresh()

        self.app.page.show_dialog(
            ft.AlertDialog(
                title=ft.Text("申请还款"),
                content=ft.Column(
                    [
                        ft.Text(f"当前负债：¥ {debt:.2f}", size=12, color=MUTED),
                        ft.Row([currency, amount], spacing=10),
                        note,
                    ],
                    tight=True, spacing=12, width=320,
                ),
                actions=[
                    ft.TextButton("取消", on_click=lambda e: self.app.page.pop_dialog()),
                    ft.FilledButton("提交申请", on_click=submit),
                ],
            )
        )
