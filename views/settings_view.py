"""设置页：把安全、成员、数据备份等低频功能收纳进来。

按角色呈现不同条目：
  爸爸端：安全与成员管理、数据导入 / 导出
  孩子端：修改我的卡片密码、账本导出 / 导入
"""
import flet as ft

from services.bank_service import BankService
from . import PRIMARY
from .kid_home_view import KidHomeView
from .parent_admin_view import ParentAdminView


class SettingsView:
    def __init__(self, app):
        self.app = app

    # ------------------------------------------------------------------ #
    def build(self) -> ft.Control:
        blocks = (
            self._parent_blocks()
            if self.app.current.role == "parent"
            else self._kid_blocks()
        )
        return ft.Container(
            expand=True,
            padding=14,
            content=ft.Column(
                [
                    ft.Row(
                        [
                            ft.Icon(ft.Icons.SETTINGS, color=PRIMARY, size=22),
                            ft.Text("设置", size=20, weight=ft.FontWeight.BOLD),
                        ],
                        spacing=8,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    *blocks,
                ],
                scroll=ft.ScrollMode.AUTO,
                spacing=14,
                expand=True,
            ),
        )

    # ------------------------------------------------------------------ #
    def _parent_blocks(self):
        admin = ParentAdminView(self.app)
        return [
            admin._account_settings_section(),
            admin._data_sync_section(),
        ]

    def _kid_blocks(self):
        home = KidHomeView(self.app)
        account = BankService.get_account(self.app.current.id)
        self.app.current = account
        return [
            home._settings_section(account),
            home._data_sync_section(account),
        ]
