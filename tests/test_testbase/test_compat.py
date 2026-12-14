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
"""unittest for testbase.compat.pkg

覆盖 pkg_resources 兼容层：entry point 枚举、requirements 解析、资源路径定位，
以及“不再依赖 pkg_resources”这一改造目标本身。
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

from testbase import types
from testbase.compat import _pkg, pkg
from testbase.conf import settings
from testbase.dist import DistGenerator
from testbase.test import modify_settings

BASE_DIR = os.path.dirname(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
)
PY38_PLUS = sys.version_info >= (3, 8)


def _make_ep_dist(root_dir, group, name, target):
    """在 root_dir 下生成一个带 entry point 的 dist-info 目录，用于验证 entry point 枚举"""
    dist_info = os.path.join(root_dir, "demo_pkg-1.0.dist-info")
    os.makedirs(dist_info)
    with open(os.path.join(dist_info, "METADATA"), "w") as fd:
        fd.write("Metadata-Version: 2.1\nName: demo-pkg\nVersion: 1.0\n")
    with open(os.path.join(dist_info, "entry_points.txt"), "w") as fd:
        fd.write("[%s]\n%s = %s\n" % (group, name, target))
    with open(os.path.join(root_dir, "demo_pkg.py"), "w") as fd:
        fd.write("def hello():\n    return 'hello'\n")


class IterEntryPointsTest(unittest.TestCase):
    """pkg.iter_entry_points 行为"""

    def test_unknown_group_returns_empty(self):
        self.assertEqual(list(pkg.iter_entry_points("qtaf.not.existed.group")), [])

    def test_console_scripts_not_empty(self):
        """setuptools/pytest 等安装包必然注册 console_scripts，返回空说明枚举失效"""
        eps = list(pkg.iter_entry_points("console_scripts"))
        self.assertTrue(eps)
        for ep in eps:
            self.assertTrue(ep.name)
            self.assertTrue(callable(ep.load))

    def test_entry_points_from_installed_dist(self):
        """能读到 sys.path 中 dist-info 声明的 entry point 并 load"""
        if not PY38_PLUS:
            self.skipTest("pkg_resources 需要重新构建 working_set，仅在 3.8+ 生效")
        tmp_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp_dir, True)
        _make_ep_dist(tmp_dir, "qtaf.demo", "demo", "demo_pkg:hello")

        sys.path.insert(0, tmp_dir)
        self.addCleanup(sys.path.remove, tmp_dir)

        eps = list(pkg.iter_entry_points("qtaf.demo"))
        self.assertEqual([ep.name for ep in eps], ["demo"])
        self.assertEqual(eps[0].load()(), "hello")

        # 其它 group 不应被串出来
        self.assertEqual(list(pkg.iter_entry_points("qtaf.demo.other")), [])


class ParseRequirementsTest(unittest.TestCase):
    """pkg.parse_requirements 行为"""

    def _parse(self, text):
        return [(it.name, str(it)) for it in pkg.parse_requirements(text)]

    def test_empty_text(self):
        self.assertEqual(self._parse(""), [])
        self.assertEqual(self._parse("\n\n   \n"), [])

    def test_basic_requirements(self):
        result = self._parse("six >= 1.11.0\nply == 3.11\n")
        self.assertEqual(
            result,
            [("six", "six>=1.11.0"), ("ply", "ply==3.11")],
        )

    def test_full_line_comment_ignored(self):
        result = self._parse("# a comment\nsix>=1.0\n")
        self.assertEqual(result, [("six", "six>=1.0")])

    def test_inline_comment_stripped(self):
        result = self._parse("six >= 1.11.0  # keep six\n")
        self.assertEqual(result, [("six", "six>=1.11.0")])

    def test_marker_preserved(self):
        result = self._parse('setuptools; python_version < "3.8"\n')
        self.assertEqual(len(result), 1)
        name, req_str = result[0]
        self.assertEqual(name, "setuptools")
        self.assertIn("python_version", req_str)
        self.assertIn('"3.8"', req_str)

    def test_url_fragment_not_treated_as_comment(self):
        if not PY38_PLUS:
            self.skipTest("旧版 pkg_resources 不支持 direct reference")
        result = self._parse("local @ https://example.com/a.whl#egg=local\n")
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0][0], "local")
        self.assertIn("#egg=local", result[0][1])


class ResourceFilenameTest(unittest.TestCase):
    """pkg.resource_filename 行为"""

    def test_existing_resource(self):
        path = pkg.resource_filename("qta_statics", "TestReport.xsl")
        self.assertTrue(os.path.isfile(path))
        self.assertEqual(os.path.basename(path), "TestReport.xsl")
        qta_statics_dir = os.path.dirname(
            os.path.dirname(os.path.abspath(types.__file__))
        )
        self.assertTrue(path.startswith(qta_statics_dir))

    def test_missing_resource_returns_path_without_raising(self):
        path = pkg.resource_filename("qta_statics", "not_existed.xsl")
        self.assertFalse(os.path.exists(path))
        self.assertEqual(os.path.basename(path), "not_existed.xsl")


class CompatImplementationTest(unittest.TestCase):
    """兼容层实现选择：3.8+ 不应绑定 pkg_resources"""

    def test_py38_plus_does_not_use_pkg_resources(self):
        if not PY38_PLUS:
            self.skipTest("3.8 以下走 pkg_resources 分支")
        self.assertFalse(hasattr(_pkg, "pkg_resources"))

    def test_import_testbase_does_not_load_pkg_resources(self):
        """独立进程验证：import 框架主模块后 sys.modules 中不应出现 pkg_resources"""
        if not PY38_PLUS:
            self.skipTest("3.8 以下依赖 pkg_resources")
        code = (
            "import sys\n"
            "import testbase.types, testbase.util, testbase.dist\n"
            "sys.exit(0 if 'pkg_resources' not in sys.modules else 1)\n"
        )
        env = os.environ.copy()
        env["PYTHONPATH"] = os.pathsep.join(
            [BASE_DIR] + ([env["PYTHONPATH"]] if env.get("PYTHONPATH") else [])
        )
        proc = subprocess.Popen(
            [sys.executable, "-c", code],
            cwd=BASE_DIR,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        output = proc.communicate()[0]
        self.assertEqual(
            proc.returncode,
            0,
            "import testbase 时仍加载了 pkg_resources:\n%s"
            % output.decode("utf-8", "replace"),
        )

    def test_no_direct_pkg_resources_import_in_package(self):
        """除兼容层外，testbase 下不得直接 import pkg_resources"""
        package_dir = os.path.join(BASE_DIR, "testbase")
        compat_prefix = os.path.join(package_dir, "compat")
        import_pattern = re.compile(
            r"^\s*(import\s+pkg_resources\b|from\s+pkg_resources\s+import\b)"
        )
        offenders = []
        for dirpath, _, filenames in os.walk(package_dir):
            if dirpath.startswith(compat_prefix):
                continue
            for filename in filenames:
                if not filename.endswith(".py"):
                    continue
                file_path = os.path.join(dirpath, filename)
                with open(file_path) as fd:
                    for line in fd:
                        if import_pattern.match(line):
                            offenders.append(file_path)
                            break
        self.assertEqual(offenders, [])


class TypesRegistryTest(unittest.TestCase):
    """types 模块通过兼容层注册内置类型，验证枚举链路可用"""

    def test_builtin_runner_types(self):
        for name in ("basic", "multithread", "multiprocess"):
            self.assertIn(name, types.runner_types)
            self.assertTrue(callable(types.runner_types[name]))

    def test_builtin_report_types(self):
        for name in ("empty", "stream", "xml", "json", "html"):
            self.assertIn(name, types.report_types)

    def test_builtin_resmgr_backend_types(self):
        self.assertIn("local", types.resmgr_backend_types)


class RequirementsFileTest(unittest.TestCase):
    """requirements.txt 内容约束：setuptools 保留但不限制版本"""

    def setUp(self):
        self.req_path = os.path.join(BASE_DIR, "requirements.txt")
        with open(self.req_path) as fd:
            self.content = fd.read()
        self.reqs = [str(it) for it in pkg.parse_requirements(self.content)]

    def _get(self, name):
        return [it for it in self.reqs if it.split(";")[0].split(">")[0].startswith(name)]

    def test_setuptools_kept(self):
        """保留 setuptools，兼容历史行为（下游可能依赖它构建扩展/使用 pkg_resources）"""
        setuptools_reqs = self._get("setuptools")
        self.assertEqual(len(setuptools_reqs), 1)

    def test_setuptools_not_version_limited(self):
        """不限制版本：既不能有上限（否则 3.9+ 被钉到旧版），也不该写死下限（低版本 Python 无解）"""
        setuptools_reqs = self._get("setuptools")
        self.assertEqual(setuptools_reqs, ["setuptools"])

    def test_setuptools_not_marked_by_python_version(self):
        """不加 python_version 分流，避免 3.8+ 环境下 setuptools 消失造成隐式破坏"""
        for req in self._get("setuptools"):
            self.assertNotIn("python_version", req)

    def test_packaging_declared(self):
        packaging_reqs = self._get("packaging")
        self.assertEqual(len(packaging_reqs), 1)
        self.assertNotIn("python_version", packaging_reqs[0])


class MergeRequirementsTest(unittest.TestCase):
    """dist 打包时的依赖合并，验证 marker 不会被吞掉"""

    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp_dir, True)
        with open(os.path.join(self.tmp_dir, "requirements.txt"), "w") as fd:
            fd.write(
                "six >= 1.11.0\n"
                "ply == 3.11\n"
                'packaging; python_version >= "3.8"\n'
                'setuptools; python_version < "3.8"\n'
            )

    def test_merge_keeps_marker_and_adds_qtaf(self):
        generator = DistGenerator("1.0.0")
        with modify_settings(PROJECT_ROOT=self.tmp_dir):
            reqs = list(generator._merge_requirements())

        self.assertIn("six>=1.11.0", reqs)
        self.assertIn("ply==3.11", reqs)
        self.assertIn("qtaf", reqs)
        marked = [it for it in reqs if "python_version" in it]
        self.assertEqual(len(marked), 2)
        self.assertTrue(any(it.startswith("packaging") for it in marked))
        self.assertTrue(any(it.startswith("setuptools") for it in marked))

    def test_merge_without_requirements_file(self):
        empty_dir = os.path.join(self.tmp_dir, "empty")
        os.makedirs(empty_dir)
        generator = DistGenerator("1.0.0")
        with modify_settings(PROJECT_ROOT=empty_dir):
            reqs = list(generator._merge_requirements())
        self.assertEqual(reqs, ["qtaf"])


if __name__ == "__main__":
    unittest.main()
