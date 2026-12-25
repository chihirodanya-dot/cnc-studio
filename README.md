# CNC Studio 集成工程：AICNC Studio × FreeCAD CAM × OpenCAMLib

面向 **三轴 CNC 铝合金加工** 的「仿真 + 自动编程」原型工程：把三个开源项目组合成一条可运行的流水线。

- **AICNC Studio（MIT）** — 产品层：自然语言/结构化工艺规划、仿真段、后处理、G 代码安检、装夹作业单（vendored 快照位于 `third_party/aicnc-studio`）。
- **FreeCAD CAM（LGPL-2.1-or-later，FreeCAD 26.3.0）** — 外部工艺引擎：在独立的 `FreeCADCmd` 进程中生成 Profile / Adaptive / Pocket / MillFace 刀路，隔离运行、不修改 FreeCAD、不把 LGPL 代码复制进 AICNC。
- **OpenCAMLib（LGPL-2.1-or-later，2023.01.11）** — 外部 3D 曲面引擎：在独立 Python 进程中生成平行行切（Drop-Cutter）与水线（Waterline）刀路。

三者的输出统一经过 **Neutral Toolpath IR**（`integration/model.py`）→ 转换为 AICNC 的 `OperationPlan` / `ToolpathSegment` → 复用 AICNC 的**后处理**（三菱 M60/M70、FANUC 0i-MF、新代、Haas、LinuxCNC、Mach3、GRBL、FluidNC 等模板）与 **G 代码安检**，最终得到同一个 `PlanResponse`（含零件、工序、仿真段、G 代码、安全检查、装夹作业单）。

提供免构建的**网页终端** `http://127.0.0.1:8000/console`：选择示例/引擎、编辑 JSON、上传 STEP/STL、探测 STEP 面、一键运行、查看 **三维刀路预览（可旋转/缩放/播放）** 与二维俯视、G 代码、下载 `.nc` / `plan.json`。三维预览使用本地 vendored 的 three.js r149（MIT），不依赖 CDN。

并内置**型材多面加工（调转装夹）工作流**：真实/预设挤出截面 + 多道装夹序（顶面、±Y 侧面、底面、±X 端面）→ 自动旋转/WCS 变换 + 每序独立刀路、G 代码、装夹说明 + 跨装夹序体素材料去除仿真 + 3D 预览（剩余毛坯体素 + 本序刀路 + 走刀回放）。

**实件自动编程已落地**：给定「毛坯 STEP + 成品 STEP」的双模型差集、特征识别、装夹与刀路自动生成已在下铝件（AL6063-T5，806.99 mm）上跑通：**S1 顶面 3 道工序 → 翻面 → S2 侧面 20 道工序，全程只用一把 M3（Ø3.0）平底立铣刀，不做窄边清角**（详见 §3.8 与 `customer_models/下铝件/`）；早期规划背景见 [`docs/STOCK_TO_PART_AUTO_CAM.md`](docs/STOCK_TO_PART_AUTO_CAM.md)。

> 已在本机实际跑通并验证（2026-12-22）：Python 3.11.9 + AICNC Studio backend + FreeCAD 26.3.0（conda-forge/portable）+ OpenCAMLib 2023.01.11。

---

## 1. 已验证状态

| 验证项 | 结果 |
|---|---|
| AICNC 上游后端单测（`python -m unittest discover -s backend/tests`） | 223 项中 222 通过；唯一失败为 `test_global_command_returns_global_changes`（需要真实 LLM Key 的在线用例，本机无 Key 时走离线兜底，属预期） |
| AICNC 原生 `/api/plan`（6061 铝板、三菱 M70） | 通过：生成工序、G 代码、仿真段、安检 |
| 本工程集成测试（`integration/tests`） | **49 项全部通过**：路径转换 6、OCL 桥 6、FreeCAD 桥 6、API 4、网页终端/示例 7、型材多面加工 12、特征刀路生成 5、实件案例 API 3 |
| FreeCAD worker（`FreeCADCmd` 26.3.0） | Profile / Adaptive / Pocket / MillFace 四种工序均生成非空刀路；`examples/freecad_profile_6061.json` 生成 48 段刀路、FANUC 后处理交叉校验通过 |
| OpenCAMLib worker | 平面块平行行切 Z 恒等于顶面（0 mm）；曲面样例（60×40，顶面 -1.5..0 mm）平行行切 Z 范围 -1.5..0；水线在 -0.5/-1.0/-1.5 mm 生成 3 圈等高环 |
| 集成 API（`TestClient`） | `GET /api/integration/engines`、`POST /api/integration/plan`（freecad / opencamlib）、`POST /api/integration/hybrid/plan` 均 200，`can_export=true`，安全检无 error |
| 网页终端 `/console` | Chrome headless 实测：选择示例并点击运行，OCL 1.77 s、FreeCAD Profile 2.05 s、hybrid 1.41 s、AICNC 原生 0.04 s 返回并渲染；刀路 Canvas、G 代码预览（限 4000 行）、上传与 probe 均通过；截图见 `logs/console-ui-result-panel.png` |
| 三维刀路预览（`/console`） | headless Chrome + CDP 实测：three.js r149 加载成功，OCL 平行行切 12,495 段全部入 3D 场景（切削/快移/球头标杆/毛坯参考框/网格/坐标轴）；左键旋转（theta −0.9→−1.46）、滚轮缩放（半径 84.1→54.6）、播放 1.6 s 进度 11%、暂停/续播、进度条 50% 定位、G00 显隐、3D↔2D 切换、双击/按钮复位均通过；FreeCAD Profile 的圆弧按 I/J 采样成 330 个顶点、5 层轮廓三维显示正常；截图见 `logs/console-ui-3d.png`、`logs/console-ui-3d-freecad.png` |
| 型材多面加工引擎（`integration/extrusion`） | 4040 简化型材 100 mm、3 道装夹序（顶面 / +Y 侧面 / −Y 侧面）：每序 CAM + AICNC 后处理/安检均 `can_export=true`、无 error；3 道工序合计 324/248/248 段；体素 1.5 mm 跨序去除：42,009 → 41,179 → 40,681 → 40,166 体素；DXF 30×20（带缺口+圆孔）提取 8 点外轮廓 + 1 内孔正确 |
| 型材网页终端实测 | Chrome headless + CDP：选型材示例 → 运行 0.10 s → 3 个装夹序页签；3D 含 41,179 个剩余毛坯体素实例 + 刀路 + 球头标杆；切到 S2/S3 正确切换旋转/WCS/刀路（体素 40,681 / 40,166）；上传 DXF 截面自动写入 `job.profile` 并可继续运行；截图 `logs/console-ui-extrusion3d.png`、`logs/console-ui-extrusion3d-s2.png` |

---

## 2. 目录结构

```
cnc-studio/
├─ README.md                              本文件
├─ THIRD_PARTY_NOTICES.md                 许可与第三方声明
├─ integration/                           集成代码（本工程原创，依赖仅标准库 + AICNC 模型）
│  ├─ model.py                            Neutral Toolpath IR（Move / Operation / EngineResult）
│  ├─ path_convert.py                     FreeCAD Path.Command / G 代码 → Move（G0/G1/G2/G3、R/IJ 圆弧）
│  ├─ ainc_adapter.py                     IR → AICNC OperationPlan / ToolpathSegment（断点补安全 rapid）
│  ├─ bridge.py                           子进程桥：FreeCADCmd worker、OCL worker；日志与错误处理
│  ├─ service.py                          外部引擎结果 + hybrid 合并 → AICNC 后处理/安检/PlanResponse
│  ├─ router.py                           FastAPI 路由（/api/integration/*）
│  ├─ examples.py                         网页终端用的 7 个内置示例（spec + plan_request）
│  ├─ console_routes.py                   静态网页终端路由（/console、/、静态资源）
│  ├─ autocam/                            实件自动编程案例 API（/api/autocam/*：读取下铝件 NC/plan/网格）
│  ├─ workers/
│  │  ├─ freecad_worker.py                在 FreeCADCmd 内运行：建 Job/刀具/工序，导出 IR 与可选的 FreeCAD 后处理
│  │  └─ ocl_worker.py                    独立 Python 进程：STL → OCL Drop-Cutter / Waterline → IR
│  ├─ tests/                              49 项集成测试（unittest，含 test_console_api.py / test_extrusion.py / test_feature_cam.py / test_autocam_api.py）
│  └─ extrusion/                          型材多面加工（新）
│     ├─ profiles.py                      2020/3030/4040/8080 简化预设 + 自定义 outer/holes + DXF 截面提取
│     ├─ cam.py                           面铣/矩形槽/矩形型腔/圆孔螺旋清腔（setup-local 2.5D 刀路）
│     ├─ feature_cam.py                   差集特征刀路：任意多边形型腔（行切+轮廓）、圆孔圆周插补、薄筋平端缺口、开端修短、深窄槽连续下刀
│     ├─ sim.py                           型材体素毛坯、面→旋转矩阵/WCS、跨序材料去除仿真
│     ├─ engine.py                        多序 CAD/CAM/后处理/安检/仿真编排 → 响应
│     ├─ examples.py                      型材示例列表
│     └─ routes.py                        /api/extrusion/{examples,plan,profile-from-dxf}
├─ console/                               网页终端（原生 HTML/CSS/JS，无构建步骤、无 CDN 依赖）
│  ├─ index.html                          页面结构
│  ├─ styles.css                          深色终端风格样式
│  ├─ app.js                              示例/引擎调用、结果渲染、2D Canvas + 3D three.js 刀路预览、走刀回放、上传/probe、下载
│  └─ vendor/
│     ├─ three.min.js                     three.js r149（MIT，用于离线 3D 预览）
│     └─ THREE-LICENSE.txt                three.js 许可文本
├─ third_party/aicnc-studio/              AICNC Studio 上游快照（MIT，未改动原文件；仅新增 app/main_integrated.py）
├─ examples/
│  ├─ aluminum_plate_6061.step            样例 STEP：80×60×20 带 40×30×8 型腔 + 2×Ø8 通孔
│  ├─ curved_cover_6061.stl               样例 STL：60×40 余弦凸面顶盖（Z -12..0）
│  ├─ make_stl_sample.py                  生成 curved_cover_6061.stl
│  ├─ freecad_profile_6061.json           FreeCAD Profile 作业规格
│  ├─ freecad_adaptive_pocket_6061.json   FreeCAD Adaptive + Pocket 作业规格（Face45 为样例型腔底面）
│  ├─ ocl_parallel_6061.json              OCL 平行行切作业规格
│  ├─ ocl_waterline_6061.json             OCL 水线作业规格
│  └─ extrusion_4040_top_side.json        型材多面加工示例（4040 顶面 + 两侧铣槽/钻孔，3 次装夹）
├─ scripts/demo_integration.py            一键演示（经由集成 API 跑 ocl / freecad / hybrid，并写出 NC）
├─ scripts/autoprog_lower.py              下铝件自动编程：读取差集区域 → S1/S2 特征刀路 → AICNC 后处理/安检 → NC/plan
├─ scripts/export_lower_mesh.py           把下铝件成品 STEP 网格化到 S1/S2 局部坐标（终端 3D 模型）
├─ customer_models/下铝件/                 客户实件：DWG/DXF、成品/毛坯/差集 STEP、分析报告、脚本与 nc/ 参考程序/加工说明
├─ logs/                                  运行日志与终端截图（仓库仅跟踪 README 引用的 *.png 截图；*.log 等运行产物不入库）
├─ uploads/                                网页终端上传的模型（运行时自动创建，不入库）
├─ output/                                 demo 运行输出（不入库）
├─ tools/                                  本地 LibreDWG 0.15 工具（约 67 MB，不入库；需要 DWG→DXF 时另行下载）
└─ .venv/                                 Python 3.11 虚拟环境（不入库，按 §3.1 创建）
```

本机 FreeCAD 安装在 `D:\fc\FreeCAD_26.3-Windows-x86_64`（portable 解压，约 1.9 GB）；工作区外不影响代码，设置 `CNC_FREECAD_CMD` 或按 §3 的默认探测路径即可。

> **仓库未包含的内容**：`.venv/`（约 789 MB）、`tools/libredwg/`（约 67 MB 本地工具）、`logs/*.log`、`output/`、`uploads/`、`__pycache__/` 等运行产物均通过 `.gitignore` 排除；克隆后按 §3.1 自行创建虚拟环境并安装依赖即可。`third_party/aicnc-studio/` 为上游 AICNC Studio（MIT）快照，原样保留，仅在 `backend/app/main_integrated.py` 增加集成入口。
>
> **客户图纸/CAD 不入库**：`customer_models/` 下的原始图纸（DWG/DXF）、CAD/STEP/STL 模型及派生的截面图 PNG **已从 Git 提交中清除并加入 `.gitignore`**（本地工作副本仍保留，仅不随仓库发布）；仓库只保留脱图后的自动化脚本、分析/加工说明、NC、plan 与终端预览网格数据。

---

## 3. 快速开始

### 3.1 依赖环境

已验证环境：

- Python **3.11.9**（`.venv`：`fastapi`、`pydantic`、`cadquery-ocp`、`shapely`、`numpy`、`opencv-python-headless` 等 AICNC 依赖 + `opencamlib==2023.1.11`）
- FreeCAD **26.3.0**（portable，`bin/freecadcmd.exe`）。镜像下载（国内较快）：
  `https://mirrors.tuna.tsinghua.edu.cn/github-release/FreeCAD/FreeCAD/LatestRelease/FreeCAD_26.3-Windows-x86_64.7z`
- OpenCAMLib：`pip install opencamlib`（PyPI 提供 Python 3.9–3.14 的 Windows 预编译 wheel；本机从清华镜像安装）
- Node.js/pnpm 仅在上游前端开发时需要；本集成的 API 不依赖前端构建。

安装（本机已装好，可跳过）：

```powershell
cd cnc-studio   # 仓库根目录
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r third_party\aicnc-studio\backend\requirements.txt
.\.venv\Scripts\python.exe -m pip install opencamlib
```

> 注：`python-solvespace` 在本机未安装成功，但 AICNC 后端可正常导入并通过除在线 LLM 用例外的测试；如使用草图求解相关功能再单独安装。

环境变量：

```powershell
$env:CNC_FREECAD_CMD = 'D:\fc\FreeCAD_26.3-Windows-x86_64\bin\freecadcmd.exe'  # 可选；按实际安装路径修改，不设则自动探测 D:\fc\FreeCAD*
$env:CNC_OCL_PYTHON  = (Resolve-Path '.\.venv\Scripts\python.exe').Path  # 可选；默认当前后端解释器
```

### 3.2 启动集成后端

新增了 `third_party/aicnc-studio/backend/app/main_integrated.py`：导入上游 `app.main.app` 并挂载集成路由，**不改动** 上游 `/api/plan` 等任何现有路由。

```powershell
cd third_party\aicnc-studio\backend
..\..\..\.venv\Scripts\python.exe -m uvicorn app.main_integrated:app --host 127.0.0.1 --port 8000
```

打开 `http://127.0.0.1:8000/console` 直接使用网页终端（根路径 `/` 也会自动跳转）；`http://127.0.0.1:8000/docs` 可调试 API。上游前端（`frontend/`，`npm run dev` → 127.0.0.1:5173）保持原样，仍走原生 `/api/plan`。

### 3.3 网页终端（`/console`）

- **引擎状态条**：实时显示 AICNC 原生 / FreeCAD CAM / OpenCAMLib / 混合引擎是否可用、版本与路径；右上「刷新引擎」重查。
- **示例**：下拉切换 7 个内置示例（OCL 平行行切/水线、FreeCAD Profile/Adaptive+Pocket、混合 OCL/FreeCAD、AICNC 原生）；选择示例自动带出 `spec` 与 `plan_request`。
- **运行方式**：外部 FreeCAD / 外部 OpenCAMLib / 混合（+FreeCAD / +OCL）/ AICNC 原生。切换方式只改请求路由，不改 JSON 内容。
- **型材多面加工模式（新增）**：模式选「型材 · 多面加工（调转装夹）」或直接选「型材 · 4040 …」示例；左侧 `① 型材作业 JSON` 编辑 `profile`/`length`/`tools`/`setups`；「⇪ 上传 DXF 截面」把真实截面（外轮廓+内孔）写入 `job.profile`；运行后右侧出现装夹序页签 `S1/S2/S3…` 与调转说明横幅（旋转说明、WCS、R/T、毛坯包络、体素统计）；3D 视图显示**该序剩余毛坯体素 + 本序刀路 + 球头标杆回放**，可勾选「显示剩余毛坯」；每序有独立 NC 文件、G 代码页签、安检与作业单说明；型材模式下 `下载 plan.json` 导出全部装夹序的 `extrusion_plan.json`。截图：`logs/console-ui-extrusion3d.png`、`logs/console-ui-extrusion3d-s2.png`。
- **实件自动编程模式（新）**：示例下拉选「实件 · 下铝件（单把 M3 平底刀 · 先干完 S1 顶面 → 再翻面 S2）」（控制台默认直接载入该案例）。按最新要求“**都用一把 M3 的平底铣刀，不用清边；先干完一面再干另一面**”：S1、S2 全程只用同一把 **M3（Ø3.0）3F 铝用平底立铣刀**（T03/H03，S10000，F550/120），程序内无换刀；页签严格按 `S1 ① 先干完顶面（+Z 朝上）· 单把 M3 平底刀` 全部 3 道工序（O1001，约 0.9 min）→ 检查 → 翻面 → `S2 ② 翻面后干（+Y 侧朝上）· 同一把 M3 平底刀` 全部 20 道工序（O1002，约 7.9 min）。Ø3 进不去的窄边、小缺口、底脚窄台阶不做清边，未编入。左侧只读显示案例摘要，右侧横幅显示加工顺序/装配/零点/刀具/覆盖校验 + 本序真实零件三角网格（6465 三角面）与刀路；3D 控制栏有「显示零件模型」开关与 **「端面视角」** 按钮，两序各自加载本序局部坐标的网格；另有工序表、G 代码、安检与下载。接口：`GET /api/autocam/examples`、`GET /api/autocam/cases/lower_aluminum`。截图：`logs/console-ui-autocam-s1-model.png`、`logs/console-ui-autocam-s1-endview.png`、`logs/console-ui-autocam-s2-model.png`、`logs/console-ui-autocam-s2-endview.png`。
- **G 代码与刀路同步高亮（新）**：点击「播放刀路」或拖动进度条时，3D 刀位/刀具标杆走到哪一段，下方 G 代码就**自动高亮当前执行的代码行并滚动跟随**（G 代码标题右侧显示 `▶ 当前第 N 行 · 文件名`，当前行琥珀色高亮）；单把 M3 方案下 S1 的 464 个非零刀路段、S2 的 2239 个非零刀路段全部与 G 代码行一一映射（跳过注释/装刀/工序起始姿态行）；超过 4000 行的程序（如 OCL 12,495 段）采用 4000 行滑动窗口自动跟随；同时修正了回放中跨工序跳转时刀具斜穿模型的动画问题（改为瞬移、不占行程时间）。截图：`logs/console-ui-gcode-highlight.png`。
- **JSON 编辑**：左侧两个页签分别编辑外部引擎 `spec` 与 AICNC `plan_request`；「美化 JSON」、机床/控制器下拉（写入 `plan_request.machine_id`）可直接改参数。
- **上传模型**：「上传模型」把 STEP/STL/IGES 存到 `uploads/`。上传 STEP 时若当前是 OCL 模式会自动切到对应的 FreeCAD / 混合 FreeCAD 模板，写入 `model.path`，随后自动 `probe` 列出 Face 编号/面积/法向/Z 范围并按包围盒更新 `plan_request` 的工件/毛坯尺寸；上传 STL 时若当前是 FreeCAD 模式会自动切到对应的 OCL / 混合 OCL 模板并写入 `stl_path`。切换/填好后可继续编辑工序、刀具、毛坯尺寸再运行（已用 headless Chrome 实测：上传样例 STEP → 自动探测 → 运行 FreeCAD Profile 成功出 NC）。
- **运行结果**：摘要卡片、工序表、**三维刀路预览**、G 代码页签预览（长程序预览前 4000 行）、复制/下载 `.nc`、下载 `plan.json`、安全检查列表、响应 JSON 概览。
- **三维刀路预览（默认视图）**：three.js r149 本地 vendored（离线可用）。显示切削刀路（按 Z 深浅着色：青绿=浅、橙红=深）、G00 快移灰线（可勾选显隐）、圆弧按 I/J 采样成折线、毛坯参考框（优先取 `setup_sheet` 毛坯尺寸，按刀路包络居中估算）、XY 地面网格、XYZ 坐标轴、球头刀具标杆。交互：左键旋转、右键或 Shift+左键平移、滚轮缩放、触屏单指旋转/双指缩放、双击或「复位视角」恢复默认视角；工具栏可「播放刀路/暂停/继续/重新播放」「回到起点」、0.5×–4× 倍速、进度条拖动，实时显示当前 X/Y/Z 与进度；「二维俯视」页签可切回 2D Canvas 预览。
- **终端日志**：记录每个操作（载入示例、POST 请求、耗时、成功/失败、错误详情），可一键清空。
- 实测截图：`logs/console-ui.png`（初始界面）、`logs/console-ui-result-panel.png`（OCL 运行结果）。

> 网页终端用原生 HTML/CSS/JS，不依赖 Node 构建、不加载外部 CDN，离线可用；如浏览器缓存旧版，Ctrl+F5 强刷即可。

### 3.4 API

- `GET /console` — 网页终端页面；`GET /` 自动 307 跳转到 `/console`。
- `GET /api/integration/examples` — 7 个内置示例（`mode` / `spec` / `plan_request`），网页终端的数据来源。
- `POST /api/integration/upload` — multipart 上传 STEP/STP/STL/IGS/IGES（≤60 MB），保存到 `uploads/`，返回 `stored_path` / `kind` / `size`。
- `POST /api/integration/probe` — `{"model_path": "..."}`，用 FreeCAD worker probe 模式返回 `faces`、`top_face`、`bbox` 与 FreeCAD 版本。
- `GET /api/extrusion/examples` — 型材多面加工示例（`extrusion_4040` 顶面+±Y 侧面三次装夹）。
- `POST /api/extrusion/plan` — 请求体 `{"job": {型材作业 JSON}}`；返回 `setups[]`，每序含旋转/WCS/局部坐标 `plan`（AICNC PlanResponse）与 `simulation`（剩余毛坯体素位图），顶层含 `simulation` 汇总与 `notes`。
- `POST /api/extrusion/profile-from-dxf` — multipart 上传 `.dxf` 截面，返回 `profile`（`outer` + `holes` + `bbox`），自动取最大闭合轮廓为外轮廓、其内闭合轮廓为内孔。
- `GET /api/integration/engines` — 返回 builtin / freecad / opencamlib / hybrid 的可用状态、版本/路径、许可说明。
- `POST /api/integration/plan` — 用单个外部引擎出完整 `PlanResponse`：
  ```json
  {
    "engine": "opencamlib",          // 或 "freecad"
    "spec": { /* 对应 worker 作业规格，见 examples/*.json */ },
    "plan_request": { /* 与上游 /api/plan 的 PlanRequest 相同；提供机床/材料/后处理/毛坯元数据 */ }
  }
  ```
- `POST /api/integration/hybrid/plan` — 先用 AICNC 原生引擎跑 `plan_request.part` 的 2.5D 特征工序，再追加外部引擎工序（`external_engine`: `"freecad"` 或 `"opencamlib"`，`spec` 同上），合并后统一后处理 + 安检：
  ```json
  {
    "external_engine": "opencamlib",
    "spec": { /* OCL / FreeCAD 作业规格 */ },
    "plan_request": { /* 原生 2.5D 特征在这里定义；外部工序从 spec 进入 */ }
  }
  ```

**坐标约定（重要）**：外部引擎（FreeCAD / OCL）的刀路坐标就是 **STEP/STL 模型的原始坐标系**；AICNC 的 `plan_request.part` 只用于机床/材料/后处理/安检与作业单。请让模型的 WCS 与机床上找正的原点一致（样例 STEP/STL 均为顶面 Z=0、XY 从零件左下角起算）。`plan_request.part` 的毛坯尺寸应覆盖外部刀路范围，否则安检的行程提示会失真。

PowerShell 调 OCL 示例：

```powershell
$oclSpec = Get-Content 'D:\deepseek工作区\cnc-studio\examples\ocl_parallel_6061.json' -Raw -Encoding UTF8 | ConvertFrom-Json
$body = @{
  engine = 'opencamlib'; spec = $oclSpec
  plan_request = @{
    part = @{ id='sample'; name='6061 测试件'; source='preset'; length_x=60; width_y=40; thickness_z=12;
              stock_x=60; stock_y=40; stock_z=12; stock_top_allowance=0; material_id='al_6061';
              dimensions_verified=$true; features=@() }
    machine_id='mitsubishi_m70_manual'; tool_change_mode='split_by_tool'; tools=@()
  }
} | ConvertTo-Json -Depth 12
$bytes = [Text.Encoding]::UTF8.GetBytes($body)
$resp = Invoke-RestMethod -Uri 'http://127.0.0.1:8000/api/integration/plan' -Method Post -ContentType 'application/json; charset=utf-8' -Body $bytes
$resp.operations | Select-Object id, op_type, tool_number, rpm, estimated_seconds
$resp.gcode_files | Select-Object filename, line_count
```

### 3.5 一键 Demo（无需手工构造请求）

```powershell
cd cnc-studio   # 仓库根目录
.\.venv\Scripts\python.exe scripts\demo_integration.py ocl        # OpenCAMLib 平行行切（60×40 曲面样例）
.\.venv\Scripts\python.exe scripts\demo_integration.py freecad    # FreeCAD Profile（80×60 铝板样例）
.\.venv\Scripts\python.exe scripts\demo_integration.py hybrid     # AICNC 原生顶面 + OCL 曲面精加工
```

输出：`output/<mode>/plan.json`（完整 PlanResponse）与 `output/<mode>/*.nc`（AICNC 后处理生成的 NC 文件）。

### 3.6 跑测试

```powershell
cd cnc-studio   # 仓库根目录
# 集成测试（49 项，含型材多面加工 12 项、特征刀路 5 项、实件案例 API 3 项）
.\.venv\Scripts\python.exe -m unittest discover -s integration\tests -t . -v
# 上游 AICNC 后端测试（223 项中 222 通过；唯一失败是需真实 LLM Key 的在线用例）
$env:PYTHONPATH = (Resolve-Path '.\third_party\aicnc-studio\backend').Path
.\.venv\Scripts\python.exe -m unittest discover -s third_party\aicnc-studio\backend\tests
```

> Windows PowerShell 会把子进程写到 stderr 的 warning 显示成红色并返回 `[exit code: 1]`，以 unittest 自己的 `OK` 为准。测试日志在 `logs/`。

### 3.7 型材多面加工工作流（新增）

适用场景：来料为铝型材（挤出截面，沿长度方向 X 挤出），需要在顶面/底面/两侧面甚至端面上铣平面、开槽、铣型腔、打侧孔，而三轴机床每次只能从上方加工一个面——通过多次调转装夹完成全部特征。该工作流把「截面建模 → 多序装夹/旋转 → 每序 CAM/后处理 → 每序 NC 与作业单 → 跨序余料仿真 → 3D 预览」串成一次提交。

**坐标约定**

- 模型坐标：挤出方向 = X（0..length）；截面 (u,v) → (Y,Z)，已平移到最小值为 0；材料为截面沿 X 拉伸，顶面 Z=H。
- 装夹序局部坐标（CAM/CNC 使用）：局部 +Z 为刀具轴（朝上离开夹具）；局部 X/Y 从旋转后毛坯的最小角起算；Z0 = 旋转后最高面，材料在 Z∈[-Hz, 0]。
- 面 → 局部坐标的变换 `p_local = R·p_model + T` 由 `face` 自动生成，六种面都支持：

| face | 对应面 / 模型外法向 | 调转说明（写入作业单） |
|---|---|---|
| `top` | 顶面 +Z | 不调转：型材平放，顶面朝上 |
| `bottom` | 底面 −Z | 翻面 180°（绕 X 轴）：原底面朝上 |
| `side_pos_y` | +Y 侧面 +Y | 调转 +90°（绕 X 轴）：原 +Y 侧面朝上 |
| `side_neg_y` | −Y 侧面 −Y | 调转 −90°（绕 X 轴）：原 −Y 侧面朝上 |
| `end_pos_x` | +X 端面 +X | 立起调转端面：原 +X 端面朝上（绕 Y 轴） |
| `end_neg_x` | −X 端面 −X | 立起调转端面：原 −X 端面朝上（绕 Y 轴） |

每道装夹序输出独立的对象：`rotation_rows` / `translation`（R/T）、`rotation_desc`、`wcs`、`extents`（Wx, Wy, Hz）、`plan`（AICNC PlanResponse：本序局部坐标下的 operations / toolpath_segments / gcode_files / safety_checks / setup_sheet）与 `simulation`（本序加工后的剩余毛坯体素，base64 位图）。NC 文件名以 `S1_`、`S2_…` 开头；程序使用 G54，每序重新找正；`setup_sheet.operator_reminders` 写入调转与对刀说明。

**型材作业 JSON（见 `examples/extrusion_4040_top_side.json`）**

```jsonc
{
  "project": "4040 型材：顶面 + 两侧铣槽/钻孔（三次装夹）",
  "profile": {"preset": "4040"},   // 或 {"name":"真实截面","outer":[[u,v],...],"holes":[[[u,v],...]]}
  "length": 100.0,
  "voxel": 1.5,                    // 可选：体素仿真精度 mm（缺省自动 0.75–1.5，超 42 万体素自动加粗）
  "material_id": "al_6061", "machine_id": "mitsubishi_m70_manual", "tool_change_mode": "split_by_tool",
  "tools": [{"tool_number":1,"name":"D6 铝用3刃立铣刀","type":"end_mill","diameter":6.0,"flutes":3,"flute_length":18.0,"stickout":30.0,"rpm":12000,"feed_xy":1500,"feed_z":300,"coolant_mode":"mql_mist"}],
  "setups": [
    {"id":"S1","label":"顶面（不调转）","face":"top","description":"型材平放，顶面朝上。","operations":[
      {"id":"top_face","type":"face","x":50.0,"y":10.0,"length":80.0,"width":10.0,"z_bottom":-0.6,"step_down":0.6,"step_over":3.0},
      {"id":"top_hole","type":"hole","x":20.0,"y":10.0,"diameter":6.8,"z_bottom":-10.0,"step_down":1.0},
      {"id":"top_slot","type":"slot","x":60.0,"y":30.0,"length":30.0,"width":8.0,"z_bottom":-4.0,"step_down":1.0,"step_over":3.3}
    ]},
    {"id":"S2","label":"侧面 +Y（调转 +90°）","face":"side_pos_y","operations":[
      {"id":"side_pos_face","type":"face","x":50.0,"y":10.0,"length":80.0,"width":10.0,"z_bottom":-0.5},
      {"id":"side_pos_slot","type":"slot","x":28.0,"y":10.0,"length":20.0,"width":6.0,"z_bottom":-3.0},
      {"id":"side_pos_hole","type":"hole","x":72.0,"y":10.0,"diameter":6.8,"z_bottom":-8.0}
    ]}
  ]
}
```

工序均在**该序局部坐标**下定义：`x,y` 为矩形/孔中心，矩形 `length` 沿局部 X、`width` 沿局部 Y；Z0 = 该序顶面，向下为负。

| type | 含义 / 字段 |
|---|---|
| `face` | 面/侧平台精铣：矩形 `length×width`、`z_bottom`、`step_down`（默认 0.5）、`step_over`（默认 0.6D） |
| `slot` | 矩形槽清腔；宽度 < 刀径时按中心线开槽；`z_bottom`、`step_down`（默认 1.0）、`step_over`（默认约 0.55D） |
| `pocket` | 矩形型腔清腔（同 slot 的矩形行切，语义区分） |
| `hole` | 圆孔：`diameter`、`z_bottom` 或 `through:true`（从底面穿出）；刀具 ≤ 孔径；圆周/同心圆清腔 + 螺旋分层，G0/G1 输出。`step_down` 默认 0.8 |

工具：型材模块目前只支持平底立铣刀（end_mill，可用 `tool_number` 为不同工序选不同刀）；`rpm/feed_xy/feed_z` 可按工序覆盖刀具默认值，`safe_z` 默认 10；不含钻头啄钻、攻丝循环与 3D 曲面（这些继续使用原生 AICNC / FreeCAD / OCL 引擎）。

**仿真与预览**

- 体素仿真在每序的局部网格里按刀具圆柱扫掠（长度 = `flute_length`）去除材料，再映射回全局模型交给下一序——所以 S2/S3 是在 S1 已加工后的余料上继续去除。每序 `simulation` 是该序加工后的局部剩余毛坯位图；3D 视图用 InstancedMesh 显示体素 + 本序刀路 + 球头标杆回放。
- 已实测：4040 简化型材、长 100 mm、3 次装夹，体素 1.5 mm 时余料 42,009 → 41,179 → 40,681 → 40,166 体素；每序 `can_export=true`、安检无 error；S2/S3 刀路坐标正确落在旋转后的局部范围（X 0..100、Y 0..40）。
- 注意：体素为**近似预览**（默认 1.5 mm，3D 实例上限 26 万），不能替代实体尺寸/碰撞/工艺签核；内置 2020/3030/4040/8080 是简化示意截面（方料 + 四边直槽 + 中心孔），**实际生产请上传真实截面 DXF 或传入实测 outer/holes**。DXF 上传只提取并替换 `job.profile`，原有工序坐标/长度/刀具需要按新截面重新核对（软件不会自动改工序）；每序都需要物理调转并重新找正 G54。

### 3.8 实件自动编程示例：下铝件（AL6063-T5）

以客户“下铝件”为例跑通了「2D 图纸 + 配套 3D 装配体 → 毛坯/成品实体 → 布尔差集 → 特征识别 → 自动刀路 → AICNC 后处理/安检 → 参考 NC」：

- 输入与模型：`下铝件.DWG`（AL6063-T5，806.99×40.70×13.67）→ 配套 `HE3537铝型材装配20261209.STEP` 中提取成品实体 `lower_finished.step`（68.5482 cm³）；用户确认毛坯为截面直挤出 × **806.99 mm**；从 X=+40 处无加工截面沿 X 拉伸得到毛坯 `lower_stock.step`（69.9878 cm³）。**（注：客户原始 DWG/DXF、STEP/STL 与派生截面图已从仓库提交中清除，仅保留在本地；这些输入文件名用于说明生成过程，克隆本仓库后没有这些二进制图纸文件。）**
- 精确 B-rep 布尔差集：`lower_removed.step`，**1439.6 mm³（1.4396 cm³）**、19 个去除体；识别出 9 组「中臂 12 mm 缺口 + Ø8 侧孔」、2 个顶盖圆角方孔、左端 U 形通槽、两端顶盖边缘缺口、两端底脚台阶、端部退让与微小倒角，详见 `customer_models/下铝件/下铝件_自动分析报告.md` 与 `diff_summary.json`。
- 自动刀路/NC（`scripts/autoprog_lower.py`，机床选 `mitsubishi_m80_atc`（三菱 M70/M80 ATC，1000×550×550，≤10000 rpm），ATC 单程序，G54/H 补偿，FLOOD 冷却）：
  - **唯一刀具**：**M3（Ø3.0）3F 铝用平底立铣刀**（T03/H03，S10000，F550/120，FLOOD），S1/S2 共用；每个程序 `T03 M06`/`G43 H03` 只在开头出现一次，无换刀（`tool_changes_count=0`）。
  - **加工顺序**：**先干完 S1 顶面全部 3 道工序（O1001）并检查合格 → 翻转装夹找正 → 再干 S2 侧面全部 20 道工序（O1002）**；两序为独立程序，不交叉加工。
  - **S1**（O1001，顶盖 +Z 朝上，**第一序**）：`nc/S1_M80_ATC_ALL_OPS.nc`，**500 行 / 464 段**，3 道工序（左端 U 槽 + 端部退让 Ø3 可达主区、左右 2 个 4.5×4.5 R2 方孔），纯切削估算 **0.9 min（51.8 s）**。每层 0.50 mm、总深 1.75 mm；链式连续走刀 + 分层增量下刀（快速只下到上一层已切面以上 0.2 mm 再进给下刀）。2D 覆盖：全顶盖 132.82 mm² 中覆盖 94.71 mm²（**71.3%**），已加工区越出目标 0.000 mm²；方孔各约 99.7%，左端 U 槽/退让主区 86.3%。**不做清边**：两端边缘小缺口（各 4.41×1.85，各 6.26 mm²）、右端 1mm 端部退让窄条（15.20 mm²）、U 槽 1mm 窄边、极窄条与方孔 R2 角部残余（各约 0.05 mm²）未编入。
  - **S2**（O1002，+Y 侧朝上翻转，**第二序，必须等 S1 全部干完检查后再做**）：`nc/S2_M80_ATC_ALL_OPS.nc`，**2360 行 / 2239 段**，20 道工序（同一把 Ø3 刀：9 处中臂缺口 + 两端臂端修短 → 9× Ø8 通孔），纯切削估算 **7.9 min（472.7 s）**。臂缺口/臂端每层 0.80 mm；Ø8 孔用 Ø3 中心扎下清芯 + 圆周插补 R2.5（32 段/圈），每层 0.60 mm，到局部 Z=-15.70；均分层增量下刀。2D 覆盖：中臂缺口 9/9 **100.0%**、对相邻臂段过切 0.000 mm²，臂端 **100.0%**，Ø8 孔 **99.8%**（中心芯部 100%）。**不做清边**：两端底脚端部台阶（宽约 1.67 mm、深约 10 mm 的窄深槽，Ø3 进不去）整项未编入；C1/C0.3/F8 倒角/小缺口及孔口毛刺留给钳工或后续小刀/电加工。
  - 两序 AICNC 安检 6 项全 ok、`can_export=true`；两序合计纯切削约 **8.7 min（524.5 s）**。定位为**参考程序**：Ø3 单把刀方案中 S2 的 Ø8 孔为小刀深孔（深约 15.7 mm，顶盖间隙约 4.9 mm），必须核对实际 Ø3 长刃/悬伸刀具与夹头、充分排屑冷却，空运行/单段/倍率试切后再做首件。
- 定位：**参考程序**，必须先按 `nc/NC_加工说明.md` 第 8 节完成刀柄/刀具/夹具核对、空运行、单段/倍率试切与首件检测；未在真机验证。
- 网页终端：刷新 `http://127.0.0.1:8000/console` 默认载入「实件 · 下铝件（单把 M3 平底刀 · 先干完 S1 顶面 → 再翻面 S2）」；页签按 `S1 ① 先干完顶面 · 单把 M3 平底刀` → `S2 ② 翻面后干 · 同一把 M3 平底刀` 排序，横幅写有加工顺序、单把刀与不做清边说明；3D 显示本序真实零件网格与刀路，可点「端面视角」看截面形状；播放/拖动进度条时 G 代码自动高亮跟随。截图见 `logs/console-ui-autocam-s1-model.png`、`logs/console-ui-autocam-s1-endview.png`、`logs/console-ui-autocam-s2-model.png`、`logs/console-ui-autocam-s2-endview.png`。

---

## 4. FreeCAD worker 作业规格（`examples/freecad_*.json`）

```jsonc
{
  "model": {"path": "examples/aluminum_plate_6061.step"},   // STEP/IGES/BREP；相对路径相对 cnc-studio 根目录
  "action": "probe",                                         // 可选：只列 FaceN/法向/面积/包围盒，用于选手面
  "tools": [{
    "tool_number": 1, "name": "D10 铝用3刃立铣刀", "type": "end_mill",
    "diameter": 10, "flutes": 3, "flute_length": 20, "stickout": 30,
    "rpm": 9000, "feed_xy": 1200, "feed_z": 250
  }],
  "operations": [{
    "id": "fc_profile", "type": "profile",                   // profile | adaptive | pocket | face
    "label": "FreeCAD 外轮廓", "feature_name": "外轮廓",
    "tool_number": 1,
    "base": {"mode": "auto_top_face"},                       // 或 {"faces": ["Face45"]}；也可 [] 自动取最高水平面
    "side": "outside",                                       // Outside / Inside（profile/adaptive）
    "direction": "climb",                                    // 仅写入 IR 标签
    "fc_direction": "CCW",                                   // FreeCAD Profile 的 CW/CCW（决定顺逆铣）
    "depth": 20.0, "step_down": 4.0, "stock_to_leave": 0.3,
    "feed_xy": 1200, "feed_z": 250, "safe_z": 25.0
  }],
  "post": "fanuc"                                            // 可选：FreeCAD 自带后处理交叉校验（返回在 meta/gcode_by_post）
}
```

要点：

- **probe 模式**：`{"action":"probe","model":{"path":"..."}}` 返回 `meta.probe = {faces:[{name,area,normal,bbox,surface}], top_face, bbox}`。STEP 的 Face 编号顺序与建模器/导出器有关，**换零件后请重新 probe**（`examples/freecad_adaptive_pocket_6061.json` 中的 `Face45` 只适用于本样例 STEP）。
- **Auto 选面**：目前只做「法向 +Z、面积最大、处于最高 Z 的平面」这一条启发式（样例选中 `Face3`）；复杂零件请显式传 `base.faces`。
- **FreeCAD Pocket / MillFace 的 `StepOver` 是刀具直径百分比**（整数 1–100）；worker 会把规格里的 `step_over`（mm）按刀具直径自动换算成百分比。Profile 的 `OffsetExtra`、Pocket 的 `ExtraOffset`、Adaptive 的 `StockToLeave` 分别对应留量，worker 已做映射。
- **Adaptive** 的 `step_over_percent` 是切削宽度相对刀具直径的百分比（10 = 10%D，高效铣铝常用 5–10%）；`tolerance` 越小越密（样例 0.1 → 约 1 万段刀路）。
- 外部 FreeCAD 路径不包含钻孔/攻丝固定循环；孔的定心/钻孔/铰/攻丝交给 AICNC 原生引擎（hybrid）或后续扩展。
- worker 会把 FreeCAD `Path` 的进给从内部 mm/s 乘 60 转成 mm/min；工具控制器的 `HorizFeed/VertFeed` 也按 mm/s 写入，交叉后处理 F 值正确（F1200/F250）。
- `CNC_KEEP_WORKERS=1` 可保留临时目录排错；`logs/freecad_*.log` 保存 worker stdout/stderr。

## 5. OpenCAMLib worker 作业规格（`examples/ocl_*.json`）

```jsonc
{
  "stl_path": "examples/curved_cover_6061.stl",
  "strategy": "parallel",                 // parallel | waterline | adaptive_waterline
  "cutter": {"type": "ball", "diameter": 6.0, "length": 30.0},   // ball | cyl | bull（bull 还需 corner_radius）
  "step_over": 0.8,                       // parallel 行距 mm
  "step_down": 0.5,                       // waterline 层距 mm
  "sampling": 0.25, "min_sampling": 0.02, // CL 点采样；adaptive 系列使用 min_sampling
  "adaptive_waterline": false,            // 或 strategy=adaptive_waterline
  "adaptive_drop": false,                 // parallel 可选 AdaptivePathDropCutter
  "z_top": 0.0, "z_bottom": -1.5,         // 可选：waterline 层范围；默认 STL Z 范围（也可在 bounds 指定）
  "bounds": {"x_min":0,"x_max":60,"y_min":0,"y_max":40,"z_min":-12,"z_max":0},  // 可选
  "safe_z": 15.0,
  "operation": {
    "id": "ocl_surface", "order": 50, "op_type": "surface",        // surface | waterline
    "label": "OCL 曲面平行精加工", "feature_name": "曲面顶面",
    "tool_number": 101, "tool_name": "D6 球头刀", "tool_diameter": 6.0,
    "rpm": 10000, "feed_xy": 1500, "feed_z": 250, "coolant_mode": "mql_mist"
  }
}
```

要点：

- **空跑坐标**：`parallel` 的 Z 值是刀尖 Z（OCL 的 CL 点即刀尖；平底刀贴平面、球头刀在斜面会自然抬高）；样例曲面顶面 Z∈[-1.5, 0]，实测切深 Z∈[-1.5, -0.0006]。
- **水线的边界**：OCL Waterline 是 push-cutter 等高环，只对**有斜度/曲面**的区域产生环；垂直侧壁（平面块体侧面）不会生成等高环，需要改用轮廓类工序（AICNC 原生/FreeCAD Profile）。样例曲面 Z∈[-1.5, 0]，层距 0.5 得到 3 圈（-0.5/-1.0/-1.5）；水线层范围可单独设 `z_top/z_bottom`。
- **性能**：样例 60×40 曲面、行距 0.8、采样 0.25 → 51 条扫描线、约 1.23 万 CL 点，生成约 1.24 万段刀路（G 代码约 1.25 万行）；采样 0.5/行距 1.0 可减少约 60%。
- **STL 读取**：worker 自己解析二进制/ASCII STL 并调用 `ocl.Triangle/STLSurf.addTriangle`，绕开了 OCL `STLReader` 在非 ASCII 路径下静默读 0 个三角形的问题（中文工作目录常见）。
- **需要修剪时的行为**：`step_over` 或 `step_down` ≤ 0、无 STL、无 opencamlib 等都会写出 `ok=false` 的结构化 JSON，并在 API 返回 422 详情，不会卡死。

## 6. Hybrid 合并规则

1. 先跑 AICNC 原生 `generate_operations_and_toolpaths` 得到原生 2.5D 工序/仿真段（特征来自 `plan_request.part.features`，与上游 `/api/plan` 完全一致）。
2. 外部引擎工序追加在后，工序 id 加前缀 `ext_`，`order` 顺延；`feature_name` 加 `[freecad]` / `[opencamlib]` 前缀。
3. **刀号冲突**：若外部 `tool_number` 未被原生使用 → 保留；与同直径（±0.01 mm）原生刀相同 → 视为同一把刀；与不同直径原生刀冲突 → 自动分配到下一个空闲刀号，并同步更新其 `ToolpathSegment`。
4. 合并后的 `operations` / `toolpath_segments` 统一进入 AICNC `generate_gcode_files`（按 `tool_change_mode` 分文件/换刀）和 `lint_gcode_and_plan`（刀柄/行程/G00/控制器语法/刀补成对检查）。
5. 每个外部/混合结果都会在 `safety_checks` 第一条写入 `ext_engine_provenance`，worker 警告以 `warn` 项透出。

### Neutral IR ↔ AICNC 类型映射

| 引擎 `op_type` | AICNC `OperationPlan.op_type` |
|---|---|
| `profile` | `contour_finish` |
| `adaptive` / `pocket` | `pocket_adaptive` |
| `face` | `face_mill` |
| `surface` | `surface_finish` |
| `waterline` | `surface_waterline` |
| `drill` | `peck_drill`（外部路径不生成固定循环；钻削由原生引擎处理） |

断点补全：若同工序相邻两段切削不连续（>0.003 mm），转换器自动插入「抬到安全 Z → 在安全 Z 平移到下一点」的 rapid 段，让 AICNC 后处理器按安全轴序输出，并避免 linter 误报断点。

---

## 7. 许可与合规

- **AICNC Studio**：MIT（`third_party/aicnc-studio/LICENSE`）。本工程仅新增 `backend/app/main_integrated.py`，未改动上游源码。
- **FreeCAD**：LGPL-2.1-or-later。本工程不修改 FreeCAD，也不把 FreeCAD 源码复制进 AICNC；FreeCAD 仅以独立 `FreeCADCmd` 进程运行（`integration/workers/freecad_worker.py` 是调用其公开 Python API 的原创适配器）。若对外分发 FreeCAD 便携包，请附 LGPL 许可与对应源码获取方式；修改 FreeCAD 本身需公开修改部分。
- **OpenCAMLib**：LGPL-2.1-or-later。同样以独立 Python 进程运行，不静态/动态链接进 AICNC 后端；对外分发时附许可与源码获取方式即可。
- **本工程原创代码**（`integration/`、`examples/`、`scripts/`）：可按你的项目需要授权；本仓库未额外声明许可，默认仅供本项目使用。
- 详见 `THIRD_PARTY_NOTICES.md`。

## 8. 当前限制与下一步

已经做到：

- 三个引擎都能从规格输入生成刀路，统一汇入 AICNC 后处理、仿真段与安检，输出 `PlanResponse`；
- OCL：平行行切 + 水线（含自适应水线）；FreeCAD：Profile/Adaptive/Pocket/MillFace；hybrid 合并与刀号重映射；
- 隔离进程、错误结构化返回、日志落盘、49 项集成测试、可复现样例（STEP/STL/JSON/DXF）；
- 免构建网页终端 `/console`：引擎状态、8 个示例、运行方式切换、JSON 编辑、模型上传与 STEP probe、刀路 Canvas 预览、G 代码查看/复制/下载、安检列表、终端日志；已用 headless Chrome 实测通过。
- 三维刀路预览：three.js r149 本地 vendored 的交互式 3D 视图（旋转/平移/缩放/复位）、按深度着色的切削路径、可显隐 G00、毛坯参考框/网格/坐标轴、圆弧离散、刀具标杆走刀回放（播放/暂停/倍速/进度条/坐标）；保留二维俯视切换；已用 headless Chrome + CDP 实测 OCL 与 FreeCAD 结果。
- **型材多面加工工作流**：预设/自定义/DXF 截面 → 六种面（top/bottom/±Y/±X）自动旋转矩阵 + 装夹局部 WCS → 每序 2.5D CAM（face/slot/pocket/hole）→ AICNC 后处理与安检 → 每序独立 NC/作业单（含调转说明）→ 跨序体素材料去除仿真 → 3D 显示剩余毛坯体素 + 本序刀路；网页终端提供装夹序页签、调转说明横幅、DXF 上传；已用 headless Chrome 实测 3 序切换与 DXF 上传。

限制（按优先级）：

1. **网页终端与上游 AICNC 原生 React 前端是两套界面**：`/console` 已覆盖集成工作流（引擎选择/上传/探测/预览/下载），但原生前端仍只走 `/api/plan`，尚未把 `/console` 的能力并入原生前端的页面流；3D 实时仿真回放仍用上游原生前端（`/api/plan` 的结果）。
2. **自由曲面仅 OCL 精加工**：没有自动开粗/残料清角（AICNC 原生有 2.5D adaptive，但 3D 自由曲面开粗仍需扩展）；水线不处理垂直侧壁。
3. **FreeCAD 面选择靠 probe + 显式 Face 或 auto_top_face 启发式**，尚未实现 STEP B-Rep 自动特征识别（孔、型腔边界、岛屿）映射到 FreeCAD 面。
4. **Adaptive 刀路点密**（样例 40×30×8 型腔、10% 步距、tol 0.1 → ~1 万段）；后续可加共线合并/圆弧拟合与更合理的 tolerance 默认。
5. **外部引擎不做钻孔/攻丝固定循环**；这类工序继续用 AICNC 原生（hybrid），或后续给 FreeCAD Drilling/Tapping 扩展 worker。
6. **只覆盖三轴铣削**（符合当前范围）；车削/五轴不在本集成范围。
7. 所有外部刀路只经过几何/安检/G 代码交叉校验，**未在真机上试切**；上机前必须按样例先单段/低倍率验证与首件检验。
8. **标准作业的三维预览是“刀路/路径可视化 + 刀具标杆回放”**；型材多面模式额外提供体素材料去除（展示每序加工后的剩余毛坯），但仍是**近似预览**（1.5 mm 左右分辨率、体素实例上限 26 万，非 B-rep 布尔运算；不做过切量/碰撞签核）。标准结果为估算毛坯参考框；回放时长固定按 14 s 基准做视觉缩放，不代表真实节拍。
9. **型材模块的 CAM 范围**：仅平底立铣刀 + face/slot/pocket/hole（矩形行切/圆孔清腔），不含啄钻、攻丝/螺纹铣、T 型槽刀、轮廓跟踪与 3D 曲面；内置型材为简化示意截面，真实截面需 DXF/自定义；每序仍必须物理调转并重新找正 G54，夹具/压板/软爪与 4 轴方案未纳入自动碰撞检查。

推荐下一步（按顺序）：

1. 把网页终端 `/console` 的能力并入 AICNC 原生前端（或在原生页面加入口跳转 `/console`），并补上 3D 实时仿真回放与外部 spec 自动生成（从 AICNC 特征/刀具生成 FreeCAD/OCL 作业规格）；
2. 用 probe 做「自动特征→FreeCAD 面/OCL 区域」映射；给 FreeCAD 增加 Drilling/Tapping；
3. 用你的真实 6061/7075 铝件 + 实际控制器（三菱 M70/M80、FANUC 0i、新代等）做 20 件回归集，标定转速进给/行距/留量默认值；
4. 优化自适应刀路的采样与输出（弧拟合/共线合并/压缩 G1 行数）。
5. 型材方向：用真实截面 DXF 标定；补 T 型槽刀/螺纹铣/啄钻、夹具与压板碰撞、可选 4 轴/A 轴角度头方案；把“特征表”也做成表单/自动识别以减少手改 JSON。
