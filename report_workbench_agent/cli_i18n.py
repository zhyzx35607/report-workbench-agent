from __future__ import annotations

import argparse


class _ChineseHelpFormatter(argparse.HelpFormatter):
    def add_usage(self, usage, actions, groups, prefix=None):
        if prefix is None:
            prefix = "用法："
        return super().add_usage(usage, actions, groups, prefix)

    def start_section(self, heading):
        heading = {
            "positional arguments": "位置参数",
            "options": "选项",
            "optional arguments": "选项",
        }.get(heading, heading)
        return super().start_section(heading)


class ChineseArgumentParser(argparse.ArgumentParser):
    def __init__(self, *args, **kwargs):
        add_help = kwargs.pop("add_help", True)
        formatter_class = kwargs.pop("formatter_class", _ChineseHelpFormatter)
        super().__init__(*args, add_help=False, formatter_class=formatter_class, **kwargs)
        if add_help:
            self.add_argument("-h", "--help", action="help", help="显示此帮助信息并退出")
