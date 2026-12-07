# Go2 机身相机

Go2 的机身前置广角 RGB 画面由原厂 SDK `VideoClient.GetImageSample()` 提供。这个 API 固定返回一路前置图像。设备另外装有相机且已有独立图像输出时，可将经现场核对的源加入 `cameras`。 [宇树前置相机示例](https://github.com/unitreerobotics/unitree_sdk2_python/blob/master/example/go2/front_camera/camera_opencv.py) · [Go2 硬件规格](https://www.unitree.com/go2/)

在已有的 Go2 网关配置中，将单路 `camera` 字段替换为以下两项，沿用原来的 `robot`、`hoop` 和联锁设置。网关使用 `robot.interface` 和 `robot.domain` 连接 Go2 DDS。感知塔按原有线直连布线使用 `eth1`，以现场确认链路为准。

```json
{
  "cameras": [
    {"id": "GO2-FRONT", "label": "Go2 机身前置相机", "kind": "go2"}
  ],
  "camera_primary": "GO2-FRONT"
}
```

使用独立 GO2 SDK 客户端读取机身相机，感知塔上的 ROS 图像发布和运动服务可继续运行。读取超时时，Dashboard 将该相机显示为离线。

在只监测配置下核对安全箍的输入。在已有的三帧只读验证命令中加入 `--sensor-id GO2-FRONT`，收到来源 ID 不符的帧会报错。Dashboard 应同时显示 `GO2-FRONT` 的实时图像。 [只读验证命令](../DEPLOYMENT.md#go2-感知塔只读联调)
