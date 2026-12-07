# Dashboard 机型模型来源

这些 GLB 使用厂商公开的 URDF 关节位置和外观网格，经过减面、合并材质和坐标转换。WebP 来自同一 GLB 和相机视角。模型展示参考姿态，实时链路状态由网关快照提供。

| 机型 | 上游模型 | 许可 |
| --- | --- | --- |
| Go2 | [Unitree go2_description](https://github.com/unitreerobotics/unitree_ros/tree/157ff950351e5f535e03c5d85a16b7d594b3dbcc/robots/go2_description) | [BSD-3-Clause](LICENSE-Unitree.txt) |
| G1-D | [Unitree g1_d_description](https://github.com/unitreerobotics/unitree_ros/tree/157ff950351e5f535e03c5d85a16b7d594b3dbcc/robots/g1_d_description) | [BSD-3-Clause](LICENSE-Unitree.txt) |
| PiPER | [AgileX piper_description](https://github.com/agilexrobotics/piper_ros/tree/ac41fcbcdda598f01b51cf6175ed9a24d0dacadc/src/piper_description) | [MIT](LICENSE-PiPER.txt) |
| RANGER MINI V3 | [AgileX ranger_mini_v3](https://github.com/agilexrobotics/ugv_gazebo_sim/tree/27633a956c845903ee630538afeb17fe70afdd84/ranger_mini/ranger_mini_v3) | [厂商包 BSD 声明](RANGER-package.xml) |

G1-D 上游描述引用的左右深度相机 STL 在该版本中缺失，展示模型省略这两个外壳。
