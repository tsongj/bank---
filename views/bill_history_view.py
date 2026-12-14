"""电子账单：银行流水 + 本月收支汇总，红蓝图标区分奖惩。"""
from datetime import datetime, timedelta

import flet as ft

from services.bank_service import BankService
from services.task_service import TaskService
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
    section,
    sub_account_label,
    tx_title,
    tx_visual,
)


class BillHistoryView:
    def __init__(self, app):
        self.app = app

    def build(self) -> ft.Control:
        # 获取当前选中的子账户（来自 KidHomeView 的跳转）
        target_sub = getattr(self.app, "bill_sub_account", "all")
        
        # 家长可切换查看不同孩子的账单
        kids = TaskService.list_kids()
        if self.app.current.role == "parent" and kids:
            if self.app.bill_account_id not in [k.id for k in kids]:
                self.app.bill_account_id = kids[0].id
            account = next(k for k in kids if k.id == self.app.bill_account_id)
            selector = ft.Row(
                [ft.Text("查看账户：", size=13, color=MUTED)]
                + [
                    ft.TextButton(k.name, on_click=lambda e, kid_id=k.id: self._switch(kid_id), 
                                  style=ft.ButtonStyle(color=PRIMARY if k.id == account.id else MUTED))
                    for k in kids
                ],
                spacing=6,
            )
        else:
            account = BankService.get_account(self.app.current.id)
            selector = ft.Text(f"账户：{account.name}", size=13, color=MUTED)

        # 筛选器
        sub_filter = ft.SegmentedButton(
            selected=[target_sub],
            segments=[
                ft.Segment("all", label=ft.Text("全部", size=12)),
                ft.Segment("main", label=ft.Text("主账户", size=12)),
                ft.Segment("loan", label=ft.Text("贷款", size=12)),
                ft.Segment("welfare", label=ft.Text("福利", size=12)),
            ],
            show_selected_icon=False,
        )
        sub_filter.on_change = lambda e: self._update_filter(sub=list(e.control.selected)[0])

        now = datetime.now()
        tr = getattr(self.app, "bill_time_range", "all")

        # 时间筛选：与「央行流水账单」一致的下拉 + 按钮式区间选择
        time_filter = ft.Dropdown(
            value=tr,
            options=[
                ft.dropdown.Option("all", "全部时间"),
                ft.dropdown.Option("today", "今天"),
                ft.dropdown.Option("week", "最近一周"),
                ft.dropdown.Option("month", "最近一月"),
                ft.dropdown.Option("custom", "自定义区间"),
            ],
            width=130,
            height=48,
            border=ft.OutlineInputBorder(border_radius=10),
            text_size=13,
        )
        time_filter.on_select = lambda e: self._on_time_change(e.control.value)

        custom_start = getattr(self.app, "bill_start_date", None)
        custom_end = getattr(self.app, "bill_end_date", None)

        start_date = None
        end_date = None
        if tr == "today":
            start_date = now.replace(hour=0, minute=0, second=0, microsecond=0)
        elif tr == "week":
            start_date = now - timedelta(days=7)
        elif tr == "month":
            start_date = now - timedelta(days=30)
        elif tr == "custom":
            start_date = custom_start
            end_date = custom_end

        rows = BankService.list_transactions(
            account.id,
            limit=200,
            sub_account=None if target_sub == "all" else target_sub,
            start_date=start_date,
            end_date=end_date,
        )

        def do_export(e):
            if not rows:
                self.app.snack("当前筛选范围内没有可导出的流水", MUTED)
                return
            data = [["时间", "用户", "账户", "类型", "备注", "币种", "发生交易额", "交易后余额", "经办人"]]
            for t in rows:
                data.append([
                    t.created_at.strftime("%Y-%m-%d %H:%M:%S"),
                    account.name,
                    sub_account_label(t.sub_account),
                    tx_title(t),
                    t.reason or "",
                    "金币" if t.currency == "coin" else "人民币",
                    f"{t.amount:g}",
                    f"{t.balance_after:g}",
                    t.operator or "",
                ])
            fname = f"{account.name}_账单_{now.strftime('%Y%m%d_%H%M%S')}.csv"
            self.app.export_bytes(
                fname, csv_bytes(data), "导出成功",
                lambda p: f"账单已导出到：\n{p}\n共 {len(rows)} 笔。",
            )

        month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        income, expense = BankService.flow_between(account.id, month_start, now)

        body = [
            selector,
            self._summary(account, now, income, expense),
            section("账单筛选"),
            card(
                ft.Column(
                    [
                        ft.Row(
                            [
                                sub_filter,
                                time_filter,
                                ft.TextButton(
                                    "导出账单",
                                    icon=ft.Icons.FILE_DOWNLOAD_OUTLINED,
                                    on_click=do_export,
                                ),
                            ],
                            alignment=ft.MainAxisAlignment.START,
                            vertical_alignment=ft.CrossAxisAlignment.CENTER,
                            spacing=8,
                            wrap=True,
                        ),
                    ],
                    spacing=8,
                )
            ),
            section(f"流水明细（{len(rows)} 笔）"),
        ]
        if rows:
            body.append(card(ft.Column([self._tx_row(tx) for tx in rows], spacing=12)))
        else:
            body.append(card(ft.Text("没有找到符合条件的流水记录", size=13, color=MUTED)))

        return ft.Container(
            expand=True,
            padding=14,
            content=ft.Column(body, scroll=ft.ScrollMode.AUTO, spacing=14, expand=True),
        )

    def _update_filter(self, sub=None, time=None):
        if sub is not None:
            self.app.bill_sub_account = sub
        if time is not None:
            self.app.bill_time_range = time
            if time != "custom":
                # 切换到非自定义模式时清空自定义日期
                self.app.bill_start_date = None
                self.app.bill_end_date = None
        self.app.refresh()

    def _on_time_change(self, value):
        if value == "custom":
            # 先切到自定义状态并刷新，再延迟弹出滚轮选择，避免与下拉收起动画冲突
            self.app.bill_time_range = "custom"
            self.app.refresh()
            self.app.page.run_task(self._open_range_task)
        else:
            self._update_filter(time=value)

    async def _open_range_task(self):
        self._pick_bill_range()

    def _pick_bill_range(self):
        open_date_range_picker(
            self.app.page,
            initial_start=getattr(self.app, "bill_start_date", None),
            initial_end=getattr(self.app, "bill_end_date", None),
            on_ok=self._apply_custom_range,
        )

    def _apply_custom_range(self, start, end):
        self.app.bill_time_range = "custom"
        self.app.bill_start_date = start
        self.app.bill_end_date = end
        self.app.refresh()

    def _switch(self, kid_id: int):
        self.app.bill_account_id = kid_id
        self.app.refresh()

    # ------------------------------------------------------------------ #
    def _summary(self, account, now, income, expense) -> ft.Control:
        return card(
            ft.Column(
                [
                    ft.Row(
                        [
                            ft.Text(f"{now.year} 年 {now.month} 月账单", size=15, weight=ft.FontWeight.W_600),
                            ft.Container(expand=True),
                            ft.Text(f"余额 {money(account.balance)}", size=13, color=PRIMARY),
                        ]
                    ),
                    ft.Divider(height=1, color=ft.Colors.GREY_200),
                    ft.Row(
                        [
                            self._stat("本月收入", f"+{fmt(income)}", PRIMARY),
                            self._stat("本月支出", f"-{fmt(expense)}", DANGER),
                            self._stat("净结余", f"{fmt(income - expense)}", BLUE),
                        ],
                        alignment=ft.MainAxisAlignment.SPACE_AROUND,
                    ),
                ],
                spacing=12,
            )
        )

    def _stat(self, label, value, color) -> ft.Control:
        return ft.Column(
            [
                ft.Text(value, size=18, weight=ft.FontWeight.BOLD, color=color),
                ft.Text(label, size=11, color=MUTED),
            ],
            spacing=2,
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
        )

    def _tx_row(self, tx) -> ft.Control:
        icon, color, bg = tx_visual(tx.type, tx.amount)
        return ft.Row(
            [
                ft.Container(
                    content=ft.Icon(icon, color=color, size=18),
                    width=40,
                    height=40,
                    bgcolor=bg,
                    border_radius=12,
                    alignment=ft.Alignment.CENTER,
                ),
                ft.Column(
                    [
                        ft.Text(tx_title(tx), size=14, weight=ft.FontWeight.W_600),
                        ft.Text(f"{tx.reason or '-'}", size=12, color=MUTED),
                        ft.Text(
                            f"{tx.created_at.strftime('%m-%d %H:%M')} · 经办:{tx.operator or '-'}",
                            size=11,
                            color=MUTED,
                        ),
                    ],
                    spacing=2,
                    expand=True,
                ),
                ft.Column(
                    [
                        ft.Text(
                            f"{'+' if tx.amount >= 0 else ''}{fmt(tx.amount)}",
                            size=16,
                            weight=ft.FontWeight.BOLD,
                            color=color,
                        ),
                        ft.Text(f"余 {fmt(tx.balance_after)}", size=11, color=MUTED),
                    ],
                    spacing=2,
                    horizontal_alignment=ft.CrossAxisAlignment.END,
                ),
            ],
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )
