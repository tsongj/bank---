import flet as ft
import config
from database.db import session_scope
from database.models import TxType, InvestmentRequest, Account
from services.bank_service import BankError, BankService
from services.task_service import TaskService
from . import ACCENT, BLUE, DANGER, MUTED, PRIMARY, card, fmt, money, reject_button, section

class ParentInvestView:
    def __init__(self, app):
        self.app = app

    def build(self) -> ft.Control:
        kids = TaskService.list_kids()
        if not kids:
            return ft.Container(content=ft.Text("请先添加孩子账户", color=MUTED), padding=20)

        # 确保有选中的孩子
        if self.app.selected_kid_id not in [k.id for k in kids]:
            self.app.selected_kid_id = kids[0].id
        kid = next(k for k in kids if k.id == self.app.selected_kid_id)

        content_list = [
            ft.Row([ft.Icon(ft.Icons.ACCOUNT_BALANCE_WALLET, color=PRIMARY, size=28), ft.Text("投资与理财频道", size=20, weight=ft.FontWeight.BOLD)]),
            self._kid_selector(kids, kid),
            self._welfare_section(kid),
            self._direct_invest_section(kid),
            self._investment_approval_section(),
            self._loan_section(),
            self._deposit_product_section(),
            self._fund_product_section(),
            self._investment_history_section(kid),
        ]

        return ft.Container(
            expand=True,
            padding=14,
            content=ft.Column(
                content_list,
                scroll=ft.ScrollMode.AUTO,
                spacing=14,
                expand=True,
            ),
        )

    def _kid_selector(self, kids, current) -> ft.Control:
        # 顶部行：切换账户（小字）+ 其他孩子按钮（小字）
        others = [k for k in kids if k.id != current.id]
        switch_row = ft.Row(
            [
                ft.Text("切换账户：", size=12, color=MUTED),
                *[
                    ft.TextButton(
                        content=ft.Text(k.name, size=11, color=BLUE),
                        on_click=lambda e, kid_id=k.id: self._select_kid(kid_id),
                        style=ft.ButtonStyle(padding=0),
                    )
                    for k in others
                ],
            ],
            spacing=5,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )

        # 主内容行：当前孩子头像 + 名字（大）
        main_info = ft.Row(
            [
                ft.CircleAvatar(content=ft.Text(current.avatar or "🧒", size=24), bgcolor="#E3F2E8", radius=26),
                ft.Column(
                    [
                        ft.Text(current.name, size=20, weight=ft.FontWeight.BOLD, color=PRIMARY),
                        ft.Text("当前查看账户", size=11, color=MUTED),
                    ],
                    spacing=0,
                ),
            ],
            spacing=12,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )

        return card(
            ft.Column(
                [
                    switch_row if len(kids) > 1 else ft.Container(),
                    main_info,
                ],
                spacing=8,
            )
        )

    def _add_kid_dlg(self):
        name = ft.TextField(label="成员姓名", hint_text="如：小明")
        avatar = ft.TextField(label="头像 Emoji", value="🧒")
        pin = ft.TextField(label="初始密码", value="0000", password=True)
        role = ft.Dropdown(
            options=[ft.dropdown.Option("kid", "孩子"), ft.dropdown.Option("parent", "家长")],
            value="kid"
        )
        
        def submit(e):
            BankService.add_account(name.value, role.value, avatar.value, pin.value)
            self.app.page.pop_dialog()
            self.app.snack("新账户已创建", PRIMARY)
            self.app.refresh()

        self.app.page.show_dialog(
            ft.AlertDialog(
                title=ft.Text("添加新成员账户"),
                content=ft.Column([name, role, avatar, pin], tight=True, spacing=10),
                actions=[ft.TextButton("取消", on_click=lambda e: self.app.page.pop_dialog()), ft.FilledButton("创建", on_click=submit)],
            )
        )

    def _select_kid(self, kid_id: int):
        self.app.selected_kid_id = kid_id
        self.app.refresh()

    def _welfare_section(self, kid) -> ft.Control:
        amount = ft.TextField(label="福利金额", value="50", width=120, keyboard_type=ft.KeyboardType.NUMBER, border=ft.OutlineInputBorder(border_radius=12))
        reason = ft.TextField(label="福利事由", hint_text="如：生日红包、过节奖励", expand=True, border=ft.OutlineInputBorder(border_radius=12))
        currency = ft.Dropdown(
            options=[ft.dropdown.Option("cny", "人民币"), ft.dropdown.Option("coin", "金币")],
            value="cny",
            width=145,
            border=ft.OutlineInputBorder(border_radius=12)
        )

        def submit(e):
            try:
                amt = float(amount.value or 0)
                if amt <= 0: raise ValueError
                BankService.welfare(kid.id, amt, reason.value or "福利发放", self.app.current.name, currency.value)
                self.app.alert("发放成功", f"已成功为 {kid.name} 发放福利 {amt} {currency.value}")
                self.app.refresh()
            except ValueError:
                self.app.snack("请输入有效金额", DANGER)
            except BankError as exc:
                self.app.snack(str(exc), DANGER)

        def confirm(e):
            def do_confirm(ev):
                self.app.page.pop_dialog()
                submit(ev)

            self.app.page.show_dialog(
                ft.AlertDialog(
                    title=ft.Text("确认发放福利"),
                    content=ft.Text(f"确认给 {kid.name} 发放福利吗？"),
                    actions=[
                        ft.TextButton("取消", on_click=lambda e: self.app.page.pop_dialog()),
                        ft.FilledButton("确认", on_click=do_confirm),
                    ],
                )
            )

        return ft.Column([
            section(f"为 {kid.name} 发放福利 (计入福利账户)"),
            card(
                ft.Column([
                    ft.Row([currency, amount], spacing=10),
                    reason,
                    ft.FilledButton("发放福利", icon=ft.Icons.CARD_GIFTCARD, on_click=confirm, expand=True, style=ft.ButtonStyle(bgcolor=BLUE))
                ], spacing=12)
            )
        ], spacing=10)

    def _direct_invest_section(self, kid) -> ft.Control:
        amount = ft.TextField(label="投资金额", value="100", width=120, keyboard_type=ft.KeyboardType.NUMBER, border_radius=12)
        purpose = ft.TextField(label="投资用途", hint_text="如：钢琴课、乐高、书本", expand=True, border_radius=12)
        currency = ft.Dropdown(
            options=[ft.dropdown.Option("cny", "人民币"), ft.dropdown.Option("coin", "金币")],
            value="cny",
            width=145,
            border_radius=12
        )

        def submit(e):
            try:
                amt = float(amount.value or 0)
                if amt <= 0: raise ValueError
                BankService.direct_invest(kid.id, amt, purpose.value, currency.value, self.app.current.name)
                self.app.alert("投资成功", f"已成功为 {kid.name} 注入投资 {amt} {currency.value}")
                self.app.refresh()
            except ValueError:
                self.app.snack("请输入有效金额", DANGER)
            except BankError as exc:
                self.app.snack(str(exc), DANGER)

        def confirm(e):
            def do_confirm(ev):
                self.app.page.pop_dialog()
                submit(ev)

            self.app.page.show_dialog(
                ft.AlertDialog(
                    title=ft.Text("确认投资"),
                    content=ft.Text(f"确认给 {kid.name} 投资吗？"),
                    actions=[
                        ft.TextButton("取消", on_click=lambda e: self.app.page.pop_dialog()),
                        ft.FilledButton("确认", on_click=do_confirm),
                    ],
                )
            )

        return ft.Column([
            section(f"为 {kid.name} 增加投资"),
            card(
                ft.Column([
                    ft.Row([currency, amount], spacing=10),
                    purpose,
                    ft.FilledButton("投资", icon=ft.Icons.ADD_CIRCLE, on_click=confirm, expand=True)
                ], spacing=12)
            )
        ], spacing=10)

    def _investment_approval_section(self) -> ft.Control:
        pending = BankService.list_investment_requests(status="pending")
        if not pending:
            return ft.Container()
        
        body = ft.Column([self._investment_approval_row(req) for req in pending], spacing=10)
        return ft.Column([section(f"待处理投资申请（{len(pending)}）"), card(body)], spacing=10)

    def _investment_approval_row(self, req) -> ft.Control:
        kid = BankService.get_account(req.account_id)
        unit = "元" if req.currency == "cny" else "金币"
        return ft.Row(
            [
                ft.Text("💰", size=18),
                ft.Column(
                    [
                        ft.Text(f"{kid.name} · {req.amount}{unit}", size=14, weight=ft.FontWeight.W_600),
                        ft.Text(req.purpose, size=11, color=MUTED),
                    ],
                    spacing=2,
                    expand=True,
                ),
                ft.Column(
                    [
                        ft.FilledButton("批准投资", on_click=lambda e: self._approve_investment(req.id)),
                        reject_button(lambda e: self._reject_investment(req.id)),
                    ],
                    spacing=6,
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                ),
            ],
            spacing=8,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )

    def _approve_investment(self, request_id: int):
        self.app.ask_pin("审批验证", self.app.current.pin, lambda: self._do_approve_investment(request_id))

    def _do_approve_investment(self, request_id: int):
        BankService.approve_investment_request(request_id, self.app.current.name)
        self.app.alert("批准成功", "该笔投资申请已通过并入账")
        self.app.refresh()

    def _reject_investment(self, request_id: int):
        try:
            BankService.reject_investment_request(request_id)
            self.app.snack("已驳回申请", ACCENT)
            self.app.refresh()
        except Exception as e:
            self.app.snack(f"操作失败: {str(e)}", DANGER)

    # ------------------------------------------------------------------ #
    # 贷款（审批放款 / 审批还款）
    # ------------------------------------------------------------------ #
    def _loan_section(self) -> ft.Control:
        kids = TaskService.list_kids()

        debt_rows = []
        for k in kids:
            debt = BankService.get_loan_debt(k.id)
            limit = round(max(0, k.credit_score or 0) * 10, 2)
            debt_rows.append(
                ft.Row(
                    [
                        ft.Text(k.avatar or "🧒", size=16),
                        ft.Column(
                            [
                                ft.Text(k.name, size=13),
                                ft.Text(f"授信额度 ¥{limit:.2f}", size=11, color=BLUE),
                            ],
                            spacing=0,
                            expand=True,
                        ),
                        ft.Text(
                            f"负债 ¥{debt:.2f}",
                            size=13,
                            weight=ft.FontWeight.BOLD,
                            color=DANGER if debt > 0 else MUTED,
                        ),
                        ft.TextButton(
                            "提升授信额度",
                            icon=ft.Icons.ADD_CARD,
                            on_click=lambda e, kid=k: self._raise_limit_dlg(kid),
                        ),
                    ],
                    spacing=8,
                )
            )
        if not debt_rows:
            debt_rows = [ft.Text("暂无孩子账户", size=12, color=MUTED)]

        blocks = [
            card(
                ft.Column(
                    [
                        ft.Text("各账户负债概览（贷款计入孩子负债）", size=12, color=MUTED),
                        *debt_rows,
                    ],
                    spacing=8,
                )
            )
        ]

        pending = BankService.list_loan_requests(status="pending")
        if pending:
            blocks.append(
                card(ft.Column([self._loan_approval_row(r) for r in pending], spacing=10))
            )
        else:
            blocks.append(card(ft.Text("暂无待审批的贷款 / 还款申请", size=13, color=MUTED)))

        return ft.Column([section(f"贷款（待审批 {len(pending)}）"), *blocks], spacing=10)

    def _loan_approval_row(self, req) -> ft.Control:
        kid = BankService.get_account(req.account_id)
        kind = "申请贷款" if req.request_type == "borrow" else "申请还款"
        unit = "元" if req.currency == "cny" else "金币"
        icon = "🏦" if req.request_type == "borrow" else "💵"
        action = "审批放款" if req.request_type == "borrow" else "审批还款"
        return ft.Row(
            [
                ft.Text(icon, size=18),
                ft.Column(
                    [
                        ft.Text(f"{kid.name} · {kind} {req.amount:g} {unit}", size=14, weight=ft.FontWeight.W_600),
                        ft.Text(f"{req.purpose} · {req.created_at.strftime('%m-%d %H:%M')}", size=11, color=MUTED),
                    ],
                    spacing=2,
                    expand=True,
                ),
                ft.Column(
                    [
                        ft.FilledButton(action, icon=ft.Icons.PAYMENTS, on_click=lambda e: self._approve_loan(req)),
                        reject_button(lambda e: self._reject_loan(req.id)),
                    ],
                    spacing=6,
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                ),
            ],
            spacing=8,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )

    def _approve_loan(self, req):
        """自动弹出「付款账户 + 付款金额」，确认发放后再走密码验证。"""
        kid = BankService.get_account(req.account_id)
        if req.currency == "cny":
            acct_name = "央行人民币账户"
            bal_txt = f"¥ {self.app.current.cny_balance:.2f}"
        else:
            acct_name = "央行金币账户"
            bal_txt = f"{self.app.current.balance:g} 币"
        unit = "元" if req.currency == "cny" else "金币"
        kind = "贷款放款" if req.request_type == "borrow" else "贷款还款"

        amount = ft.TextField(
            label="付款金额", value=f"{req.amount:g}", width=180,
            keyboard_type=ft.KeyboardType.NUMBER, border=ft.OutlineInputBorder(border_radius=12),
        )

        def confirm(e):
            try:
                amt = float(amount.value or 0)
                if amt <= 0:
                    raise ValueError
            except ValueError:
                self.app.snack("请输入有效金额", DANGER)
                return
            self.app.page.pop_dialog()
            self.app.ask_pin("家长密码验证", self.app.current.pin, lambda: self._do_approve_loan(req.id, amt))

        self.app.page.show_dialog(
            ft.AlertDialog(
                title=ft.Text(f"{kind}确认"),
                content=ft.Column(
                    [
                        ft.Text(f"借款人：{kid.name}", size=13),
                        ft.Row(
                            [
                                ft.Text("付款账户：", size=13, color=MUTED),
                                ft.Text(acct_name, size=13, weight=ft.FontWeight.W_600),
                                ft.Text(f"（余额 {bal_txt}）", size=12, color=MUTED),
                            ],
                            spacing=4,
                        ),
                        ft.Row([ft.Text("付款金额：", size=13, color=MUTED), amount], spacing=4),
                        ft.Text(f"用途：{req.purpose}（{unit}）", size=12, color=MUTED),
                    ],
                    tight=True,
                    spacing=12,
                    width=300,
                ),
                actions=[
                    ft.TextButton("取消", on_click=lambda e: self.app.page.pop_dialog()),
                    ft.FilledButton("确认发放", icon=ft.Icons.CHECK, on_click=confirm),
                ],
            )
        )

    def _do_approve_loan(self, request_id: int, payment_amount: float):
        try:
            BankService.approve_loan_request(request_id, self.app.current.name, payment_amount)
        except BankError as exc:
            self.app.snack(str(exc), DANGER)
            return
        self.app.alert("发放成功", "该笔贷款 / 还款申请已通过并完成记账，孩子端已同步更新。")
        self.app.refresh()

    def _reject_loan(self, request_id: int):
        try:
            BankService.reject_loan_request(request_id)
            self.app.snack("已驳回该贷款申请", ACCENT)
            self.app.refresh()
        except Exception as e:
            self.app.snack(f"操作失败: {str(e)}", DANGER)

    def _raise_limit_dlg(self, kid):
        """提升授信额度：与孩子端一致（授信额度 = 征信分 × 10），通过增加征信分实现。"""
        cur_limit = round(max(0, kid.credit_score or 0) * 10, 2)
        amount = ft.TextField(
            label="提升额度 (元)",
            value="100",
            hint_text="请输入 10 的倍数",
            keyboard_type=ft.KeyboardType.NUMBER,
            border=ft.OutlineInputBorder(border_radius=12),
        )

        def submit(e):
            try:
                delta = float(amount.value or 0)
                if delta <= 0:
                    raise ValueError
            except ValueError:
                self.app.snack("请输入有效提升额度", DANGER)
                return
            try:
                new_limit = BankService.raise_credit_limit(kid.id, delta)
            except BankError as exc:
                self.app.snack(str(exc), DANGER)
                return
            self.app.page.pop_dialog()
            self.app.alert("提升成功", f"{kid.name} 的授信额度已提升至 ¥{new_limit:.2f}")
            self.app.refresh()

        self.app.page.show_dialog(
            ft.AlertDialog(
                title=ft.Text(f"提升 {kid.name} 的授信额度"),
                content=ft.Column(
                    [
                        ft.Text(f"当前授信额度：¥{cur_limit:.2f}", size=13, color=MUTED),
                        ft.Text("提升额度将同步增加征信分（每 10 元 = 1 分）", size=11, color=MUTED),
                        amount,
                    ],
                    tight=True,
                    spacing=12,
                    width=300,
                ),
                actions=[
                    ft.TextButton("取消", on_click=lambda e: self.app.page.pop_dialog()),
                    ft.FilledButton("确认提升", icon=ft.Icons.ADD_CARD, on_click=submit),
                ],
            )
        )

    def _deposit_product_section(self) -> ft.Control:
        products = BankService.list_deposit_products(only_enabled=False)
        rows = [self._deposit_product_row(p) for p in products]
        return ft.Column(
            [
                ft.Row([section("定期存单发行"), ft.Container(expand=True), ft.TextButton("＋ 发布新存单", on_click=lambda e: self._add_deposit_dlg())]),
                card(ft.Column(rows, spacing=8) if rows else ft.Text("暂无定期产品", size=13, color=MUTED)),
            ],
            spacing=10,
        )

    def _deposit_product_row(self, p) -> ft.Control:
        return ft.Row(
            [
                ft.Icon(ft.Icons.SAVINGS_OUTLINED, color=PRIMARY, size=20),
                ft.Text(f"{p.title} ({p.lock_days}天)", size=14, expand=True),
                ft.Text(f"{p.rate:.0%}", size=14, weight=ft.FontWeight.BOLD, color=PRIMARY),
                ft.Switch(value=p.enabled, on_change=lambda e: self._toggle_deposit(p.id)),
            ],
            spacing=8,
        )

    def _toggle_deposit(self, pid):
        BankService.toggle_deposit_product(pid)
        self.app.refresh()

    def _add_deposit_dlg(self):
        title = ft.TextField(label="产品名称", value="教育储备金")
        rate = ft.TextField(label="年利率 (如 0.1)", value="0.1")
        days = ft.TextField(label="存期 (天)", value="30")

        def submit(e):
            BankService.add_deposit_product(title.value, float(rate.value), int(days.value))
            self.app.page.pop_dialog()
            self.app.refresh()

        dlg = ft.AlertDialog(
            title=ft.Text("发布定期存款产品"),
            content=ft.Column([title, rate, days], tight=True),
            actions=[ft.TextButton("取消", on_click=lambda e: self.app.page.pop_dialog()), ft.FilledButton("发布", on_click=submit)],
        )
        self.app.page.show_dialog(dlg)

    def _fund_product_section(self) -> ft.Control:
        funds = BankService.list_funds(only_enabled=False)
        rows = [self._fund_product_row(f) for f in funds]
        return ft.Column(
            [
                ft.Row([section("家庭理财产品发行"), ft.Container(expand=True), ft.TextButton("＋ 发行新理财", on_click=lambda e: self._add_fund_dlg())]),
                card(ft.Column(rows, spacing=8) if rows else ft.Text("暂无理财产品", size=13, color=MUTED)),
            ],
            spacing=10,
        )

    def _fund_product_row(self, f) -> ft.Control:
        return ft.Row(
            [
                ft.Text(f.icon, size=18),
                ft.Column([ft.Text(f.name, size=14), ft.Text(f.code, size=11, color=MUTED)], spacing=0),
                ft.Container(expand=True),
                ft.Text(f"净值: {f.nav:.4f}", size=13, weight=ft.FontWeight.BOLD),
                ft.IconButton(ft.Icons.TRENDING_UP, tooltip="调整净值", on_click=lambda e: self._update_nav_dlg(f)),
            ],
            spacing=8,
        )

    def _add_fund_dlg(self):
        name = ft.TextField(label="理财名称", value="小目标混合基金")
        code = ft.TextField(label="基金代码", value="KID001")
        nav = ft.TextField(label="初始净值", value="1.0")

        def submit(e):
            BankService.add_fund_product(name.value, code.value, "🏦", float(nav.value))
            self.app.page.pop_dialog()
            self.app.refresh()

        dlg = ft.AlertDialog(
            title=ft.Text("发行家庭理财"),
            content=ft.Column([name, code, nav], tight=True),
            actions=[ft.TextButton("取消", on_click=lambda e: self.app.page.pop_dialog()), ft.FilledButton("发行", on_click=submit)],
        )
        self.app.page.show_dialog(dlg)

    def _update_nav_dlg(self, fund):
        nav = ft.TextField(label="最新净值", value=str(fund.nav))
        def submit(e):
            BankService.update_fund_nav(fund.id, float(nav.value))
            self.app.page.pop_dialog()
            self.app.refresh()

        dlg = ft.AlertDialog(
            title=ft.Text(f"调整理财净值: {fund.name}"),
            content=nav,
            actions=[ft.TextButton("取消", on_click=lambda e: self.app.page.pop_dialog()), ft.FilledButton("保存", on_click=submit)],
        )
        self.app.page.show_dialog(dlg)

    def _investment_history_section(self, kid) -> ft.Control:
        invests = BankService.list_investments()  # 全部孩子的投资记录
        if not invests:
            return ft.Container()

        names = {k.id: k.name for k in TaskService.list_kids()}

        def inv_row(inv):
            unit = "元" if inv.currency == "cny" else "金币"
            owner = names.get(inv.account_id, "—")
            return ft.Row([
                ft.Text(inv.invested_at.strftime("%Y-%m-%d"), size=11, color=MUTED),
                ft.Text(owner, size=12, weight=ft.FontWeight.W_600, color=BLUE, width=46),
                ft.Text(inv.purpose, size=13, expand=True),
                ft.Text(f"+{inv.amount:g}{unit}", weight=ft.FontWeight.BOLD, color=PRIMARY),
            ], spacing=8)

        total_cny = sum(i.amount for i in invests if i.currency == "cny")
        total_coin = sum(i.amount for i in invests if i.currency != "cny")
        total_bits = []
        if total_cny:
            total_bits.append(f"¥{total_cny:g}")
        if total_coin:
            total_bits.append(f"{total_coin:g} 金币")
        total_text = " / ".join(total_bits) or "—"

        rows = [inv_row(i) for i in invests]
        rows.append(ft.Divider(height=1, color=ft.Colors.BLACK_12))
        rows.append(
            ft.Row([
                ft.Container(expand=True),
                ft.Text("合计：", size=13, color=MUTED),
                ft.Text(total_text, size=14, weight=ft.FontWeight.BOLD, color=PRIMARY),
            ])
        )

        return ft.Column([
            section(f"全部投资记录（共 {len(invests)} 笔）"),
            card(ft.Column(rows, spacing=10)),
        ], spacing=10)
