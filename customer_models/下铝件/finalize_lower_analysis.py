import json
import os

from OCP.STEPControl import STEPControl_Reader
from OCP.IFSelect import IFSelect_RetDone
from OCP.TopExp import TopExp_Explorer
from OCP.TopAbs import TopAbs_SOLID
from OCP.Bnd import Bnd_Box
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepGProp import BRepGProp
from OCP.GProp import GProp_GProps

base = r"D:\deepseek工作区\cnc-studio\customer_models\下铝件"

def load(name):
    r = STEPControl_Reader(); assert r.ReadFile(os.path.join(base, name)) == IFSelect_RetDone
    r.TransferRoots(); return r.OneShape()

def props(sh):
    bb = Bnd_Box(); BRepBndLib.Add_s(sh, bb); cmin, cmax = bb.CornerMin(), bb.CornerMax()
    p = GProp_GProps(); BRepGProp.VolumeProperties_s(sh, p)
    return p.Mass(), [cmin.X(), cmin.Y(), cmin.Z(), cmax.X(), cmax.Y(), cmax.Z()]

def solids(sh):
    ex = TopExp_Explorer(sh, TopAbs_SOLID); out = []
    while ex.More():
        s = ex.Current(); v, b = props(s)
        if v > 0.01: out.append((s, v, b))
        ex.Next()
    return sorted(out, key=lambda t: -t[1])

stock = load("lower_stock.step"); part = load("lower_finished.step"); rem = load("lower_removed.step")
svol, sb = props(stock); pvol, pb = props(part); rvol, rb = props(rem)
rs = solids(rem)
print("stock", round(svol/1000,4), "part", round(pvol/1000,4), "removed", round(rvol/1000,4), "balance mm3", round(svol-pvol-rvol,3), "removed solids", len(rs))

items = []
for i, (s, v, b) in enumerate(rs):
    dx, dy, dz = b[3]-b[0], b[4]-b[1], b[5]-b[2]
    cx, cy, cz = (b[0]+b[3])/2, (b[1]+b[4])/2, (b[2]+b[5])/2
    if len(rs) >= 0 and abs(dx-14.0) < 0.3 and abs(dy-7.0) < 0.3 and 100 < v < 130:
        kind, label = "station_notch_and_hole", f"第{i+1}组工位：中臂缺口 + Ø8 侧孔"
    elif abs(dx-4.5) < 0.2 and abs(dy-4.5) < 0.2 and abs(dz-1.2) < 0.2:
        kind, label = "rounded_square_cap_window", "顶盖圆角方孔 4.5×4.5 R2.0（通）"
    elif abs(dx-4.4) < 0.4 and abs(dy-1.85) < 0.2 and abs(dz-1.7) < 0.2:
        kind, label = "cap_edge_notch", "顶盖右边缘小缺口（两端各一）"
    elif abs(dx-11.6) < 0.3 and abs(dy-14.7) < 0.3:
        kind = "end_cluster_left" if b[0] < 0 else "end_cluster_right"
        label = "左端复合端部切削（顶盖U形缺口+退让+脚部台阶+臂端）" if b[0] < 0 else "右端复合端部切削（顶盖端部退让+脚部台阶+臂端）"
    elif abs(dx-1.5) < 0.2 and abs(dy-1.5) < 0.2 and abs(dz-1.2) < 0.2:
        kind, label = "arm_tip_end_relief", "左勾臂端部 1.5×1.5×1.2 小缺口（两端各一）"
    elif abs(dx-0.3) < 0.1 and abs(dy-11.5) < 0.3:
        kind, label = "end_profile_edge_break", "端面轮廓 C0.3 倒角边（两端各一）"
    else:
        kind, label = "other", "其他"
    items.append({"index": i, "kind": kind, "label": label, "volume_mm3": round(v, 2),
                  "size_mm": [round(dx, 3), round(dy, 3), round(dz, 3)], "bbox": [round(x, 3) for x in b],
                  "center": [round(cx, 3), round(cy, 3), round(cz, 3)]})

st = [x for x in items if x["kind"] == "station_notch_and_hole"]
print("stations:", [(x["center"][0], x["volume_mm3"]) for x in sorted(st, key=lambda x: x["center"][0])])
for x in items:
    if x["kind"] not in ("station_notch_and_hole",):
        print(x["kind"], x["volume_mm3"], x["size_mm"], x["bbox"])

summary = {
    "part": "下铝件（AL6063-T5）",
    "raw_stock": {"file": "lower_stock.step", "size_mm": [round(sb[3]-sb[0],3), round(sb[4]-sb[1],3), round(sb[5]-sb[2],3)], "bbox": [round(x,3) for x in sb], "volume_cm3": round(svol/1000,4), "method": "exact B-rep cross-section at X=+40 (unmachined full profile) extruded along X across 806.99 mm"},
    "finished_part": {"file": "lower_finished.step", "size_mm": [round(pb[3]-pb[0],3), round(pb[4]-pb[1],3), round(pb[5]-pb[2],3)], "bbox": [round(x,3) for x in pb], "volume_cm3": round(pvol/1000,4), "source": "HE3537_aluminum_assembly.STEP (same as 905BF_3537_aluminum.STEP), solid 806.99×40.70×13.67, 251 faces"},
    "removed": {"file": "lower_removed.step", "volume_cm3": round(rvol/1000,4), "volume_mm3": round(rvol,2), "solid_count": len(items), "bbox": [round(x,3) for x in rb], "balance_check_mm3": round(svol-pvol-rvol,3)},
    "removed_items": items,
    "feature_summary": [
        {"feature": "F1 工位特征 ×9（中臂缺口 12mm + 两端 C1 尖角倒角 + 垂直壁 Ø8 通孔）", "qty": 9, "x_centers_mm": sorted([round(x["center"][0],1) for x in st]), "each_volume_mm3": 113.10, "detail": "Ø8 通孔轴线沿 Y，Z 中心 -2.5；Y -235.5..-234.2；中臂 Y -234.6..-228.5，Z -1.88..-1.07；缺口 X 向 12mm＋每侧1mm C1 尖角，总体素包围 14×7×8.84", "removed_volume_mm3": round(sum(x["volume_mm3"] for x in st),2), "primary_setup": "S2: +Y 侧朝上"},
        {"feature": "F2 顶盖圆角方孔 ×2", "qty": 2, "positions": [[-386.246, -248.049, "Z 2.92..4.13"], [386.246, -248.049, "Z 2.92..4.13"]], "size": "4.5×4.5 mm，四角 R2.0，通顶盖（厚约1.2mm）", "each_volume_mm3": 20.18, "primary_setup": "S1: 顶盖朝上"},
        {"feature": "F3 顶盖左端 U 形通槽（仅左端）", "qty": 1, "region": "X -403.5..-394.5，Y -233.3..-226.27，Z 2.42..4.13", "size": "宽约 7.03、深约 9.0，封闭端两角 R1，上缘 C0.5 倒角；端面切齐含 X -403.5..-402.5、Y -226.27..-220 的 1mm 退让", "primary_setup": "S1: 顶盖朝上"},
        {"feature": "F4 顶盖边缘小缺口 ×2", "qty": 2, "positions": "X ±392.2 附近（388.99..393.40），Y -221.85..-220.0，Z 2.42..4.13", "size": "约 4.41×1.85 mm 全厚度缺口，R0.5 圆角/倒角", "each_volume_mm3": 10.48, "primary_setup": "S1: 顶盖朝上"},
        {"feature": "F5 底脚端部台阶/让位 ×2", "qty": 2, "region": "两端端面向内约 11.6mm（至 X=±391.9），Y -234.7..-224.0，加工面 Z=-9.05", "detail": "去掉底脚上表面层及上翻唇边（原上表面约 Z=-8.49、唇边至 Z=-7.38），留下约 0.45~0.5mm 厚底脚；每端位于 E1/E2 端部复合去除体内", "primary_setup": "S2: +Y 侧朝上（局部需 Ø1.5 长刃刀或更优工艺）"},
        {"feature": "F6 中臂端部修短 ×2", "qty": 2, "region": "两端端面向内约 5.88mm（至 X=±397.62），臂截面区域 Y -234.6..-228.5，Z -1.88..-1.07", "detail": "臂端切平，外端尖角 C1；包含在 E1/E2 端部复合去除体中", "primary_setup": "S2: +Y 侧朝上"},
        {"feature": "F7 顶盖极端退让 ×2", "qty": 2, "region": "X 两端端面起约 1mm（到 ±402.5），Y -234.7..-220，Z 2.42..4.13", "detail": "顶盖右半区端部切掉约 1mm，端面含倒角；左端与 U 形槽相连，右端单独", "primary_setup": "S1: 顶盖朝上"},
        {"feature": "F8 小倒角/端部去边 ×4", "qty": 4, "detail": "端面轮廓 C0.3 倒角边 ×2（约 1.06 mm³/个，Y -235.5..-224，Z -9.55..2.93）；左勾臂端部 1.5×1.5×1.2 缺口 ×2（约 0.58 mm³/个，Y -260.7..-259.2，Z -0.08..1.13）", "primary_setup": "去毛刺/倒角（部分可在 S1/S2 一并做）"},
        {"feature": "E1/E2 端部复合去除体 ×2", "qty": 2, "detail": "左端 216.69 mm³（含 F3 U 形槽 + F5/F6/F7 左端）；右端 140.38 mm³（含 F5/F6/F7 右端，无 U 形槽），合计 357.07 mm³；这是布尔差集给出的两个连通体，不是单一工序"},
    ],
    "suggested_setups": [
        {"id": "S1", "orientation": "顶盖朝上（模型 +Z → 机床 +Z，无需调转）", "features": ["F2", "F3", "F4", "F7", "F8 部分"], "tools": ["T1 Ø2 三刃铝用立铣刀（圆角方孔、U 槽，拐角 R1/R2 满足）", "T2 Ø1 立铣刀（顶盖边缘小缺口 R0.5）", "T3 倒角刀/小球头（C0.5 倒角，可选）"], "notes": "顶盖上方无遮挡；每序 G54 重新对刀；薄壁顶盖注意夹持与进给。"},
        {"id": "S2", "orientation": "+Y 侧朝上（绕 X 轴翻转：模型 +Y → 机床 +Z；用现有 extrusion 的 side_pos_y 旋转）", "features": ["F1 ×9", "F5 ×2", "F6 ×2"], "tools": ["T1 Ø2 立铣刀（先开中臂缺口与臂端，清出钻头通道）", "T4 Ø8 钻头/Ø6 螺旋铣（9× 侧孔；孔深约 1.3mm 穿壁）", "T5 Ø1.5 长刃立铣刀（底脚端部台阶，局部深约 11~14mm，需长悬伸/低进给——需按实际刀具库确认）"], "notes": "必须先开臂缺口再钻 Ø8，否则钻头/刀具会碰到中臂；Ø8 孔中心在局部 Y=6.625（按模型 Z=-2.5），孔深到局部 Z≈-15.5；顶盖在局部上方会限制刀柄，需足够悬伸（≥20mm）并校核刀柄/夹头间隙。"},
        {"id": "S3", "orientation": "去毛刺/倒角（按需，可手工或小倒角刀）", "features": ["F8 其余端面边"], "tools": ["倒角刀/锉刀"], "notes": "C0.3/C1 小边如无特殊要求可钳工去毛刺；若要机加工需增加夹持或合并到 S1/S2。"},
    ],
    "notes": [
        "毛坯按你确认：截面直挤出、长度 806.99 mm，未留夹持余量；实际夹持如需加长料，请在生成 NC 时额外说明。",
        "软钎/6063-T5 薄壁型材：默认应采用小切深、高转速、充分冷却（MQL/雾化或油雾）、避免薄壁颤振；实际转速/进给需按刀具与机床标定。",
        "尺寸/特征来自同目录 HE3537 铝型材装配 STEP（12/09）与 11/28 下铝件 DWG，二者总长与截面尺寸一致；如该 3D 不是最终版请发单独下铝件 STEP。",
        "当前是自动特征识别/工艺规划结果；尚未生成最终 NC。需要你的可用刀具清单（直径/刃长/悬伸）、机床/控制器型号、夹持方式（如何夹 807mm 长型材、夹具高度）后才能输出可上机程序。"
    ],
}
json.dump(summary, open(os.path.join(base, "diff_summary.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
# Update model_analysis.json
ma = json.load(open(os.path.join(base, "model_analysis.json"), encoding="utf-8"))
ma["stock_model"] = summary["raw_stock"]
ma["finished_part_3d"] = summary["finished_part"]
ma["removed_estimate"] = summary["removed"]
ma["feature_recognition"] = summary["feature_summary"]
ma["suggested_setups"] = summary["suggested_setups"]
ma["status"] = "confirmed blank length 806.99; exact raw stock built from exact B-rep section; boolean diff and removed-volume feature analysis completed; NC generation pending tool/machine/clamping inputs"
ma["confirmed_by_user"] = "blank length 806.99 mm (straight extrusion, full cross-section, no extra clamp allowance)"
json.dump(ma, open(os.path.join(base, "model_analysis.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("saved diff_summary.json + updated model_analysis.json")
