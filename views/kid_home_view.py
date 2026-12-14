"""孩子端首页：虚拟银行卡 + 成长金库 + 任务申请 + 梦想存钱罐。

适龄设计：大图标、少文字、点击即朗读，任务提交后进入“黄灯待审核”。
"""
import asyncio
import math
from datetime import datetime

import flet as ft

import config
from database.db import session_scope
from database.models import Account
from services.bank_service import BankError, BankService
from services.data_service import DataService
from services.lottery_service import LotteryService
from services.task_service import TaskService
from services import voice_service
from . import (
    ACCENT,
    BG_APP,
    BLUE,
    DANGER,
    MUTED,
    PRIMARY,
    card,
    fmt,
    money,
    section,
    tx_title,
    tx_visual,
)

JAR_GOAL = 300  # 存钱罐可视化目标（满罐）


class KidHomeView:
    def __init__(self, app):
        self.app = app

    # ------------------------------------------------------------------ #
    def build(self) -> ft.Control:
        account = BankService.get_account(self.app.current.id)
        self.app.current = account
        self._account = account

        return ft.Container(
            expand=True,
            padding=14,
            content=ft.Column(
                [
                    self._bank_card(account),
                    self._sub_accounts_section(account),
                    self._quick_entries(account),
                    self._task_section(account, "我的任务", "good"),
                    self._task_section(account, "学习任务", "study"),
                    self._jar_section(account),
                    self._fx_section(account),
                    self._transfer_section(account),
                    self._real_transfer_section(account),
                    self._recent_section(account),
                    self._lottery_section(account),
                ],
                scroll=ft.ScrollMode.AUTO,
                spacing=14,
                expand=True,
            ),
        )

    # ------------------------------------------------------------------ #
    # 子账户系统
    # ------------------------------------------------------------------ #
    def _sub_accounts_section(self, account) -> ft.Control:
        return ft.Column(
            [
                section("我的子账户"),
                ft.Row(
                    [
                        self._sub_account_card(
                            "主账户", money(account.balance), "成长金库",
                            PRIMARY, ft.Icons.ACCOUNT_BALANCE_WALLET, "main",
                            real_bal=account.real_balance, cny_bal=account.cny_balance,
                        ),
                        self._sub_account_card(
                            "贷款账户", f"{account.loan_balance:.2f}", "投资欠款",
                            DANGER, ft.Icons.MONEY_OFF, "loan",
                        ),
                        self._sub_account_card(
                            "福利账户", f"{account.welfare_balance:.2f}", "家长福利",
                            BLUE, ft.Icons.CARD_GIFTCARD, "welfare",
                        ),
                    ],
                    spacing=10,
                ),
            ],
            spacing=10,
        )

    def _sub_account_card(self, title, balance_str, subtitle, color, icon, sub_type,
                          real_bal=None, cny_bal=None) -> ft.Control:
        balances = [
            ft.Text(balance_str, size=16, weight=ft.FontWeight.BOLD, color=color,
                    max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
        ]
        if cny_bal is not None:
            balances.append(
                ft.Text(f"¥ {cny_bal:.2f}", size=12, weight=ft.FontWeight.W_600,
                        color=ft.Colors.GREEN_700, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS)
            )

        body = [
            ft.Row([ft.Icon(icon, color=color, size=18), ft.Container(expand=True)], spacing=0),
            ft.Text(title, size=12, weight=ft.FontWeight.BOLD,
                    max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
            ft.Column(balances, spacing=0),
            ft.Text(subtitle, size=10, color=MUTED,
                    max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
        ]
        if real_bal is not None:
            body.append(ft.Text(f"实际 ¥{real_bal:.2f}", size=10, color=PRIMARY,
                                max_lines=1, overflow=ft.TextOverflow.ELLIPSIS))
        body.append(
            ft.TextButton(
                content=ft.Text("查询明细", size=11, color=BLUE),
                on_click=lambda e: self.app.switch_tab(3, sub_account=sub_type),  # 孩子端账单页索引为 3
                style=ft.ButtonStyle(padding=0),
            )
        )

        return card(ft.Column(body, spacing=4), padding=10, expand=True)

    # ------------------------------------------------------------------ #
    # 转账
    # ------------------------------------------------------------------ #
    def _transfer_section(self, account) -> ft.Control:
        return ft.Column(
            [
                section("转账服务"),
                card(
                    ft.Row(
                        [
                            ft.Icon(ft.Icons.SEND, color=PRIMARY, size=20),
                            ft.Text("转账给家人", size=14, weight=ft.FontWeight.W_600),
                            ft.Container(expand=True),
                            ft.TextButton("去转账", on_click=lambda e: self._transfer_dlg(account)),
                        ]
                    )
                ),
            ],
            spacing=10,
        )

    def _transfer_dlg(self, account):
        kids = BankService.list_accounts(role="kid")
        others = [k for k in kids if k.id != account.id]
        parent = BankService.list_accounts(role="parent")[0]

        target = ft.Dropdown(
            label="收款人",
            options=[
                ft.dropdown.Option(str(k.id), f"{k.name} (姐姐/弟弟)") for k in others
            ] + [ft.dropdown.Option(str(parent.id), f"{parent.name} (爸爸)")],
            border_radius=12,
        )
        currency = ft.Dropdown(
            label="选择币种",
            options=[ft.dropdown.Option("coin", "金币"), ft.dropdown.Option("cny", "人民币")],
            value="coin",
            border_radius=12,
        )
        amount = ft.TextField(label="金额", keyboard_type=ft.KeyboardType.NUMBER, border_radius=12)
        reason = ft.TextField(label="备注", hint_text="想对他说的话", border_radius=12)

        def submit(e):
            try:
                BankService.transfer(account.id, int(target.value), float(amount.value),
                                     reason.value, currency=currency.value)
                self.app.page.pop_dialog()
                self.app.snack("转账成功！", PRIMARY)
                self.app.refresh()
            except Exception as exc:
                self.app.snack(str(exc), DANGER)

        dlg = ft.AlertDialog(
            title=ft.Text("家人转账"),
            content=ft.Column([target, currency, amount, reason], tight=True, spacing=12),
            actions=[
                ft.TextButton("取消", on_click=lambda e: self.app.page.pop_dialog()),
                ft.FilledButton("立即转账", on_click=submit),
            ],
        )
        self.app.page.show_dialog(dlg)

    # ------------------------------------------------------------------ #
    # 外汇兑换
    # ------------------------------------------------------------------ #
    def _fx_section(self, account) -> ft.Control:
        return ft.Column(
            [
                section("外汇功能 (RMB/金币)"),
                card(
                    ft.Column(
                        [
                            ft.Row([ft.Text("人民币账户余额:", size=12, color=MUTED),
                                    ft.Text(f"¥ {account.cny_balance:.2f}", size=14, weight=ft.FontWeight.BOLD)]),
                            ft.Row([ft.Text("当前汇率:", size=12, color=MUTED),
                                    ft.Text(f"1金币 = {config.FX_MID_RATE}元")]),
                            ft.Row(
                                [
                                    ft.FilledButton("金币换人民币", icon=ft.Icons.CURRENCY_EXCHANGE,
                                                    on_click=lambda e: self._fx_dlg(account, "sell"), expand=True),
                                    ft.FilledButton("人民币换金币", icon=ft.Icons.CURRENCY_YEN,
                                                    on_click=lambda e: self._fx_dlg(account, "buy"), expand=True),
                                ],
                                spacing=10,
                            ),
                        ],
                        spacing=8,
                    )
                ),
            ],
            spacing=10,
        )

    def _fx_dlg(self, account, mode):
        title = "金币换人民币" if mode == "sell" else "人民币换金币"
        coin = ft.TextField(label="金币数量", keyboard_type=ft.KeyboardType.NUMBER, border_radius=12)

        def submit(e):
            try:
                BankService.exchange_currency(account.id, float(coin.value), mode, config.FX_MID_RATE)
                self.app.page.pop_dialog()
                self.app.snack("兑换成功！", PRIMARY)
                self.app.refresh()
            except Exception as exc:
                self.app.snack(str(exc), DANGER)

        dlg = ft.AlertDialog(
            title=ft.Text(title),
            content=coin,
            actions=[
                ft.TextButton("取消", on_click=lambda e: self.app.page.pop_dialog()),
                ft.FilledButton("确定兑换", on_click=submit),
            ],
        )
        self.app.page.show_dialog(dlg)

    # ------------------------------------------------------------------ #
    # 真实账户转账
    # ------------------------------------------------------------------ #
    def _real_transfer_section(self, account) -> ft.Control:
        return ft.Column(
            [
                section("真实世界转账 (人民币/实物)"),
                card(
                    ft.Column(
                        [
                            ft.Text("在这里可以将人民币转入或转出真实银行账户", size=12, color=MUTED),
                            ft.Row(
                                [
                                    ft.FilledButton("转入真实账户", icon=ft.Icons.OUTGOING_MAIL,
                                                    on_click=lambda e: self._real_transfer_dlg(account, "to_real"), expand=True),
                                    ft.FilledButton("从真实账户转入", icon=ft.Icons.MOVE_TO_INBOX,
                                                    on_click=lambda e: self._real_transfer_dlg(account, "from_real"), expand=True),
                                ],
                                spacing=10,
                            ),
                        ],
                        spacing=8,
                    )
                ),
            ],
            spacing=10,
        )

    def _real_transfer_dlg(self, account, mode):
        title = "转入真实账户" if mode == "to_real" else "从真实账户转入"
        amount = ft.TextField(label="金额 (元)", keyboard_type=ft.KeyboardType.NUMBER,
                              border=ft.OutlineInputBorder(border_radius=12))

        def submit(e):
            try:
                BankService.transfer_cny_real(account.id, float(amount.value), mode)
                self.app.page.pop_dialog()
                self.app.snack("操作成功！", PRIMARY)
                self.app.refresh()
            except Exception as exc:
                self.app.snack(str(exc), DANGER)

        dlg = ft.AlertDialog(
            title=ft.Text(title),
            content=amount,
            actions=[
                ft.TextButton("取消", on_click=lambda e: self.app.page.pop_dialog()),
                ft.FilledButton("确定", on_click=submit),
            ],
        )
        self.app.page.show_dialog(dlg)

    # ------------------------------------------------------------------ #
    # 账户设置
    # ------------------------------------------------------------------ #
    def _settings_section(self, account) -> ft.Control:
        return ft.Column(
            [
                section("安全与账户"),
                card(
                    ft.Column(
                        [
                            ft.ListTile(
                                leading=ft.Icon(ft.Icons.LOCK_OUTLINED),
                                title=ft.Text("修改我的卡片密码"),
                                on_click=lambda e: self._change_pin_dlg(account),
                            ),
                            ft.ListTile(
                                leading=ft.Icon(ft.Icons.ACCOUNT_BALANCE),
                                title=ft.Text("真实世界账户 (取款)"),
                                subtitle=ft.Text(f"余额: ¥ {account.real_balance:.2f}"),
                                on_click=lambda e: self._withdraw_dlg(account),
                            ),
                        ]
                    )
                ),
            ],
            spacing=10,
        )

    def _change_pin_dlg(self, account):
        new_pin = ft.TextField(label="新密码 (4位数字)", password=True, max_length=4,
                               keyboard_type=ft.KeyboardType.NUMBER,
                               border=ft.OutlineInputBorder(border_radius=12))

        def submit(e):
            BankService.update_pin(account.id, new_pin.value)
            self.app.snack("密码已修改", PRIMARY)
            self.app.page.pop_dialog()

        dlg = ft.AlertDialog(
            title=ft.Text("修改卡片密码"),
            content=new_pin,
            actions=[
                ft.TextButton("取消", on_click=lambda e: self.app.page.pop_dialog()),
                ft.FilledButton("保存", on_click=submit),
            ],
        )
        self.app.page.show_dialog(dlg)

    def _withdraw_dlg(self, account):
        amount = ft.TextField(label="取款金额 (元)", keyboard_type=ft.KeyboardType.NUMBER)

        def submit(e):
            try:
                BankService.withdraw_to_real_account(account.id, float(amount.value))
                self.app.snack("已取款到真实世界账户！", PRIMARY)
                self.app.page.pop_dialog()
                self.app.refresh()
            except Exception as exc:
                self.app.snack(str(exc), DANGER)

        dlg = ft.AlertDialog(
            title=ft.Text("取款到真实账户"),
            content=ft.Column([ft.Text("只能取出人民币账户里的钱哦", size=12, color=MUTED), amount],
                              tight=True, spacing=12),
            actions=[
                ft.TextButton("取消", on_click=lambda e: self.app.page.pop_dialog()),
                ft.FilledButton("确认取款", on_click=submit),
            ],
        )
        self.app.page.show_dialog(dlg)

    # ------------------------------------------------------------------ #
    # 抽奖转盘
    # ------------------------------------------------------------------ #
    def _lottery_section(self, account) -> ft.Control:
        # 家长用“眼睛”开关关闭后，孩子端完全不显示抽奖
        if not LotteryService.get_enabled():
            return ft.Container(height=0)

        items = LotteryService.list_items(only_enabled=True)
        if not items:
            return ft.Column(
                [
                    section("幸运抽奖"),
                    card(ft.Text("暂无可用奖项，请联系家长添加。", size=13, color=MUTED)),
                ],
                spacing=10,
            )

        n = len(items)
        palette = ["#FF6B6B", "#FFD93D", "#6BCB77", "#4D96FF",
                   "#FF6FFF", "#FF9F43", "#00D2D3", "#A29BFE"]
        seg_colors = [palette[i % len(palette)] for i in range(n)]
        cost = LotteryService.get_cost()
        cost_currency = LotteryService.get_cost_currency()
        cost_unit = "金币" if cost_currency == "coin" else "人民币"
        if cost_currency == "coin":
            cost_balance = account.balance
        else:
            cost_balance = account.cny_balance
        monthly_limit = LotteryService.get_monthly_limit()
        monthly_used = LotteryService.monthly_draw_count(account.id)

        size = 260
        center = size / 2
        radius = 88

        labels = []
        for i, it in enumerate(items):
            theta = 2 * math.pi * (i + 0.5) / n
            cx = center + radius * math.sin(theta)
            cy = center - radius * math.cos(theta)
            labels.append(
                ft.Container(
                    content=ft.Column(
                        [
                            ft.Text(it.icon or "🎁", size=18),
                            ft.Text(it.title, size=9, weight=ft.FontWeight.BOLD,
                                    color=ft.Colors.WHITE, text_align=ft.TextAlign.CENTER,
                                    max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
                        ],
                        spacing=0,
                        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    left=cx - 30,
                    top=cy - 18,
                    width=60,
                    alignment=ft.Alignment.CENTER,
                )
            )

        wheel = ft.Container(
            width=size,
            height=size,
            border_radius=center,
            rotate=0,
            animate_rotation=ft.Animation(3200, curve=ft.AnimationCurve.EASE_OUT_CUBIC),
            content=ft.Stack(
                [
                    ft.Container(
                        expand=True,
                        border_radius=center,
                        gradient=ft.SweepGradient(
                            colors=seg_colors,
                            stops=[(i + 1) / n for i in range(n)],
                        ),
                    ),
                    *labels,
                ],
                width=size,
                height=size,
            ),
        )

        spinning = {"value": False, "rot": 0.0}  # rot 为累计旋转角度（度），只增不减

        def do_spin():
            spinning["value"] = True
            try:
                LotteryService.deduct_cost(account.id, operator="本人")
                result = LotteryService.draw()
                if result is None:
                    raise BankError("暂无奖项")
            except Exception as exc:
                spinning["value"] = False
                self.app.snack(str(exc), DANGER)
                return

            # 让转盘始终向前多转 5 圈后停在中奖扇区，避免来回跳转造成卡顿
            idx = next((i for i, it in enumerate(items) if it.id == result["id"]), 0)
            target = (-360.0 * (idx + 0.5) / n) % 360.0
            spinning["rot"] += 360.0 * 5 + (target - spinning["rot"] % 360.0) % 360.0
            wheel.rotate = math.radians(spinning["rot"])
            try:
                wheel.update()
            except Exception:
                pass

            async def finish():
                await asyncio.sleep(3.3)
                spinning["value"] = False
                amt = result["amount"]
                try:
                    if amt != 0:
                        LotteryService.apply_draw(account.id, result, operator="抽奖")
                except Exception as exc:
                    self.app.snack(f"抽奖结算失败：{exc}", DANGER)
                if amt > 0:
                    msg = f"🎉 恭喜！抽中【{result['title']}】，获得 {amt:g} 币奖励！"
                elif amt < 0:
                    msg = f"😢 抽中【{result['title']}】，扣除 {abs(amt):g} 币。"
                else:
                    msg = f"🎁 抽中【{result['title']}】！"
                self.app.alert("抽奖结果", msg)
                self.app.refresh()

            try:
                self.app.page.run_task(finish)
            except Exception:
                spinning["value"] = False

        def confirm_spin(e=None):
            if spinning["value"]:
                return
            if monthly_limit > 0 and monthly_used >= monthly_limit:
                self.app.snack(f"本月抽奖次数已用完（上限 {monthly_limit} 次）", DANGER)
                return
            if cost_balance < cost:
                self.app.snack(f"余额不足，抽奖需要 {cost:g} {cost_unit}", DANGER)
                return

            def on_confirm(ev):
                self.app.page.pop_dialog()
                do_spin()

            self.app.page.show_dialog(
                ft.AlertDialog(
                    modal=True,
                    title=ft.Text("确认抽奖", weight=ft.FontWeight.BOLD),
                    content=ft.Text(f"确认花 {cost:g} {cost_unit} 抽奖吗？"),
                    actions=[
                        ft.TextButton("取消", on_click=lambda ev: self.app.page.pop_dialog()),
                        ft.FilledButton("确认", on_click=on_confirm),
                    ],
                    actions_alignment=ft.MainAxisAlignment.END,
                )
            )

        center_btn = ft.Container(
            content=ft.Column(
                [
                    ft.Icon(ft.Icons.CASINO, color=PRIMARY, size=22),
                    ft.Text("抽一次", size=10, color=PRIMARY, weight=ft.FontWeight.BOLD),
                ],
                spacing=0,
                alignment=ft.MainAxisAlignment.CENTER,
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            on_click=confirm_spin,
            left=center - 30,
            top=center - 30,
            width=60,
            height=60,
            bgcolor=ft.Colors.WHITE,
            border_radius=30,
            alignment=ft.Alignment.CENTER,
            shadow=ft.BoxShadow(blur_radius=8, color="#40000000"),
        )

        pointer = ft.Container(
            content=ft.Text("▼", size=24, color=ft.Colors.RED_ACCENT),
            left=center - 12,
            top=0,
            width=24,
            height=24,
            alignment=ft.Alignment.CENTER,
        )

        return ft.Column(
            [
                section("幸运抽奖"),
                card(
                    ft.Column(
                        [
                            ft.Stack(
                                [wheel, pointer, center_btn],
                                width=size,
                                height=size,
                                alignment=ft.Alignment.TOP_LEFT,
                            ),
                            ft.Text(
                                f"每次抽奖消耗 {cost:g} {cost_unit}"
                                + (
                                    f"，本月还可抽 {max(0, monthly_limit - monthly_used)} 次"
                                    if monthly_limit > 0
                                    else ""
                                )
                                + "\n点击中间按钮开始，结果自动入账",
                                size=12,
                                color=MUTED,
                                text_align=ft.TextAlign.CENTER,
                            ),
                        ],
                        spacing=10,
                        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                    )
                ),
            ],
            spacing=10,
        )

    # ------------------------------------------------------------------ #
    # 数据同步
    # ------------------------------------------------------------------ #
    def _data_sync_section(self, account) -> ft.Control:
        fp = self.app._file_picker
        fp.on_result = self._on_import_picked
        return ft.Column(
            [
                section("数据备份 / 同步"),
                card(
                    ft.Column(
                        [
                            ft.Text(
                                "导出可以把全家的账本保存成文件；"
                                "导入需要家长密码验证，会把文件里的数据合并进来。",
                                size=12,
                                color=MUTED,
                            ),
                            ft.Row(
                                [
                                    ft.FilledButton(
                                        "导出账本",
                                        icon=ft.Icons.FILE_DOWNLOAD_OUTLINED,
                                        on_click=lambda e: self._do_export(),
                                    ),
                                    ft.OutlinedButton(
                                        "导入账本",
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
            f"账本已保存到：\n{path}\n\n共导出 {total} 条记录。"
        )

    def _on_import_picked(self, e: ft.FilePickerResultEvent):
        """孩子端导入需要家长密码验证。"""
        if not e.files:
            return
        parent = BankService.list_accounts(role="parent")
        parent_pin = parent[0].pin if parent else config.PARENT_PIN
        picked = e.files[0]
        self.app.ask_pin("家长密码验证（导入数据）", parent_pin, lambda: self._run_import(picked))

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
    # 虚拟银行卡
    # ------------------------------------------------------------------ #
    def _bank_card(self, account) -> ft.Control:
        status = "征信良好" if not account.overdraft else "⚠ 已透支，征信降级"

        return ft.Container(
            padding=20,
            border_radius=22,
            gradient=ft.LinearGradient(
                colors=["#12A65B", "#0B7A42"],
                begin=ft.Alignment.TOP_LEFT,
                end=ft.Alignment.BOTTOM_RIGHT,
            ),
            shadow=ft.BoxShadow(blur_radius=16, color="#33000000", offset=ft.Offset(0, 6)),
            content=ft.Column(
                [
                    ft.Row(
                        [
                            ft.Text(config.APP_TITLE, color="#EAFBEF", size=13, weight=ft.FontWeight.W_600),
                            ft.Container(expand=True),
                            ft.Icon(ft.Icons.SAVINGS, color="#EAFBEF", size=20),
                        ]
                    ),
                    ft.Container(height=12),
                    ft.Text("我的总金币", color="#CDEFD9", size=12),
                    ft.Row(
                        [
                            ft.Text(money(account.balance), color=ft.Colors.WHITE, size=34,
                                    weight=ft.FontWeight.BOLD),
                            ft.Container(expand=True),
                            ft.Column(
                                [
                                    ft.Text("人民币余额", color="#CDEFD9", size=12, weight=ft.FontWeight.W_500),
                                    ft.Text(f"¥ {account.cny_balance:.2f}", color=ft.Colors.WHITE,
                                            size=18, weight=ft.FontWeight.BOLD),
                                ],
                                horizontal_alignment=ft.CrossAxisAlignment.END,
                                spacing=0,
                            ),
                        ],
                        vertical_alignment=ft.CrossAxisAlignment.END,
                    ),
                    ft.Container(height=10),
                    ft.Row(
                        [
                            ft.Text(account.card_no or "—", color="#CDEFD9", size=13),
                            ft.Container(expand=True),
                            ft.Text(f"征信 {account.credit_score}", color="#CDEFD9", size=13),
                        ]
                    ),
                    ft.Container(height=6),
                    ft.Row(
                        [
                            ft.Text(status, color="#FFF7CC" if account.overdraft else "#CDEFD9", size=12),
                            ft.Container(expand=True),
                        ]
                    ),
                ],
                spacing=2,
            ),
        )

    # ------------------------------------------------------------------ #
    # 快捷入口
    # ------------------------------------------------------------------ #
    def _quick_entries(self, account) -> ft.Control:
        def read_balance(e):
            voice_service.speak(
                f"你好{account.name}，你的余额是 {fmt(account.balance)} {config.CURRENCY_SYMBOL}"
            )
            self.app.snack("正在语音播报余额…", PRIMARY)

        def go_mall(e):
            self.app.switch_tab(2)  # 孩子端“心愿超市”索引为 2

        def go_tasks(e):
            self.app.snack("在下方“我的任务”里点选就可以打卡啦", ACCENT)

        return card(
            ft.Row(
                [
                    self._quick_item(ft.Icons.VOLUME_UP, "语音播报", read_balance, PRIMARY),
                    self._quick_item(ft.Icons.STORE, "心愿单", go_mall, ACCENT),
                    self._quick_item(ft.Icons.CHECK_CIRCLE, "打卡任务", go_tasks, BLUE),
                ],
                alignment=ft.MainAxisAlignment.SPACE_AROUND,
            ),
            padding=14,
        )

    def _quick_item(self, icon, label, on_click, color) -> ft.Control:
        return ft.Container(
            on_click=on_click,
            padding=6,
            content=ft.Column(
                [
                    ft.Container(
                        content=ft.Icon(icon, color=ft.Colors.WHITE, size=26),
                        width=52,
                        height=52,
                        bgcolor=color,
                        border_radius=16,
                        alignment=ft.Alignment.CENTER,
                    ),
                    ft.Text(label, size=12, color="#24352B"),
                ],
                spacing=6,
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            ),
        )

    # ------------------------------------------------------------------ #
    # 我的任务（打卡申请）
    # ------------------------------------------------------------------ #
    def _task_section(self, account, title: str, category: str) -> ft.Control:
        rules = TaskService.list_rules(only_enabled=True, category=category)
        cards_row = ft.Row(wrap=True, spacing=10, run_spacing=10)

        def reload():
            """就地刷新任务卡片与待审核状态，避免整页重建导致列表收起。"""
            pending = {
                r.rule_id
                for r in TaskService.list_requests(status="pending", account_id=account.id)
            }
            cards_row.controls = (
                [self._task_card(rule, rule.id in pending, reload) for rule in rules]
                or [ft.Text("暂无任务", size=13, color=MUTED)]
            )
            try:
                cards_row.update()
            except Exception:
                pass

        reload()

        return ft.Column(
            [
                section(f"{title}（点图标打卡）"),
                card(
                    ft.ExpansionTile(
                        title=ft.Text("全部任务", size=15, weight=ft.FontWeight.BOLD),
                        subtitle=ft.Text(f"共 {len(rules)} 项 · 点图标即可打卡", size=12, color=MUTED),
                        affinity=ft.TileAffinity.LEADING,
                        maintain_state=True,
                        controls=[
                            ft.Container(
                                padding=ft.Padding(10, 0, 10, 10),
                                content=cards_row,
                            )
                        ],
                    )
                ),
            ],
            spacing=10,
        )

    def _task_card(self, rule, is_pending: bool, on_done=None) -> ft.Control:
        badge = (
            ft.Container(
                content=ft.Text("待审核", size=10, color=ft.Colors.WHITE),
                bgcolor=ACCENT,
                padding=ft.Padding(left=8, top=2, right=8, bottom=2),
                border_radius=10,
            )
            if is_pending
            else ft.Text(f"+{fmt(rule.amount)}", size=12, color=PRIMARY, weight=ft.FontWeight.W_600)
        )

        def on_click(e):
            if is_pending:
                return

            def confirm(e):
                self.app.page.pop_dialog()
                self._submit(rule.id, rule.title, on_done)

            dlg = ft.AlertDialog(
                title=ft.Text("确认打卡"),
                content=ft.Text(f"确定完成了“{rule.title}”吗？"),
                actions=[
                    ft.TextButton("取消", on_click=lambda e: self.app.page.pop_dialog()),
                    ft.FilledButton("确定", on_click=confirm),
                ],
            )
            self.app.page.show_dialog(dlg)

        return ft.Container(
            width=132,
            padding=12,
            bgcolor="#FBFEFC",
            border_radius=16,
            on_click=on_click,
            shadow=ft.BoxShadow(blur_radius=8, color="#0F000000", offset=ft.Offset(0, 2)),
            content=ft.Column(
                [
                    ft.Text(rule.icon or "⭐", size=30),
                    ft.Text(rule.title, size=12, color="#24352B", max_lines=2,
                            text_align=ft.TextAlign.CENTER),
                    badge,
                ],
                spacing=5,
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            ),
        )

    def _submit(self, rule_id: int, title: str, on_done=None):
        try:
            TaskService.submit_request(self.app.current.id, rule_id)
            voice_service.speak(f"{title}，已提交，等待家长确认")
            self.app.snack("已提交，等待家长确认（黄灯待审核）", ACCENT)
            if on_done:
                on_done()
            else:
                self.app.refresh()
        except BankError as exc:
            self.app.snack(str(exc), DANGER)

    # ------------------------------------------------------------------ #
    # 梦想存钱罐（定期）
    # ------------------------------------------------------------------ #
    def _jar_section(self, account) -> ft.Control:
        deposits = BankService.list_deposits(account.id)
        locked = sum(d.amount for d in deposits if d.status == "locked")
        ratio = min(1.0, locked / JAR_GOAL) if JAR_GOAL else 0

        items = [self._progress_jar(locked, ratio)]
        for dep in deposits:
            if dep.status == "locked":
                items.append(self._deposit_row(dep, account))
        items.append(
            ft.FilledButton(
                "存入定期（锁仓生息）",
                icon=ft.Icons.SAVINGS,
                on_click=lambda e: self._deposit_dialog(account),
            )
        )
        return ft.Column([section("梦想存钱罐"), card(ft.Column(items, spacing=10))], spacing=10)

    def _progress_jar(self, locked: float, ratio: float) -> ft.Control:
        return ft.Column(
            [
                ft.Row(
                    [
                        ft.Icon(ft.Icons.SPA, color=PRIMARY, size=20),
                        ft.Text(f"已锁定 {money(locked)}", size=14, weight=ft.FontWeight.W_600),
                        ft.Container(expand=True),
                        ft.Text(f"目标 {fmt(JAR_GOAL)}", size=12, color=MUTED),
                    ]
                ),
                ft.ProgressBar(value=ratio, color=PRIMARY, bgcolor="#E3F2E8", bar_height=12),
                ft.Text(
                    "满罐就开花啦！定期到期后家长会发利息哦 🌱" if ratio < 1 else "存钱罐满啦，太棒了！🎉",
                    size=12,
                    color=MUTED,
                ),
            ],
            spacing=6,
        )

    def _deposit_row(self, dep, account) -> ft.Control:
        matured = datetime.now() >= dep.mature_at
        return ft.Row(
            [
                ft.Icon(ft.Icons.LOCK_OPEN if matured else ft.Icons.LOCK, color=BLUE, size=20),
                ft.Column(
                    [
                        ft.Text(f"{fmt(dep.amount)} 币 · {dep.lock_days} 天", size=13),
                        ft.Text(
                            "已到期，可支取" if matured else f"到期 {dep.mature_at.strftime('%m-%d %H:%M')}",
                            size=11,
                            color=PRIMARY if matured else MUTED,
                        ),
                    ],
                    spacing=2,
                ),
                ft.Container(expand=True),
                ft.TextButton(
                    "支取",
                    disabled=not matured,
                    on_click=lambda e, did=dep.id: self._settle(did),
                ),
            ]
        )

    def _deposit_dialog(self, account):
        amount = ft.TextField(label="存入金额", value="50", keyboard_type=ft.KeyboardType.NUMBER, border_radius=12)
        days = ft.TextField(label="锁定期（天）", value=str(config.DEFAULT_LOCK_DAYS),
                            keyboard_type=ft.KeyboardType.NUMBER, border_radius=12)

        def submit(e):
            try:
                self.app.page.pop_dialog()
                BankService.open_deposit(
                    account.id,
                    float(amount.value or 0),
                    int(days.value or config.DEFAULT_LOCK_DAYS),
                    config.DEFAULT_INTEREST_RATE,
                )
                self.app.snack("定期存入成功，到期自动算利息", PRIMARY)
                self.app.refresh()
            except (BankError, ValueError) as exc:
                self.app.snack(str(exc) or "请输入有效数字", DANGER)

        self.app.page.show_dialog(
            ft.AlertDialog(
                modal=True,
                title=ft.Text("存入定期"),
                content=ft.Column(
                    [amount, days, ft.Text(f"年化利率 {config.DEFAULT_INTEREST_RATE:.0%}", size=12, color=MUTED)],
                    spacing=12,
                    width=260,
                ),
                actions=[
                    ft.TextButton("取消", on_click=lambda e: self.app.page.pop_dialog()),
                    ft.FilledButton("确认存入", on_click=submit),
                ],
            )
        )

    def _settle(self, deposit_id: int):
        try:
            interest = BankService.settle_deposit(deposit_id, "系统")
            self.app.snack(f"支取成功，获得利息 {money(interest)}", PRIMARY)
            self.app.refresh()
        except BankError as exc:
            self.app.snack(str(exc), DANGER)

    # ------------------------------------------------------------------ #
    # 最近流水
    # ------------------------------------------------------------------ #
    def _recent_section(self, account) -> ft.Control:
        rows = BankService.list_transactions(account.id, limit=5)
        if not rows:
            body = ft.Text("还没有交易记录，快去打卡赚币吧～", size=13, color=MUTED)
        else:
            body = ft.Column([self._tx_row(tx) for tx in rows], spacing=10)
        return ft.Column([section("最近交易"), card(body)], spacing=10)

    def _tx_row(self, tx) -> ft.Control:
        icon, color, bg = tx_visual(tx.type, tx.amount)
        unit = config.CURRENCY_SYMBOL if tx.currency == "coin" else "元"
        return ft.Row(
            [
                ft.Container(
                    content=ft.Icon(icon, color=color, size=18),
                    width=38,
                    height=38,
                    bgcolor=bg,
                    border_radius=12,
                    alignment=ft.Alignment.CENTER,
                ),
                ft.Column(
                    [
                        ft.Text(tx_title(tx), size=14, weight=ft.FontWeight.W_600),
                        ft.Text(
                            f"{tx.created_at.strftime('%m-%d %H:%M')} · {tx.reason or '-'}",
                            size=11,
                            color=MUTED,
                        ),
                    ],
                    spacing=2,
                ),
                ft.Container(expand=True),
                ft.Text(
                    f"{'+' if tx.amount >= 0 else ''}{fmt(tx.amount)} {unit}",
                    size=14,
                    weight=ft.FontWeight.BOLD,
                    color=color,
                ),
            ]
        )
