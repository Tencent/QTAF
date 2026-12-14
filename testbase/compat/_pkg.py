# -*- coding: utf-8 -*-
#
# Tencent is pleased to support the open source community by making QTA available.
# Copyright (C) 2016THL A29 Limited, a Tencent company. All rights reserved.
# Licensed under the BSD 3-Clause License (the "License"); you may not use this
# file except in compliance with the License. You may obtain a copy of the License at
#
# https://opensource.org/licenses/BSD-3-Clause
#
# Unless required by applicable law or agreed to in writing, software distributed
# under the License is distributed on an "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS
# OF ANY KIND, either express or implied. See the License for the specific language
# governing permissions and limitations under the License.
#
"""pkg_resources 兼容库

setuptools 81 起 pkg_resources 被标记为废弃，后续版本会被移除。
Python 3.8+ 统一走标准库 importlib.metadata / importlib.resources，
只有在老版本 Python（如 2.7）上才回退到 pkg_resources。
"""

import importlib
import os
import re
import sys

_COMMENT_PATTERN = re.compile(r"(^|\s+)#.*$")

if sys.version_info >= (3, 8):
    from importlib import metadata as _metadata

    def iter_entry_points(group):
        """遍历指定 group 的 entry point，语义等价于 pkg_resources.iter_entry_points"""
        entry_points = _metadata.entry_points()
        if hasattr(entry_points, "select"):  # Python 3.10+
            return entry_points.select(group=group)
        return entry_points.get(group, ())

    def parse_requirements(text):
        """解析 requirements 文本，返回 packaging Requirement 列表"""
        from packaging.requirements import Requirement

        reqs = []
        for line in text.splitlines():
            # 只剥离整行注释和空白分隔的行尾注释，避免破坏 URL 中的 #fragment
            line = _COMMENT_PATTERN.sub("", line).strip()
            if line:
                reqs.append(Requirement(line))
        return reqs

    def resource_filename(package, resource_name):
        """获取包内资源文件的绝对路径"""
        module = importlib.import_module(package)
        if hasattr(module, "__path__"):
            base_dir = list(module.__path__)[0]
        else:
            base_dir = os.path.dirname(module.__file__)
        return os.path.join(base_dir, resource_name)

else:
    import pkg_resources

    iter_entry_points = pkg_resources.iter_entry_points
    parse_requirements = pkg_resources.parse_requirements
    resource_filename = pkg_resources.resource_filename


__all__ = ["iter_entry_points", "parse_requirements", "resource_filename"]
