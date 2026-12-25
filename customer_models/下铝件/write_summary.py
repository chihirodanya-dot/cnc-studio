import json, os
base=r"D:\deepseek工作区\cnc-studio\customer_models\下铝件"
prof=json.load(open(os.path.join(base,"lower_profile.json"),encoding="utf-8"))
pts=prof["polygons"][0]["outer"]
xs=[p[0] for p in pts]; ys=[p[1] for p in pts]
length=806.9923
area=prof["area_mm2"]
raw_vol=area*length/1000.0
finished_vol=68.5482
summary={
 "drawing":"下铝件.DWG",
 "drawing_format":"AutoCAD DWG AC1032 (SolidWorks drawing export), converted to 下铝件.dxf with LibreDWG 0.15",
 "title_block":{"part_name":"下铝件","material":"AL6063-T5","date":"2026.11.28","company":"青岛恒青智能科技有限公司"},
 "drawing_views":{"overall_length_mm":806.99,"cross_section_envelope_mm":[40.70,13.67],"cross_section_drawing_scale":"4:1 (geometry 54.68 x 162.8 drawing units -> 13.67 x 40.70 mm)","length_view_scale":"1:1 (806.99 drawing units)","annotated_dimensions":["806.99 (length)","40.70 (section height)","13.67 (section depth)"],"machined_features_visible":["9 repeat window cutouts along the length (hatched A-A windows)","end holes/slots near both ends","end notches/steps","thin-wall extrusion cross-section with hook, channels, ribs"]},
 "matched_3d_assembly":{"file":"HE3537_aluminum_assembly.STEP","source":"same WeChat folder 2026-12, HE3537铝型材装配20261209.STEP","solids":4,"matched_solid":"solid with size 806.99 x 40.70 x 13.67 mm, 251 faces, volume 68.548 cm3 = finished 下铝件","other_solids":"806.99 x 25.47 x 15.50 (163 faces, matching 上铝件); 2 x 471.03 x 19.13 x 16.70 (121 faces each, matching left/right)"},
 "extracted_finished_model":{"file":"lower_finished.step","size_mm":[806.99,40.70,13.67],"volume_cm3":finished_vol,"faces":251,"bbox_mm":[-403.496164559,-260.699378985,-9.545,403.496164559,-219.999330617,4.125]},
 "reconstructed_raw_profile":{"file":"lower_profile.json","method":"union of projected mesh triangles of the finished solid along the extrusion axis X (silhouette / union of all X cross-sections)","area_mm2":area,"point_count":len(pts),"bbox_local_mm":[round(max(xs)-min(xs),3),round(max(ys)-min(ys),3)],"holes":0,"cross_check":"area 86.73 mm2 matches union of the drawing A-A section linework faces 86.71 mm2"},
 "estimates":{"raw_stock_volume_cm3":round(raw_vol,3),"finished_volume_cm3":finished_vol,"removed_volume_cm3":round(raw_vol-finished_vol,3),"note":"raw stock = straight extrusion of A-A profile x 806.99 mm (assumed, to be confirmed); exact B-rep difference/feature recognition still to be done"},
 "status":"DWG parsed; finished solid extracted from matching 3D assembly; raw extrusion profile reconstructed; B-rep boolean diff not yet validated"
}
json.dump(summary,open(os.path.join(base,"model_analysis.json"),"w",encoding="utf-8"),ensure_ascii=False,indent=1)
print("raw area",area,"bbox local",summary["reconstructed_raw_profile"]["bbox_local_mm"],"raw vol",round(raw_vol,3),"removed est",round(raw_vol-finished_vol,3))
