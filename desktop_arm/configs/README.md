# 零件配方与工位标定目录（`desktop_arm/configs/`）

本目录预留用于存放课程工位的零件配方（Recipe）与实测标定配置，例如：

- 零件类别与目标合格面（遵循 [LABEL_CONTRACT_V2.md](../../docs/data/LABEL_CONTRACT_V2.md) 的 `<part_id>_front` / `<part_id>_back` 约定）；
- 姿态语义（如普通圆件 `NOT_APPLICABLE` 不测平面角，仅在工艺明确要求时启用 `FEATURE_ANGLE` / 转向角）；
- 固定顶视相机的允许夹取中心区域（`center_box`）、图像坐标到工位坐标标定参数、实拍校验后的置信度/相似度阈值；
- 与当前实体机械臂配套的实测舵机行程限位与取放高度参数（参考 [printed_arm_demo_v1.md](../../docs/design-docs/printed_arm_demo_v1.md)）。
