"""家长端控制台：奖励框 + 处罚框 + 任务审批 + 习惯奖励 + 学习奖励 + 奖品库。

审批是关键闸门：孩子提交的任务由家长确认「通过」后真正入账（防误触）。
"""
from datetime import datetime, timedelta

import flet as ft

import config
from database.db import session_scope
from database.models import TxType, InvestmentRequest
from services.bank_service import BankError, BankService
from services.data_service import DataService
from services.lottery_service import LotteryService
from services.task_service import TaskService
from services import voice_service
from . import (
    ACCENT,
    BLUE,
    DANGER,
    MUTED,
    PRIMARY,
    card,
    csv_bytes,
    fmt,
    money,
    open_date_range_picker,
    reject_button,
    section,
    sub_account_label,
    tx_title,
)


class ParentAdminView:
    def __init__(self, app):
        self.app = app

    # ------------------------------------------------------------------ #
    def build(self) -> ft.Control:
        kids = TaskService.list_kids()
        parent = BankService.list_accounts(role="parent")[0]
        
        if not kids:
            kid = None
        else:
            if self.app.selected_kid_id not in [k.id for k in kids]:
                self.app.selected_kid_id = kids[0].id
            kid = next(k for k in kids if k.id == self.app.selected_kid_id)

        content_list = [
            self._kid_selector(kids, kid),
            self._central_bank_section(parent),
        ]
        
        if kid:
            content_list.append(self._reward_panel(kid))
            content_list.append(self._penalty_panel(kid))
            content_list.append(self._approval_section())
            content_list.append(self._investment_approval_section())

        content_list.extend([
            self._fx_rate_section(),
            self._rule_section("习惯奖励", "good", "＋ 习惯奖励", "孩子端「我的任务」"),
            self._rule_section("学习奖励", "study", "＋ 学习奖励", "孩子端「学习任务」"),
            self._prize_section(),
        ])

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

    # ------------------------------------------------------------------ #
    def _kid_selector(self, kids, current) -> ft.Control:
        if not kids:
            return card(
                ft.Row([ft.Text("还没有孩子账户", color=MUTED)])
            )
        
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
                        ft.Text("当前选定储户", size=11, color=MUTED),
                    ],
                    spacing=0,
                ),
                ft.Container(expand=True),
                ft.Column(
                    [
                        ft.Text(money(current.balance), size=18, weight=ft.FontWeight.BOLD, color=PRIMARY),
                        ft.Text(f"RMB: ¥{current.cny_balance:.2f}", size=12, color=MUTED),
                    ],
                    spacing=0,
                    horizontal_alignment=ft.CrossAxisAlignment.END,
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

    def _select_kid(self, kid_id: int):
        self.app.selected_kid_id = kid_id
        self.app.refresh()

    # ------------------------------------------------------------------ #
    # 快捷奖励框 / 处罚框（柜员操作）
    # ------------------------------------------------------------------ #
    def _reward_panel(self, current_kid) -> ft.Control:
        kids = TaskService.list_kids()
        kid_options = [ft.dropdown.Option(str(k.id), k.name) for k in kids]

        kid_selector = ft.Dropdown(
            label="目标账户",
            options=kid_options,
            value=str(current_kid.id) if current_kid else None,
            width=108,
            border_radius=12,
        )
        amount = ft.TextField(
            label="金额", value="10", width=76, height=48, text_size=14,
            keyboard_type=ft.KeyboardType.NUMBER, border_radius=12,
        )
        reason = ft.TextField(label="事由", hint_text="如：主动收拾房间（可填，也可从下方下拉选择）", expand=True, border_radius=12)
        currency = ft.Dropdown(
            options=[ft.dropdown.Option("coin", "金币"), ft.dropdown.Option("cny", "人民币")],
            value="coin", width=98, height=48, text_size=14, border_radius=12,
        )

        reward_rows = ft.Column(spacing=8)
        reward_subtitle = ft.Text("", size=12, color=MUTED)

        def pick(rule):
            """点击奖励规则，自动填入事由与金额。"""
            reason.value = rule.title
            amount.value = f"{abs(rule.amount):g}"
            for ctrl in (reason, amount):
                try:
                    ctrl.update()
                except Exception:
                    pass

        def reload():
            rules = TaskService.list_rules(only_enabled=False, category="good")
            reward_rows.controls = (
                [self._rule_row(r, reload, on_pick=pick) for r in rules]
                if rules
                else [ft.Text("暂无奖励规则，点上方按钮添加", size=13, color=MUTED)]
            )
            reward_subtitle.value = f"共 {len(rules)} 条"
            for ctrl in (reward_rows, reward_subtitle):
                try:
                    ctrl.update()
                except Exception:
                    pass

        reload()

        def do_reward(e):
            selected_kid = next((k for k in kids if str(k.id) == kid_selector.value), current_kid)

            def confirm(e):
                self.app.page.pop_dialog()
                self._apply(selected_kid, amount.value, reason.value, is_reward=True, currency=currency.value)

            self.app.page.show_dialog(
                ft.AlertDialog(
                    title=ft.Text("确认奖励"),
                    content=ft.Text(f"确定给 {selected_kid.name} 奖励 {amount.value}{'元' if currency.value=='cny' else '金币'} 吗？\n事由：{reason.value}"),
                    actions=[
                        ft.TextButton("取消", on_click=lambda e: self.app.page.pop_dialog()),
                        ft.FilledButton("确定奖励", on_click=confirm),
                    ],
                )
            )

        return ft.Column(
            [
                section("奖励框（柜员操作）"),
                card(
                    ft.Column(
                        [
                            ft.Row([kid_selector, currency, amount], spacing=10),
                            reason,
                            ft.ExpansionTile(
                                title=ft.Text("奖励规则（点击填入事由）", size=14, weight=ft.FontWeight.W_600),
                                subtitle=reward_subtitle,
                                affinity=ft.TileAffinity.LEADING,
                                maintain_state=True,
                                controls=[
                                    ft.Container(
                                        padding=ft.Padding(10, 0, 10, 10),
                                        content=ft.Column(
                                            [
                                                ft.Row(
                                                    [
                                                        ft.Container(expand=True),
                                                        ft.TextButton(
                                                            "＋ 添加奖励规则",
                                                            icon=ft.Icons.ADD,
                                                            on_click=lambda e: self._add_rule_dialog("good", reload),
                                                        ),
                                                    ]
                                                ),
                                                reward_rows,
                                            ],
                                            spacing=8,
                                        ),
                                    )
                                ],
                            ),
                            ft.Row(
                                [ft.FilledButton("存款 · 奖励", icon=ft.Icons.TRENDING_UP, on_click=do_reward, expand=True)],
                                spacing=10,
                            ),
                        ],
                        spacing=12,
                    )
                ),
            ],
            spacing=10,
        )

    def _penalty_panel(self, current_kid) -> ft.Control:
        kids = TaskService.list_kids()
        kid_options = [ft.dropdown.Option(str(k.id), k.name) for k in kids]

        kid_selector = ft.Dropdown(
            label="目标账户",
            options=kid_options,
            value=str(current_kid.id) if current_kid else None,
            width=108,
            border_radius=12,
        )
        amount = ft.TextField(
            label="金额", value="10", width=76, height=48, text_size=14,
            keyboard_type=ft.KeyboardType.NUMBER, border_radius=12,
        )
        reason = ft.TextField(label="事由", hint_text="如：打游戏超时（可填，也可从下方下拉选择）", expand=True, border_radius=12)
        currency = ft.Dropdown(
            options=[ft.dropdown.Option("coin", "金币"), ft.dropdown.Option("cny", "人民币")],
            value="coin", width=98, height=48, text_size=14, border_radius=12,
        )

        penalty_rows = ft.Column(spacing=8)
        penalty_subtitle = ft.Text("", size=12, color=MUTED)

        def pick(rule):
            """点击惩罚规则，自动填入事由与金额。"""
            reason.value = rule.title
            amount.value = f"{abs(rule.amount):g}"
            for ctrl in (reason, amount):
                try:
                    ctrl.update()
                except Exception:
                    pass

        def reload():
            rules = TaskService.list_rules(only_enabled=False, category="bad")
            penalty_rows.controls = (
                [self._rule_row(r, reload, on_pick=pick) for r in rules]
                if rules
                else [ft.Text("暂无惩罚规则，点上方按钮添加", size=13, color=MUTED)]
            )
            penalty_subtitle.value = f"共 {len(rules)} 条"
            for ctrl in (penalty_rows, penalty_subtitle):
                try:
                    ctrl.update()
                except Exception:
                    pass

        reload()

        def do_penalty(e):
            selected_kid = next((k for k in kids if str(k.id) == kid_selector.value), current_kid)

            def confirm(e):
                self.app.page.pop_dialog()
                self._apply(selected_kid, amount.value, reason.value, is_reward=False, currency=currency.value)

            self.app.page.show_dialog(
                ft.AlertDialog(
                    title=ft.Text("确认处罚"),
                    content=ft.Text(f"确定对 {selected_kid.name} 处以 {amount.value}{'元' if currency.value=='cny' else '金币'} 罚款吗？\n事由：{reason.value}"),
                    actions=[
                        ft.TextButton("取消", on_click=lambda e: self.app.page.pop_dialog()),
                        ft.FilledButton("确定处罚", on_click=confirm, bgcolor=DANGER),
                    ],
                )
            )

        return ft.Column(
            [
                section("处罚框（柜员操作）"),
                card(
                    ft.Column(
                        [
                            ft.Row([kid_selector, currency, amount], spacing=10),
                            reason,
                            ft.ExpansionTile(
                                title=ft.Text("惩罚规则（点击填入事由）", size=14, weight=ft.FontWeight.W_600),
                                subtitle=penalty_subtitle,
                                affinity=ft.TileAffinity.LEADING,
                                maintain_state=True,
                                controls=[
                                    ft.Container(
                                        padding=ft.Padding(10, 0, 10, 10),
                                        content=ft.Column(
                                            [
                                                ft.Row(
                                                    [
                                                        ft.Container(expand=True),
                                                        ft.TextButton(
                                                            "＋ 添加惩罚规则",
                                                            icon=ft.Icons.ADD,
                                                            on_click=lambda e: self._add_rule_dialog("bad", reload),
                                                        ),
                                                    ]
                                                ),
                                                penalty_rows,
                                            ],
                                            spacing=8,
                                        ),
                                    )
                                ],
                            ),
                            ft.Row(
                                [ft.FilledButton("扣款 · 处罚", icon=ft.Icons.TRENDING_DOWN, style=ft.ButtonStyle(bgcolor=DANGER), on_click=do_penalty, expand=True)],
                                spacing=10,
                            ),
                        ],
                        spacing=12,
                    )
                ),
            ],
            spacing=10,
        )

    def _apply(self, kid, raw_amount, raw_reason, is_reward: bool, currency: str = "coin"):
        try:
            amount = abs(float(raw_amount or 0))
            if amount <= 0:
                raise ValueError
        except ValueError:
            self.app.snack("请输入有效金额", DANGER)
            return
        reason = (raw_reason or "").strip() or ("奖励" if is_reward else "违规")
        if is_reward:
            BankService.reward(kid.id, amount, reason, self.app.current.name, currency=currency)
        else:
            BankService.penalty(kid.id, amount, reason, self.app.current.name, currency=currency)
        
        symbol = config.CURRENCY_SYMBOL if currency == "coin" else "元"
        self.app.snack(f"{'奖励' if is_reward else '扣款'} {fmt(amount)} {symbol} 已入账", PRIMARY)
        self.app.refresh()

    # ------------------------------------------------------------------ #
    # 待审批
    # ------------------------------------------------------------------ #
    def _approval_section(self) -> ft.Control:
        pending = TaskService.list_requests(status="pending")
        if not pending:
            body = ft.Text("暂无待审批申请", size=13, color=MUTED)
        else:
            body = ft.Column([self._approval_row(req) for req in pending], spacing=10)
        return ft.Column([section(f"待审批（{len(pending)}）"), card(body)], spacing=10)

    def _approval_row(self, req) -> ft.Control:
        kid = BankService.get_account(req.account_id)
        positive = req.amount >= 0
        return ft.Row(
            [
                ft.Text("🟡", size=18),
                ft.Column(
                    [
                        ft.Text(f"{kid.name} · {req.title}", size=14, weight=ft.FontWeight.W_600),
                        ft.Text(req.created_at.strftime("%m-%d %H:%M"), size=11, color=MUTED),
                    ],
                    spacing=2,
                    expand=True,
                ),
                ft.Text(
                    f"{'+' if positive else ''}{fmt(req.amount)}",
                    weight=ft.FontWeight.BOLD,
                    color=PRIMARY if positive else DANGER,
                ),
                ft.Column(
                    [
                        ft.FilledButton("通过", on_click=lambda e, rid=req.id: self._approve(rid)),
                        reject_button(lambda e, rid=req.id: self._reject(rid)),
                    ],
                    spacing=6,
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                ),
            ],
            spacing=8,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )

    def _approve(self, request_id: int):
        try:
            # 用「审批通过」专用提示音替代默认的到账播报，避免两段音频叠在一起
            voice_service.suppress_next_announce()
            TaskService.approve_request(request_id, self.app.current.name)
        except BankError as exc:
            voice_service.clear_suppress()
            self.app.snack(str(exc), DANGER)
            return
        voice_service.approve()
        self.app.snack("审批通过，已正式入账", PRIMARY)
        self.app.refresh()

    def _reject(self, request_id: int):
        try:
            TaskService.reject_request(request_id)
            voice_service.reject()
            self.app.snack("已驳回该申请", ACCENT)
            self.app.refresh()
        except BankError as exc:
            self.app.snack(str(exc), DANGER)

    # ------------------------------------------------------------------ #
    # 习惯奖励 / 学习奖励 / 奖品库（同级栏目）
    # ------------------------------------------------------------------ #
    def _rule_section(self, title: str, category: str, add_label: str, hint: str) -> ft.Control:
        list_col = ft.Column(spacing=8)
        subtitle = ft.Text("", size=12, color=MUTED)

        def reload():
            rules = TaskService.list_rules(only_enabled=False, category=category)
            list_col.controls = (
                [self._rule_row(r, reload) for r in rules]
                if rules
                else [ft.Text("暂无规则，点上方按钮添加", size=13, color=MUTED)]
            )
            subtitle.value = f"共 {len(rules)} 条 · {hint}"
            for ctrl in (list_col, subtitle):
                try:
                    ctrl.update()
                except Exception:
                    pass

        reload()

        return ft.Column(
            [
                section(title),
                card(
                    ft.ExpansionTile(
                        title=ft.Text("全部规则", size=16, weight=ft.FontWeight.BOLD),
                        subtitle=subtitle,
                        affinity=ft.TileAffinity.LEADING,
                        maintain_state=True,
                        controls=[
                            ft.Container(
                                padding=ft.Padding(10, 0, 10, 10),
                                content=ft.Column(
                                    [
                                        ft.Row(
                                            [ft.FilledButton(add_label, on_click=lambda e: self._add_rule_dialog(category, reload))],
                                            wrap=True,
                                            spacing=10,
                                            run_spacing=10,
                                        ),
                                        ft.Divider(height=1, color=ft.Colors.BLACK_12),
                                        list_col,
                                    ],
                                    spacing=10,
                                ),
                            )
                        ],
                    )
                ),
            ],
            spacing=10,
        )

    def _prize_section(self) -> ft.Control:
        return ft.Column(
            [
                section("奖品库"),
                card(
                    ft.Column(
                        [
                            self._wish_section(),
                            ft.Divider(height=1, color=ft.Colors.BLACK_12),
                            self._lottery_section(),
                        ],
                        spacing=0,
                    )
                ),
            ],
            spacing=10,
        )

    def _rule_row(self, rule, on_change=None, on_pick=None) -> ft.Control:
        positive = rule.amount >= 0

        def after():
            if on_change:
                on_change()
            else:
                self.app.refresh()

        title = ft.Container(
            content=ft.Row(
                [ft.Text(rule.icon or "⭐", size=20), ft.Text(rule.title, size=14)],
                spacing=8,
            ),
            expand=True,
            on_click=(lambda e, r=rule: on_pick(r)) if on_pick else None,
        )

        return ft.Row(
            [
                title,
                ft.Text(
                    f"{'+' if positive else ''}{fmt(rule.amount)}",
                    size=13,
                    weight=ft.FontWeight.W_600,
                    color=PRIMARY if positive else DANGER,
                ),
                ft.IconButton(ft.Icons.EDIT_OUTLINED, icon_size=16, on_click=lambda e: self._edit_rule_dialog(rule, after)),
                ft.IconButton(ft.Icons.DELETE_OUTLINE, icon_size=16, icon_color=DANGER, on_click=lambda e: self._delete_rule(rule.id, after)),
            ],
            spacing=4,
        )

    def _delete_rule(self, rule_id: int, on_change=None):
        TaskService.delete_rule(rule_id)
        self.app.snack("规则已删除", PRIMARY)
        if on_change:
            on_change()
        else:
            self.app.refresh()

    def _build_name_icon(self, initial_title="", initial_icon="⭐"):
        """构造「任务名称 + 图标」输入框；输入名称时按关键词自动生成图标，也可手动改写。"""
        state = {"manual": False}

        def on_icon_change(e):
            state["manual"] = True

        icon = ft.TextField(
            label="图标 emoji", value=initial_icon or "⭐", width=110,
            border_radius=12, on_change=on_icon_change,
        )

        def on_title_change(e):
            if state["manual"]:
                return
            emoji = TaskService.guess_icon(e.control.value)
            if emoji and emoji != icon.value:
                icon.value = emoji
                try:
                    icon.update()
                except Exception:
                    pass

        title = ft.TextField(
            label="任务名称", value=initial_title, border_radius=12, on_change=on_title_change
        )
        return title, icon

    def _edit_rule_dialog(self, rule, on_change=None):
        title, icon = self._build_name_icon(rule.title, rule.icon)
        amount = ft.TextField(label="分数", value=str(rule.amount), width=150, keyboard_type=ft.KeyboardType.NUMBER, border_radius=12)

        def submit(e):
            try:
                value = float(amount.value)
            except ValueError:
                self.app.snack("请输入有效分数", DANGER)
                return
            TaskService.update_rule(rule.id, title.value, icon.value, value, rule.category)
            self.app.page.pop_dialog()
            self.app.snack("规则已更新", PRIMARY)
            if on_change:
                on_change()
            else:
                self.app.refresh()

        dlg = ft.AlertDialog(
            title=ft.Text("编辑规则"),
            content=ft.Column([title, ft.Row([icon, amount], spacing=10)], spacing=12, width=300, tight=True),
            actions=[
                ft.TextButton("取消", on_click=lambda e: self.app.page.pop_dialog()),
                ft.FilledButton("保存", on_click=submit),
            ],
        )
        self.app.page.show_dialog(dlg)

    def _add_rule_dialog(self, category: str = "good", on_change=None):
        titles = {"good": "添加奖励规则", "bad": "添加惩罚规则", "study": "添加学习激励规则"}
        labels = {"good": "分数（正数）", "bad": "分数（负数）", "study": "金币数（正数）"}
        defaults = {"good": "5", "bad": "-5", "study": "2"}
        title, icon = self._build_name_icon("", "⭐")
        amount = ft.TextField(
            label=labels.get(category, "分数"),
            value=defaults.get(category, "5"),
            width=150,
            keyboard_type=ft.KeyboardType.NUMBER,
            border_radius=12,
        )

        def submit(e):
            try:
                value = float(amount.value or 0)
            except ValueError:
                self.app.snack("请输入有效分数", DANGER)
                return
            TaskService.add_rule(title.value or "新任务", icon.value, value, category)
            self.app.page.pop_dialog()
            self.app.snack("规则已添加", PRIMARY)
            if on_change:
                on_change()
            else:
                self.app.refresh()

        self.app.page.show_dialog(
            ft.AlertDialog(
                modal=True,
                title=ft.Text(titles.get(category, "添加规则")),
                content=ft.Column([title, ft.Row([icon, amount], spacing=10)], spacing=12, width=300),
                actions=[
                    ft.TextButton("取消", on_click=lambda e: self.app.page.pop_dialog()),
                    ft.FilledButton("保存", on_click=submit),
                ],
            )
        )

    # ------------------------------------------------------------------ #
    # 奖品库
    # ------------------------------------------------------------------ #
    def _wish_section(self) -> ft.Control:
        wishes = BankService.list_wishes(only_enabled=False)
        rows = [self._wish_row(w) for w in wishes]
        return ft.Column(
            [
                ft.ExpansionTile(
                    title=ft.Text("心愿奖品库", size=16, weight=ft.FontWeight.BOLD),
                    subtitle=ft.Text(f"共 {len(wishes)} 件商品", size=12, color=MUTED),
                    affinity=ft.TileAffinity.LEADING,
                    maintain_state=True,
                    controls=[
                        ft.Container(
                            padding=ft.Padding(10, 0, 10, 10),
                            content=ft.Column(
                                [
                                    ft.Row([ft.Container(expand=True), ft.TextButton("＋ 添加新奖品", on_click=lambda e: self._add_wish_dialog())]),
                                    ft.Column(rows, spacing=8) if rows else ft.Text("暂无奖品", color=MUTED),
                                ]
                            )
                        )
                    ]
                )
            ],
            spacing=10,
        )

    # ------------------------------------------------------------------ #
    # 抽奖管理
    # ------------------------------------------------------------------ #
    def _lottery_section(self) -> ft.Control:
        cost = LotteryService.get_cost()
        enabled = LotteryService.get_enabled()

        # 眼睛开关：控制孩子端是否显示抽奖
        eye_btn = ft.IconButton(
            icon=ft.Icons.VISIBILITY if enabled else ft.Icons.VISIBILITY_OFF,
            icon_color=PRIMARY if enabled else MUTED,
            icon_size=20,
            tooltip="孩子端可见，点击关闭" if enabled else "孩子端已隐藏，点击开启",
        )
        eye_hint = ft.Text(
            "孩子端可见" if enabled else "孩子端已隐藏",
            size=11,
            color=PRIMARY if enabled else MUTED,
        )

        def toggle_enabled(e):
            new_value = not LotteryService.get_enabled()
            LotteryService.set_enabled(new_value)
            eye_btn.icon = ft.Icons.VISIBILITY if new_value else ft.Icons.VISIBILITY_OFF
            eye_btn.icon_color = PRIMARY if new_value else MUTED
            eye_btn.tooltip = "孩子端可见，点击关闭" if new_value else "孩子端已隐藏，点击开启"
            eye_hint.value = "孩子端可见" if new_value else "孩子端已隐藏"
            eye_hint.color = PRIMARY if new_value else MUTED
            try:
                eye_btn.update()
                eye_hint.update()
            except Exception:
                pass
            self.app.snack(
                "抽奖已开启，孩子端可以抽奖" if new_value else "抽奖已关闭，孩子端不再显示",
                PRIMARY,
            )

        eye_btn.on_click = toggle_enabled

        cost_currency = ft.Dropdown(
            options=[ft.dropdown.Option("coin", "金币"), ft.dropdown.Option("cny", "人民币")],
            value=LotteryService.get_cost_currency(),
            width=110,
            height=56,
            text_size=14,
            border_radius=10,
        )
        cost_field = ft.TextField(
            label="单价",
            value=str(cost),
            width=110,
            height=56,
            text_size=14,
            border_radius=10,
            keyboard_type=ft.KeyboardType.NUMBER,
        )
        limit_field = ft.TextField(
            label="每月次数(0不限)",
            value=str(LotteryService.get_monthly_limit()),
            width=140,
            height=56,
            text_size=14,
            border_radius=10,
            keyboard_type=ft.KeyboardType.NUMBER,
        )

        def save_cost(e):
            try:
                new_cost = float(cost_field.value)
            except (TypeError, ValueError):
                self.app.snack("请输入有效的抽奖单价", DANGER)
                return
            try:
                new_limit = int(float(limit_field.value or 0))
            except (TypeError, ValueError):
                self.app.snack("请输入有效的每月次数", DANGER)
                return
            LotteryService.set_cost(new_cost)
            LotteryService.set_cost_currency(cost_currency.value)
            LotteryService.set_monthly_limit(new_limit)
            unit = "金币" if cost_currency.value == "coin" else "人民币"
            limit_txt = "不限次数" if new_limit <= 0 else f"每月上限 {new_limit} 次"
            self.app.snack(f"抽奖单价已设为 {new_cost:g} {unit}，{limit_txt}", PRIMARY)

        subtitle = ft.Text("", size=12, color=MUTED)
        rows_col = ft.Column(spacing=8)

        def build_row(it):
            color = PRIMARY if it.category == "reward" else DANGER
            if not it.enabled:
                color = ft.Colors.GREY_400

            slider = ft.Slider(
                value=it.probability,
                min=0,
                max=1,
                divisions=100,
                label="{value}%",
                expand=True,
                active_color=color,
            )

            def on_slider_end(e, item_id=it.id):
                LotteryService.update_probability(item_id, e.control.value)
                reload_rows()

            slider.on_change_end = on_slider_end

            return ft.Container(
                padding=ft.Padding(8, 4, 8, 4),
                bgcolor="#FAFAFA",
                border_radius=10,
                content=ft.Column(
                    [
                        ft.Row(
                            [
                                ft.Text(it.icon or "🎁", size=16),
                                ft.Text(
                                    f"奖项：{it.title}",
                                    size=12,
                                    expand=True,
                                    max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS,
                                ),
                                ft.IconButton(
                                    ft.Icons.EDIT,
                                    icon_size=16,
                                    on_click=lambda e, item_id=it.id: self._edit_lottery_dlg(item_id, reload_rows),
                                ),
                                ft.IconButton(
                                    ft.Icons.DELETE_OUTLINE,
                                    icon_size=16,
                                    icon_color=DANGER,
                                    on_click=lambda e, item_id=it.id: self._delete_lottery(item_id, reload_rows),
                                ),
                            ],
                            spacing=4,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        ),
                        ft.Row(
                            [
                                slider,
                                ft.Text(
                                    f"{it.probability:.0%}",
                                    size=12,
                                    weight=ft.FontWeight.BOLD,
                                    color=color,
                                    width=44,
                                    text_align=ft.TextAlign.RIGHT,
                                ),
                            ],
                            spacing=8,
                        ),
                    ],
                    spacing=2,
                ),
            )

        def reload_rows():
            """就地重建奖项列表，避免整页刷新导致跳回主界面。"""
            latest = LotteryService.list_items(only_enabled=False)
            rows_col.controls = [build_row(it) for it in latest] or [
                ft.Text("暂无奖项", size=12, color=MUTED)
            ]
            try:
                rows_col.update()
            except Exception:
                pass
            en = [it for it in latest if it.enabled]
            subtitle.value = (
                f"共 {len(latest)} 项 · 启用 {len(en)} 项 · "
                f"概率和 {sum(it.probability for it in en):.1%}"
            )
            try:
                subtitle.update()
            except Exception:
                pass

        reload_rows()

        def do_reset_prob(e):
            LotteryService.reset_equal_probability()
            reload_rows()
            self.app.snack("已恢复为等概率", PRIMARY)

        return ft.Column(
            [
                ft.ExpansionTile(
                    title=ft.Row(
                        [
                            ft.Text("抽奖管理", size=16, weight=ft.FontWeight.BOLD),
                            eye_btn,
                            eye_hint,
                        ],
                        spacing=2,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    subtitle=subtitle,
                    affinity=ft.TileAffinity.LEADING,
                    maintain_state=True,
                    controls=[
                        ft.Container(
                            padding=ft.Padding(10, 0, 10, 10),
                            content=ft.Column(
                                [
                                    ft.Row(
                                        [
                                            cost_currency,
                                            cost_field,
                                            limit_field,
                                            ft.FilledButton("保存", icon=ft.Icons.SAVE, on_click=save_cost),
                                        ],
                                        alignment=ft.MainAxisAlignment.START,
                                        spacing=10,
                                        wrap=True,
                                        run_spacing=8,
                                    ),
                                    ft.Text("修改任意一项概率，其余项会按比例自动调节，使总和保持 100%。", size=12, color=MUTED),
                                    ft.Row(
                                        [
                                            ft.Container(expand=True),
                                            ft.TextButton("恢复等概率", icon=ft.Icons.REFRESH, on_click=do_reset_prob),
                                            ft.TextButton("＋ 添加奖项", icon=ft.Icons.ADD, on_click=lambda e: self._add_lottery_dlg(reload_rows)),
                                        ],
                                        spacing=8,
                                    ),
                                    card(rows_col),
                                ]
                            )
                        )
                    ]
                )
            ],
            spacing=10,
        )

    def _delete_lottery(self, item_id: int, on_change=None):
        LotteryService.delete_item(item_id)
        self.app.snack("奖项已删除", MUTED)
        if on_change:
            on_change()
        else:
            self.app.refresh()

    def _add_lottery_dlg(self, on_change=None):
        title = ft.TextField(label="奖项名称", hint_text="如：小鱼一袋")
        icon = ft.TextField(label="图标 Emoji", value="🎁")

        def submit(e):
            if not title.value.strip():
                self.app.snack("请填写奖项名称", DANGER)
                return
            LotteryService.add_item(title.value.strip(), icon.value.strip() or "🎁", 0.0, "reward")
            self.app.page.pop_dialog()
            self.app.snack("奖项已添加", PRIMARY)
            if on_change:
                on_change()
            else:
                self.app.refresh()

        self.app.page.show_dialog(
            ft.AlertDialog(
                title=ft.Text("添加抽奖奖项"),
                content=ft.Column([title, icon], tight=True),
                actions=[ft.TextButton("取消", on_click=lambda e: self.app.page.pop_dialog()), ft.FilledButton("添加", on_click=submit)],
            )
        )

    def _edit_lottery_dlg(self, item_id: int, on_change=None):
        item = LotteryService.get_item(item_id)
        if item is None:
            return
        title = ft.TextField(label="奖项名称", value=item.title)
        icon = ft.TextField(label="图标 Emoji", value=item.icon)

        def submit(e):
            if not title.value.strip():
                self.app.snack("请填写奖项名称", DANGER)
                return
            LotteryService.update_item(item_id, title.value.strip(), icon.value.strip() or "🎁", item.amount, item.category)
            self.app.page.pop_dialog()
            self.app.snack("奖项已更新", PRIMARY)
            if on_change:
                on_change()
            else:
                self.app.refresh()

        self.app.page.show_dialog(
            ft.AlertDialog(
                title=ft.Text("编辑抽奖奖项"),
                content=ft.Column([title, icon], tight=True),
                actions=[ft.TextButton("取消", on_click=lambda e: self.app.page.pop_dialog()), ft.FilledButton("保存", on_click=submit)],
            )
        )

    def _central_bank_section(self, parent) -> ft.Control:
        return ft.Column(
            [
                section("中央银行控制台（行长）"),
                card(
                    ft.Column([
                        ft.Row(
                            [
                                ft.Icon(ft.Icons.ACCOUNT_BALANCE, color=PRIMARY, size=30),
                                ft.Column(
                                    [
                                        ft.Text("央行储备总额 (Vault)", size=12, color=MUTED),
                                        ft.Row([
                                            ft.Text(f"{parent.balance:g} {config.CURRENCY_SYMBOL}", size=16, weight=ft.FontWeight.BOLD),
                                            ft.Text(" / ", color=MUTED),
                                            ft.Text(f"¥{parent.cny_balance:.2f}", size=16, weight=ft.FontWeight.BOLD, color=ACCENT),
                                            ft.Text(" / ", color=MUTED),
                                            ft.Text(f"实: ¥{parent.real_balance:.2f}", size=16, weight=ft.FontWeight.BOLD, color=BLUE),
                                        ], wrap=True, spacing=2)
                                    ],
                                    spacing=0,
                                    expand=True,
                                ),
                            ],
                            spacing=15,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        ),
                        ft.Row([
                            ft.FilledButton("投放金币", icon=ft.Icons.ADD, on_click=lambda e: self._inject_dlg(parent, "coin"), height=32, style=ft.ButtonStyle(padding=ft.Padding(8, 0, 8, 0))),
                            ft.FilledButton("投放人民币", icon=ft.Icons.ADD, on_click=lambda e: self._inject_dlg(parent, "cny"), height=32, style=ft.ButtonStyle(padding=ft.Padding(8, 0, 8, 0))),
                        ], spacing=6, wrap=True),
                        ft.Divider(height=1, color=ft.Colors.BLACK_12),
                        ft.TextButton("查看央行流水账单", icon=ft.Icons.LIST_ALT, on_click=lambda e: self._show_parent_tx_dlg(parent))
                    ])
                ),
            ],
            spacing=10,
        )

    def _show_parent_tx_dlg(self, parent):
        today = datetime.now()
        list_col = ft.Column(scroll=ft.ScrollMode.AUTO, tight=True, spacing=10)

        range_dd = ft.Dropdown(
            value="all",
            options=[
                ft.dropdown.Option("all", "全部时间"),
                ft.dropdown.Option("today", "今天"),
                ft.dropdown.Option("week", "最近一周"),
                ft.dropdown.Option("month", "最近一月"),
                ft.dropdown.Option("custom", "自定义区间"),
            ],
            width=130,
            height=48,
            text_size=13,
            border=ft.OutlineInputBorder(border_radius=10),
        )
        custom_range = {"start": None, "end": None}

        def compute_range():
            tr = range_dd.value
            if tr == "today":
                return today.replace(hour=0, minute=0, second=0, microsecond=0), None
            if tr == "week":
                return today - timedelta(days=7), None
            if tr == "month":
                return today - timedelta(days=30), None
            if tr == "custom":
                return custom_range["start"], custom_range["end"]
            return None, None

        def current_rows():
            start, end = compute_range()
            return BankService.list_transactions(
                parent.id, limit=500, start_date=start, end_date=end
            )

        def tx_row(tx):
            positive = tx.amount >= 0
            unit = config.CURRENCY_SYMBOL if tx.currency == "coin" else "元"
            return ft.Row([
                ft.Text(tx.created_at.strftime("%m-%d %H:%M"), size=11, color=MUTED),
                ft.Text(sub_account_label(tx.sub_account), size=11, color=BLUE, width=60),
                ft.Text(tx.reason, size=13, expand=True),
                ft.Text(
                    f"{'+' if positive else ''}{tx.amount:g}{unit}",
                    size=12,
                    color=PRIMARY if positive else DANGER,
                ),
            ], spacing=8)

        def reload(e=None):
            rows = current_rows()
            list_col.controls = (
                [tx_row(t) for t in rows]
                if rows
                else [ft.Text("该时间范围内没有流水记录", size=13, color=MUTED)]
            )
            try:
                list_col.update()
            except Exception:
                pass

        def apply_custom_range(start, end):
            custom_range["start"] = start
            custom_range["end"] = end
            reload()

        def pick_range():
            open_date_range_picker(
                self.app.page, custom_range["start"], custom_range["end"], apply_custom_range
            )

        def on_range_change(e):
            if range_dd.value == "custom":
                pick_range()
            else:
                reload()

        range_dd.on_select = on_range_change

        def do_export(e):
            rows = current_rows()
            if not rows:
                self.app.snack("当前时间范围内没有可导出的流水", MUTED)
                return
            data = [["时间", "账户", "类型", "备注", "币种", "发生交易额", "交易后余额", "经办人"]]
            for t in rows:
                data.append([
                    t.created_at.strftime("%Y-%m-%d %H:%M:%S"),
                    sub_account_label(t.sub_account),
                    tx_title(t),
                    t.reason or "",
                    "金币" if t.currency == "coin" else "人民币",
                    f"{t.amount:g}",
                    f"{t.balance_after:g}",
                    t.operator or "",
                ])
            fname = f"央行流水_{parent.name}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
            self.app.export_bytes(
                fname, csv_bytes(data), "导出成功",
                lambda p: f"央行流水已导出到：\n{p}\n共 {len(rows)} 笔。",
            )

        reload()

        self.app.page.show_dialog(
            ft.AlertDialog(
                title=ft.Text("央行流水账单"),
                content=ft.Column(
                    [
                        ft.Row(
                            [
                                range_dd,
                                ft.FilledButton("查询", on_click=reload),
                            ],
                            spacing=8,
                            wrap=True,
                        ),
                        ft.Divider(height=1, color=ft.Colors.BLACK_12),
                        list_col,
                    ],
                    tight=True,
                    width=300,
                    spacing=10,
                ),
                actions=[
                    ft.TextButton("导出CSV", icon=ft.Icons.FILE_DOWNLOAD_OUTLINED, on_click=do_export),
                    ft.TextButton("关闭", on_click=lambda e: self.app.page.pop_dialog()),
                ],
            )
        )

    def _inject_dlg(self, parent, currency):
        title = f"央行{'金币' if currency=='coin' else '人民币'}投放"
        amount = ft.TextField(label="投放金额", value="1000", keyboard_type=ft.KeyboardType.NUMBER, border_radius=12)
        
        def submit(e):
            try:
                amt = float(amount.value or 0)
                if amt <= 0: raise ValueError
                BankService.inject_currency(parent.id, amt, currency)
                self.app.page.pop_dialog()
                self.app.snack(f"{'金币' if currency=='coin' else '人民币'}投放成功！", PRIMARY)
                self.app.refresh()
            except ValueError:
                self.app.snack("请输入有效金额", DANGER)
        
        self.app.page.show_dialog(
            ft.AlertDialog(
                title=ft.Text(title),
                content=amount,
                actions=[ft.TextButton("取消", on_click=lambda e: self.app.page.pop_dialog()), ft.FilledButton("确定投放", on_click=submit)],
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

    def _wish_row(self, wish) -> ft.Control:
        return ft.Row(
            [
                ft.Text(wish.icon or "🎁", size=20),
                ft.Text(wish.name, size=14, expand=True),
                ft.Text(f"{fmt(wish.price)} 币", size=13, weight=ft.FontWeight.W_600, color=ACCENT),
                ft.Text(f"剩 {wish.stock}", size=11, color=MUTED) if wish.stock >= 0 else ft.Container(),
                ft.IconButton(ft.Icons.EDIT_OUTLINED, icon_size=16, on_click=lambda e: self._edit_wish_dialog(wish)),
                ft.IconButton(ft.Icons.DELETE_OUTLINE, icon_size=16, icon_color=DANGER, on_click=lambda e: self._delete_wish(wish.id)),
            ],
            spacing=4,
        )

    def _delete_wish(self, wish_id: int):
        BankService.delete_wish(wish_id)
        self.app.snack("奖品已删除", PRIMARY)
        self.app.refresh()

    def _edit_wish_dialog(self, wish):
        name = ft.TextField(label="奖品名称", value=wish.name, border_radius=12)
        icon = ft.TextField(label="图标 emoji", value=wish.icon, width=110, border_radius=12)
        price = ft.TextField(label="所需币数", value=str(wish.price), width=130, keyboard_type=ft.KeyboardType.NUMBER, border_radius=12)

        def submit(e):
            try:
                BankService.update_wish(wish.id, name.value, icon.value, float(price.value))
            except ValueError:
                self.app.snack("请输入有效分数", DANGER)
                return
            self.app.page.pop_dialog()
            self.app.snack("奖品已更新", PRIMARY)
            self.app.refresh()

        dlg = ft.AlertDialog(
            title=ft.Text("编辑奖品"),
            content=ft.Column([name, ft.Row([icon, price], spacing=10)], spacing=12, width=300, tight=True),
            actions=[
                ft.TextButton("取消", on_click=lambda e: self.app.page.pop_dialog()),
                ft.FilledButton("保存", on_click=submit),
            ],
        )
        self.app.page.show_dialog(dlg)

    def _add_wish_dialog(self):
        name = ft.TextField(label="奖品名称", border=ft.OutlineInputBorder(border_radius=12))
        icon = ft.TextField(label="图标 emoji", value="🎁", width=110, border=ft.OutlineInputBorder(border_radius=12))
        price = ft.TextField(label="所需币数", value="30", width=130, keyboard_type=ft.KeyboardType.NUMBER, border=ft.OutlineInputBorder(border_radius=12))

        def submit(e):
            try:
                BankService.add_wish(name.value or "新奖品", icon.value, float(price.value or 0))
            except ValueError:
                self.app.snack("请输入有效币数", DANGER)
                return
            self.app.page.pop_dialog()
            self.app.snack("奖品已上架", PRIMARY)
            self.app.refresh()

        self.app.page.show_dialog(
            ft.AlertDialog(
                modal=True,
                title=ft.Text("添加心愿奖品"),
                content=ft.Column([name, ft.Row([icon, price], spacing=10)], spacing=12, width=300),
                actions=[
                    ft.TextButton("取消", on_click=lambda e: self.app.page.pop_dialog()),
                    ft.FilledButton("上架", on_click=submit),
                ],
            )
        )

    # ------------------------------------------------------------------ #
    # 投资金审批
    # ------------------------------------------------------------------ #
    def _investment_approval_section(self) -> ft.Control:
        pending = BankService.list_investment_requests(status="pending")
        if not pending:
            return ft.Container()
        
        body = ft.Column([self._investment_approval_row(req) for req in pending], spacing=10)
        return ft.Column([section(f"投资基金申请（{len(pending)}）"), card(body)], spacing=10)

    def _investment_approval_row(self, req) -> ft.Control:
        kid = BankService.get_account(req.account_id)
        return ft.Row(
            [
                ft.Text("💰", size=18),
                ft.Column(
                    [
                        ft.Text(f"{kid.name} · {req.amount}元", size=14, weight=ft.FontWeight.W_600),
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
        try:
            voice_service.suppress_next_announce()   # 用「审批通过」提示音替代默认到账播报
            BankService.approve_investment_request(request_id, self.app.current.name)
        except Exception as exc:
            voice_service.clear_suppress()
            self.app.snack(f"操作失败: {exc}", DANGER)
            return
        voice_service.approve()
        self.app.alert("批准成功", "该笔投资申请已通过并入账")
        self.app.refresh()

    def _reject_investment(self, request_id: int):
        try:
            BankService.reject_investment_request(request_id)
            voice_service.reject()
            self.app.snack("已驳回申请", ACCENT)
            self.app.refresh()
        except Exception as e:
            self.app.snack(f"操作失败: {str(e)}", DANGER)

    # ------------------------------------------------------------------ #
    # 汇率设置
    # ------------------------------------------------------------------ #
    def _fx_rate_section(self) -> ft.Control:
        return ft.Column(
            [
                section("外汇汇率设置"),
                card(
                    ft.Row(
                        [
                            ft.Text("金币 / 人民币 汇率：", size=14),
                            ft.Text(f"1:{config.FX_MID_RATE}", weight=ft.FontWeight.BOLD),
                            ft.Container(expand=True),
                            ft.TextButton("调整汇率", on_click=lambda e: self._update_fx_dlg()),
                        ]
                    )
                ),
            ],
            spacing=10,
        )

    def _update_fx_dlg(self):
        rate = ft.TextField(label="人民币/金币 中间价", value=str(config.FX_MID_RATE))
        def submit(e):
            # 这里简单修改内存 config，实际应持久化
            try:
                config.FX_MID_RATE = float(rate.value)
                self.app.snack("汇率已更新（暂存）", PRIMARY)
            except: pass
            self.app.page.pop_dialog()
            self.app.refresh()

        dlg = ft.AlertDialog(
            title=ft.Text("汇率调整"),
            content=rate,
            actions=[ft.TextButton("取消", on_click=lambda e: self.app.page.pop_dialog()), ft.FilledButton("更新", on_click=submit)],
        )
        self.app.page.show_dialog(dlg)

    # ------------------------------------------------------------------ #
    # 账户设置
    # ------------------------------------------------------------------ #
    def _account_settings_section(self) -> ft.Control:
        kids = TaskService.list_kids()
        # 销户子类的列表
        close_acc_list = ft.Column([self._account_row(k) for k in kids], spacing=0)

        return ft.Column(
            [
                section("安全与成员管理"),
                card(
                    ft.Column([
                        # 修改密码
                        ft.ListTile(
                            leading=ft.Icon(ft.Icons.LOCK_OUTLINED, color=BLUE),
                            title=ft.Text("修改家长管理密码"),
                            on_click=lambda e: self._change_pin_dlg(),
                        ),
                        ft.Divider(height=1, color=ft.Colors.BLACK_12),
                        
                        # 账户管理大类
                        ft.ExpansionTile(
                            title=ft.Text("账户管理", weight=ft.FontWeight.W_600),
                            leading=ft.Icon(ft.Icons.MANAGE_ACCOUNTS, color=PRIMARY),
                            affinity=ft.TileAffinity.LEADING,
                            controls=[
                                # 子类1：添加新成员
                                ft.ListTile(
                                    leading=ft.Icon(ft.Icons.PERSON_ADD_OUTLINED, size=18),
                                    title=ft.Text("添加新账户成员", size=14),
                                    on_click=lambda e: self._add_kid_dlg(),
                                ),
                                # 子类2：销户
                                ft.ExpansionTile(
                                    title=ft.Text("成员销户 (慎重)", size=14, color=DANGER),
                                    leading=ft.Icon(ft.Icons.PERSON_REMOVE_OUTLINED, size=18, color=DANGER),
                                    affinity=ft.TileAffinity.LEADING,
                                    controls=[
                                        ft.Container(
                                            padding=ft.Padding(16, 0, 0, 0),
                                            content=close_acc_list if kids else ft.Text("暂无成员", color=MUTED, size=12)
                                        )
                                    ]
                                )
                            ]
                        ),
                    ], spacing=0)
                ),
            ],
            spacing=10,
        )

    def _account_row(self, acc) -> ft.Control:
        return ft.ListTile(
            leading=ft.Text(acc.avatar or "🧒", size=18),
            title=ft.Text(acc.name, size=14),
            trailing=ft.IconButton(ft.Icons.DELETE_FOREVER, icon_color=DANGER, on_click=lambda e: self._delete_acc_dlg(acc)),
        )

    def _delete_acc_dlg(self, acc):
        if acc.id == self.app.current.id:
            self.app.snack("不能注销当前登录账户", DANGER)
            return
            
        def confirm(e):
            BankService.delete_account(acc.id)
            self.app.page.pop_dialog()
            self.app.snack(f"账户 {acc.name} 已注销", PRIMARY)
            self.app.refresh()

        self.app.page.show_dialog(
            ft.AlertDialog(
                title=ft.Text("确认销户"),
                content=ft.Text(f"确定要注销 {acc.name} 的账户吗？此操作不可撤销，所有余额和流水将丢失。"),
                actions=[
                    ft.TextButton("取消", on_click=lambda e: self.app.page.pop_dialog()),
                    ft.FilledButton("确定注销", on_click=confirm, bgcolor=DANGER),
                ],
            )
        )

    # ------------------------------------------------------------------ #
    # 数据导入 / 导出（同步）
    # ------------------------------------------------------------------ #
    def _data_sync_section(self) -> ft.Control:
        fp = self.app._file_picker
        fp.on_result = self._on_import_result
        return ft.Column(
            [
                section("数据导入 / 导出（备份与同步）"),
                card(
                    ft.Column(
                        [
                            ft.Text(
                                "导出可把全部账户、流水、规则、奖品等保存为 JSON 文件；"
                                "导入会将文件中的数据合并到当前库（自动去重，不会覆盖已有数据）。",
                                size=12,
                                color=MUTED,
                            ),
                            ft.Row(
                                [
                                    ft.FilledButton(
                                        "导出全部数据",
                                        icon=ft.Icons.FILE_DOWNLOAD_OUTLINED,
                                        on_click=lambda e: self._do_export(),
                                    ),
                                    ft.OutlinedButton(
                                        "导入数据文件",
                                        icon=ft.Icons.FILE_UPLOAD_OUTLINED,
                                        action=ft.PickFiles(
                                            fp,
                                            dialog_title="选择要导入的 JSON 文件",
                                            allowed_extensions=["json"],
                                            file_type=ft.FilePickerFileType.CUSTOM,
                                            with_data=True,
                                        ),
                                    ),
                                ],
                                spacing=10,
                            ),
                        ],
                        spacing=10,
                    )
                ),
            ],
            spacing=10,
        )

    def _do_export(self):
        self.app.page.run_task(self._export_task)

    async def _export_task(self):
        from datetime import datetime as _dt
        fp = self.app._file_picker
        default_name = f"bank_backup_{_dt.now().strftime('%Y%m%d_%H%M%S')}.json"
        try:
            text, stats = DataService.export_text()
        except Exception as exc:
            self.app.snack(f"导出失败：{exc}", DANGER)
            return
        try:
            path = await fp.save_file(
                dialog_title="选择导出位置",
                file_name=default_name,
                allowed_extensions=["json"],
                file_type=ft.FilePickerFileType.CUSTOM,
                src_bytes=text.encode("utf-8"),
            )
        except Exception as exc:
            self.app.snack(f"导出失败：{exc}", DANGER)
            return
        if path is None:
            return
        total = sum(stats.values())
        self.app.alert(
            "导出成功",
            f"数据已保存到：\n{path}\n\n共导出 {total} 条记录。"
        )

    def _on_import_result(self, e: ft.FilePickerResultEvent):
        if not e.files:
            return
        self._run_import(e.files[0])

    def _run_import(self, picked: ft.FilePickerFile):
        try:
            if getattr(picked, "bytes", None):
                text = bytes(picked.bytes).decode("utf-8")
            elif picked.path:
                with open(picked.path, "r", encoding="utf-8") as f:
                    text = f.read()
            else:
                self.app.snack("无法读取所选文件内容", DANGER)
                return
            stats = DataService.import_text(text)
        except Exception as exc:
            self.app.snack(f"导入失败：{exc}", DANGER)
            return
        total = sum(stats.values())
        detail = "\n".join(
            f"  · {k}: +{v}" for k, v in stats.items() if v > 0
        ) or "  （全部数据已存在，无新增）"
        self.app.alert(
            "导入完成",
            f"本次新增 {total} 条记录：\n{detail}"
        )
        self.app.refresh()

    # ------------------------------------------------------------------ #
    def _change_pin_dlg(self):
        new_pin = ft.TextField(label="新密码", password=True, can_reveal_password=True)
        def submit(e):
            BankService.update_pin(self.app.current.id, new_pin.value)
            self.app.snack("密码已修改", PRIMARY)
            self.app.page.pop_dialog()
        
        dlg = ft.AlertDialog(
            title=ft.Text("修改密码"),
            content=new_pin,
            actions=[ft.TextButton("取消", on_click=lambda e: self.app.page.pop_dialog()), ft.FilledButton("保存", on_click=submit)],
        )
        self.app.page.show_dialog(dlg)
