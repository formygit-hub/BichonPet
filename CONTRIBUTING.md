# 参与开发

## 环境

* Windows 10/11 x64 + Python 3.10+（跑窗口与打包）
* 任意平台 + Python 3.10+（跑纯逻辑测试，Win32 部分自动走空桩）

```bat
pip install -r requirements.txt -r requirements-dev.txt
pytest -q
python -m pyflakes pet.py bichon/*.py
```

调试入口：`python pet.py --demo` / `--demo2` ~ `--demo5` 会依次自动演示动作，
方便截图比对。`python selftest.py` 是原有的无窗口冒烟脚本，保留作为补充。

## 代码分层

| 位置 | 职责 | 能否在非 Windows 上测 |
|---|---|---|
| `pet.py` | 装配、状态机、动画轨道、绘制 | 可 import / 实例化 / 合成一帧 |
| `bichon/win32_api.py` | 常量、结构体、DLL 签名、DPI 与单实例辅助 | 空桩，可测 |
| `bichon/config_store.py` | 配置原子写、备份、损坏恢复、类型校验 | 完全可测 |
| `bichon/fonts.py` | 字体候选与兜底 | 完全可测 |
| `bichon/render.py` | 预乘 alpha、描边、帧率决策 | 完全可测 |
| `bichon/input_poll.py` | 120Hz 键鼠采样与边沿队列 | 逻辑可测 |
| `bichon/todo.py`、`pomodoro.py` | 待办与番茄钟纯逻辑 | 完全可测 |
| `bichon/menu.py` | 菜单结构与命令 id | 完全可测 |
| `bichon/ambient.py` | 待机小动作的三态、渐变曲线、节奏与防连续重复 | 完全可测 |
| `bichon/fullscreen.py` | 全屏四档策略、按显示器检测、迟滞、挂件几何 | 纯函数部分可测 |
| `bichon/dpi.py`、`fullscreen.py` | DPI 换算与全屏检测 | 纯函数部分可测 |
| `bichon/logging_util.py` | 分级、限流、截断日志 | 完全可测 |
| `bichon/paths.py` | 只读资源 / 可写数据目录与旧文件迁移 | 完全可测 |

**新增逻辑请优先放进 `bichon/` 并写成纯函数 + 单测**，别再往 `pet.py` 里堆。
涉及表情状态机时，一律走 `ambient.phase()` 的 enter/hold/exit/ended 四段，
不要在 `_body_raw` 里用裸的 `at < X` 做帧替换——那正是 v3 修掉的闪烁根因。
**更不要在渲染路径里把两张整帧图按 alpha 混合**（`Image.blend` /
`alpha_composite` 都不行）：两张姿态、尺寸、位置不同的图叠在一起必然出现重影，
这是 cross-fade 的固有属性。画布上任何时刻只应有一张完整的狗帧；需要缓动就用
`ambient.morph()` 对这一张帧做缩放/位移。已有 AST 测试会卡住回归。
涉及全屏行为时，先改 `fullscreen.py` 的纯函数与迁移逻辑，再动 `_sync_fullscreen`。
任何 Win32 调用都要通过 `win32_api` 声明签名；访问不存在的老系统 API 必须
用 `try/except` 或 `_decl()` 包住，不能让 import 阶段崩掉。

## 提交前

1. `pytest -q` 全绿；
2. `python -m pyflakes pet.py bichon/*.py` 无告警；
3. 涉及菜单时，确认 `menu.HANDLED_IDS` 与 `pet.py::_menu_action` 的分支一致
   （已有测试会卡住）；
4. 涉及配置时，在 `config_store.DEFAULT_CONFIG` 加字段并给保守默认值，
   不要删除已有键；
5. 涉及画面时，跑一遍 `--demo` 系列截图比对，避免残影 / 脚底错位；
6. 菜单新增项时确认 `menu.HANDLED_IDS` 与单选标记同步（已有测试会卡住）；
7. 在 `CHANGELOG.md` 记一条，能写清「修了什么现象」比写「优化代码」有用。

## 素材

见 [docs/ASSETS.md](docs/ASSETS.md)。`tools/_cache/` 是抠图中间产物，
已被 `.gitignore` 排除，不要提交。

## 发布

推送 `v*` tag 会触发 `.github/workflows/build.yml`：在 Windows runner 上用
PyInstaller 打单文件 exe，生成 SHA256 校验文件并上传 artifact；tag 推送时
自动附到 Release。签名仍需要维护者本地完成。
