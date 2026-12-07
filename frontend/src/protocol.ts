export interface Frame {
  robot_id?: string | null;
  sensor_id: string;
  frame_id: string;
  seq: number;
  simulated: boolean;
  fps: number;
  age_ms: number;
}
export interface Camera {
  id: string;
  robot_id?: string | null;
  label: string;
  primary: boolean;
  frame: Frame | null;
  legacy?: boolean;
}
export interface Robot {
  id: string;
  model: string;
  name: string;
  category: string;
  transport: string;
  hardware_state?:
    | "matched"
    | "absent"
    | "ambiguous"
    | "mismatch"
    | "probe_error"
    | "unknown";
  stop_simulated?: boolean;
  stop?: {
    state: string;
    request_id: string;
    source: string;
    frame_id?: string;
    updated_ms: number;
    detail: string;
  } | null;
  interlock?: {
    phase: string;
    request_id: string | null;
    position_hold?: boolean;
  };
  interlock_scope?: string;
  motion_capabilities?: {
    position_hold?: boolean;
    takeover?: boolean;
    recheck?: boolean;
    linear_limit_mm_s?: number;
  };
  chassis_feedback?: {
    status: "unconfigured" | "offline" | "unavailable" | "online";
    control_mode?: number;
    vehicle_state?: number;
    battery_v?: number;
    error_code?: number;
    linear_m_s?: number;
    lateral_m_s?: number;
    angular_rad_s?: number;
    steering_rad?: number;
  };
  motion_feedback?: {
    can_state?: string;
    control_mode?: number;
    teach_status?: number;
    arm_status?: number;
    armed?: boolean;
    awaiting_neutral?: boolean;
    holding?: boolean;
    hold_confirmed?: boolean;
    route_ready?: boolean;
    hold_reference_known?: boolean;
    linear_limit_prepared?: boolean;
    linear_limit_restore_pending?: boolean;
  } | null;
  decision?: {
    level: string;
    engine: string;
    reason: string;
    frame_id: string;
    ts_ms: number;
    input_rx_ms: number;
  } | null;
}
export interface Snapshot {
  user?: import("./Account").User;
  view_only?: boolean;
  public_demo?: boolean;
  history?: Record<string, Snapshot["events"] | null>;
  demo: boolean;
  ts_ms: number;
  robots: Robot[];
  model_previews?: Robot[];
  frame: Frame | null;
  cameras?: Camera[];
  links: {
    control: boolean;
    perception: boolean;
    heartbeat_age_ms: number | null;
    last_sent_frame?: string | null;
  };
  events: {
    id: number;
    ts_ms: number;
    level: string;
    robot_id?: string;
    text: string;
    request_id?: string;
  }[];
}
