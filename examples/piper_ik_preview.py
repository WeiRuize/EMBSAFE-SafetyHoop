"""Plan a PiPER base +X translation with robotics_1's solver. No CAN writes."""

import argparse
import json
import socket
import struct
import sys
import time
from pathlib import Path

import numpy as np
from scipy.spatial.transform import Rotation


def read_feedback(interface):
    ids = range(0x2A1, 0x2A8)
    samples = {}
    with socket.socket(socket.PF_CAN, socket.SOCK_RAW, socket.CAN_RAW) as bus:
        bus.setsockopt(socket.SOL_CAN_RAW, socket.CAN_RAW_FILTER,
                       b"".join(struct.pack("=II", i, socket.CAN_EFF_FLAG | socket.CAN_RTR_FLAG | socket.CAN_SFF_MASK)
                                for i in ids))
        bus.bind((interface,))
        bus.settimeout(1)
        until = time.monotonic() + 2
        while time.monotonic() < until:
            frame_id, size, data = struct.unpack("=IB3x8s", bus.recv(16))
            if size != 8 or frame_id not in ids:
                continue
            now = time.monotonic()
            samples[frame_id] = (now, data)
            if len(samples) == 7 and now - min(t for t, _ in samples.values()) < .05:
                values = [v for i in range(0x2A2, 0x2A8)
                          for v in struct.unpack(">ii", samples[i][1])]
                return np.array(values[6:]) / 1000, np.array(values[:6]) / 1000
    raise RuntimeError("未收到同一 50 ms 窗口的完整六轴与位姿反馈")


def tool_pose(ik, joints, link):
    xyz = ik.forward_xyz(joints, link)
    rotation = ik.robot.get_T_world_frame(link)[:3, :3]
    return np.r_[xyz, Rotation.from_matrix(rotation).as_quat()]


def plan(ik, config, seed_deg, travel_mm, *, position_only=False, waypoints=None):
    from teleop.safety import SafetyLimiter

    link = config.end_effector_link
    limits = np.asarray(config.joint_limits_rad)
    joints = np.deg2rad(seed_deg)
    limiter = SafetyLimiter(np.asarray(config.workspace_min), np.asarray(config.workspace_max),
                            travel_mm / 1000, config.max_cartesian_step, config.max_cartesian_speed,
                            limits, config.max_joint_step_rad)
    if not limiter.contains_joints(joints):
        raise ValueError("起始六轴角度超出模型限位")
    if position_only:
        ik.anchor_wrist_roll(joints)
    origin = tool_pose(ik, joints, link)
    pose = origin.copy()
    target = origin.copy()
    max_rotation = 0.0
    step = min(config.max_cartesian_step, min(.010, config.max_cartesian_speed) / config.control_hz)
    # The EEF service clamps each joint around its measured seed before FK verification.
    for cycle in range(1, int(4 * travel_mm / (1000 * step)) + 120):
        target[0] = min(origin[0] + travel_mm / 1000, pose[0] + step)
        candidate = limiter.limit_joints(ik.solve(joints, target[:3] if position_only else target), joints)
        predicted = tool_pose(ik, candidate, link)
        rotation_error = (Rotation.from_quat(origin[3:]).inv() * Rotation.from_quat(predicted[3:])).magnitude()
        if (not limiter.contains_joints(candidate) or not limiter.contains_xyz(predicted[:3])
                or np.max(np.abs(predicted[1:3] - origin[1:3])) > .0015
                or np.linalg.norm(predicted[:3] - target[:3]) > .002 or (not position_only and rotation_error > .03)):
            reason = "预测位姿超出轨迹容差"
            break
        if np.max(np.abs(candidate - joints)) < 1e-8:
            reason = "连续关节解停止推进"
            for index, (joint, (lower, upper)) in enumerate(zip(joints, limits), 1):
                if min(abs(joint - lower), abs(joint - upper)) < 1e-5:
                    reason += f"，J{index} 已到模型限位 {np.rad2deg(joint):.3f}°"
            break
        joints, pose = candidate, predicted
        if waypoints is not None:
            waypoints.append([np.rint(np.rad2deg(joints) * 1000).astype(int).tolist(),
                              np.rint(pose[:3] * 1e6).astype(int).tolist()])
        max_rotation = max(max_rotation, rotation_error)
        if abs((pose[0] - origin[0]) * 1000 - travel_mm) <= .1:
            reason = "到达规划终点"
            break
    else:
        reason = "在规划周期内未到达终点"
    return {"reached": reason == "到达规划终点", "reason": reason, "cycles": cycle,
            "orientation": "position_only" if position_only else "fixed",
            "max_orientation_change_deg": round(float(np.rad2deg(max_rotation)), 3),
            "travel_mm": travel_mm, "planned_delta_mm": ((pose[:3] - origin[:3]) * 1000).round(3).tolist(),
            "start_xyz_mm": (origin[:3] * 1000).round(3).tolist(),
            "last_joints_deg": np.rad2deg(joints).round(3).tolist()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--solver-root", type=Path, required=True)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--can-interface")
    source.add_argument("--seed-deg", nargs=6, type=float)
    parser.add_argument("--travel-mm", type=int, choices=range(1, 301), metavar="1..300", default=200)
    parser.add_argument("--position-only", action="store_true", help="只约束末端位置，允许工具朝向变化（只读预演）")
    parser.add_argument("--waypoints", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    root = args.solver_root.resolve()
    sys.path.insert(0, str(root))
    from teleop.config import load_config
    from teleop.ik_solver import PlacoFullPoseIK, PlacoPositionIK

    config = load_config(root / "config/piper_robodriver_fullpose_responsive_v1_5mm_3deg.toml")
    solver = PlacoPositionIK if args.position_only else PlacoFullPoseIK
    ik = solver(str(root / "third_party/piper_ros/src/piper_description/urdf/piper_description.urdf"), config)
    try:
        seed = args.seed_deg
        comparison = {}
        if args.can_interface:
            seed, measured = read_feedback(args.can_interface)
            model = tool_pose(ik, np.deg2rad(seed), config.end_effector_link)
            xyz_error = np.linalg.norm(1000 * model[:3] - measured[:3])
            angle_error = (Rotation.from_euler("xyz", measured[3:], degrees=True).inv()
                           * Rotation.from_quat(model[3:])).magnitude()
            comparison = {"start_fk_error_mm": round(float(xyz_error), 3),
                          "start_fk_error_deg": round(float(np.rad2deg(angle_error)), 3)}
            if xyz_error > 2 or angle_error > .03:
                raise ValueError(f"CAN 与模型起姿不一致：位置差 {xyz_error:.2f} mm，姿态差 {np.rad2deg(angle_error):.2f}°")
        points = [] if args.waypoints else None
        report = plan(ik, config, seed, args.travel_mm, position_only=args.position_only, waypoints=points)
        if args.waypoints and report["reached"]:
            report["waypoints"] = points
        print(json.dumps({"source": args.can_interface or "offline", "seed_deg": list(seed),
                          **comparison, **report}, ensure_ascii=False))
        return 0 if report["reached"] else 2
    finally:
        ik.close()


if __name__ == "__main__":
    sys.exit(main())
