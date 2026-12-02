# 硬件适配层（`desktop_arm/adapters/`）

本目录预留给真实相机与真实机械臂的硬件适配器实现。当前实体放行门禁为 `CLOSED`，仓库内尚未接入串口或真机驱动。

## 必须遵循的契约

新适配器须实现 [contracts.py](../../src/yolo_conveyor/bearing_replay/contracts.py) 中定义的同步有界接口，不在 `src/yolo_conveyor/bearing_replay/station.py` 中混入串口或 PWM 细节：

- **`FrameSource.acquire(count, *, timeout_s)`**：返回带采集端原始编号与单调时间戳（`SourceStamp`）的 `FramePacket`，严禁把旧缓存帧重新编号冒充新鲜帧。
- **`ArmAdapter.execute(command)`**：
  - 所有底层 I/O 必须受 `command.timeout_s` 有界约束，禁止无限阻塞。
  - 按 `(job_id, command_id)` 做幂等去重（含超时记录），冲突 ID 必须直接拒绝而不触发运动。
  - 只有物理动作、放回与退离观察区全部完成后才可返回 `status="COMPLETED"` 且 `parked=True`，并附带退让采集水印 `retreat: SourceStamp`；`ACK` 仅表示收到指令，不能触发放行或复检。
  - 超时或未知结局时禁止内部自动重试，必须锁存当前事件并等待人工检查复位。
