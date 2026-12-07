import { Algorithms } from "./Algorithms";
import { Account } from "./Account";
import { Select } from "./Select";
import { useText, LanguageProvider, LanguageSwitch } from "./language";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { Cameras } from "./Cameras";
import { Controls } from "./Controls";
import { Icon } from "./Icon";
import { useGateway } from "./gateway";
import { deviceStatus, time, type DeviceStatus } from "./status";
import type { Robot, Snapshot } from "./protocol";

function Topology({
  s,
  robot,
  connected,
}: {
  s: DeviceStatus;
  robot: Robot;
  connected: boolean;
}) {
  const t = useText();
  const panel = useRef<HTMLDivElement>(null);
  useEffect(() => {
    let cancelled = false;
    let dispose: (() => void) | undefined;
    const renderer = "/topology.js";
    import(renderer)
      .then((module) => {
        if (!cancelled && panel.current) dispose = module.mount(panel.current);
      })
      .catch(() => {
        /* The CSS topology remains visible without WebGL. */
      });
    return () => {
      cancelled = true;
      dispose?.();
    };
  }, []);
  const modes = s.topologyModes;
  return (
    <div
      className="topology"
      id="topology"
      ref={panel}
      aria-label={t("实时链路拓扑")}
      data-model={robot.model}
      data-camera={modes.camera}
      data-control={modes.control}
      data-robot={modes.robot}
    >
      <div className="topology-title">
        <Icon name="network" />
        <strong>{t("控制链路拓扑")}</strong>
      </div>
      <div className="topology-stage" aria-hidden="true">
        <div className="flow-stations">
          <span className="station sensor">
            <Icon name="camera" />
          </span>
          <span className="station compute">
            <Icon name="shield" />
          </span>
          <div className="model-stage">
            <img
              className="model-poster"
              src={"/models/" + robot.model + ".webp"}
              alt=""
            />
          </div>
        </div>
      </div>
      <div className="topology-labels">
        <div>
          <strong>{t("感知通道")}</strong>
          <small>
            {modes.camera === "live"
              ? t("帧传输中")
              : s.camera
                ? t("帧已采集")
                : t("无新鲜帧")}
          </small>
        </div>
        <div>
          <strong>{t("安全箍")}</strong>
          <small>
            {s.control
              ? ["stop", "warn"].includes(s.verdict)
                ? t(s.title)
                : t("控制在线")
              : t("控制离线")}
          </small>
        </div>
        <div>
          <strong>{robot.name}</strong>
          <small>{connected ? t(s.stopText) : t("状态未知")}</small>
        </div>
      </div>
    </div>
  );
}

function Decision({
  robot,
  s,
  connected,
  children,
  links,
}: {
  robot: Robot;
  s: DeviceStatus;
  connected: boolean;
  children: ReactNode;
  links: Snapshot["links"];
}) {
  const t = useText();
  const { decision, stop, chassis_feedback: chassis } = robot;
  const [detailsOpen, setDetailsOpen] = useState(
    () => window.matchMedia("(min-width: 1051px)").matches,
  );
  return (
    <section className="panel decision-panel" aria-labelledby="decision-title">
      <div className="panel-head">
        <div className="panel-title">
          <Icon name="pulse" />
          <div>
            <h2 id="decision-title">{t("安全控制")}</h2>
            <p>
              {robot.name} · {t(robot.category)}
            </p>
          </div>
        </div>
      </div>
      <div className="decision-content">
        {children}
        <div className={"verdict " + s.tone}>
          <Icon name="shield" />
          <div>
            <strong id="verdict-title">{t(s.title)}</strong>
            <p id="verdict-detail">
              {s.decisionFresh
                ? t(decision?.reason)
                : decision
                  ? t("等待新鲜输入及判定结果。")
                  : t("收到结果后显示判定依据。")}
            </p>
          </div>
        </div>
        <div className="stop-readout">
          <div>
            <Icon name="stop" />
            <strong>{t("停机执行")}</strong>
            <span className="receipt-state">
              {connected ? t(s.stopText) : t("连接中断")}
            </span>
          </div>
          <p>{t(stop?.detail ?? "等待停机请求")}</p>
          <p id="interlock-state">
            {connected ? t(s.lockLabel) : t("联锁状态连接中断")}
          </p>
          {stop && (
            <small id="request-id" title={stop.request_id}>
              {stop.source === "dashboard"
                ? t("控制台")
                : stop.source.replace("hoop:", t("安全箍 "))}
              {" · " + time(stop.updated_ms)}
              {stop.frame_id && t(" · 帧 #") + stop.frame_id.split(":").at(-1)}
            </small>
          )}
        </div>
        {chassis && (
          <div className="stop-readout">
            <div>
              <Icon name="ranger-mini" />
              <strong>{t("底盘反馈")}</strong>
            </div>
            {chassis.status === "online" ? (
              <dl>
                <div>
                  <dt>{t("纵向 / 横向速度")}</dt>
                  <dd>
                    {chassis.linear_m_s} / {chassis.lateral_m_s} m/s
                  </dd>
                </div>
                <div>
                  <dt>{t("角速度 / 转向角")}</dt>
                  <dd>
                    {chassis.angular_rad_s} rad/s · {chassis.steering_rad} rad
                  </dd>
                </div>
                <div>
                  <dt>{t("电池 / 故障码")}</dt>
                  <dd>
                    {chassis.battery_v} V · 0x{chassis.error_code?.toString(16)}
                  </dd>
                </div>
                <div>
                  <dt>{t("控制模式 / 车辆状态码")}</dt>
                  <dd>
                    {chassis.control_mode} / {chassis.vehicle_state}
                  </dd>
                </div>
              </dl>
            ) : (
              <p>
                {chassis.status === "unconfigured"
                  ? t("等待登记 CAN 接口")
                  : chassis.status === "offline"
                    ? t("等待底盘反馈")
                    : t("反馈程序不可用")}
              </p>
            )}
          </div>
        )}
        <details
          className="decision-details"
          open={detailsOpen}
          onToggle={(event) => setDetailsOpen(event.currentTarget.open)}
        >
          <summary>{t("判定详情")}</summary>
          <dl>
            <div>
              <dt>{t("算法来源")}</dt>
              <dd>{decision?.engine ?? "—"}</dd>
            </div>
            <div>
              <dt>{t("关联输入帧")}</dt>
              <dd>
                {decision ? "#" + decision.frame_id.split(":").at(-1) : "—"}
              </dd>
            </div>
            <div>
              <dt>{t("结果接收时间")}</dt>
              <dd>{time(decision?.ts_ms)}</dd>
            </div>
          </dl>
        </details>
      </div>
      <div className="control-link">
        <Icon name="network" />
        <span>{t("安全箍链路")}</span>
        <strong id="link-state">
          {s.control
            ? links.perception
              ? t("双链路在线")
              : t("控制在线")
            : t("离线")}
        </strong>
        <span id="link-detail">
          {s.control && links.heartbeat_age_ms != null
            ? t("心跳 ") + links.heartbeat_age_ms + " ms"
            : t("等待心跳")}
        </span>
      </div>
    </section>
  );
}

function Events({ snapshot, robot }: { snapshot: Snapshot; robot: Robot }) {
  const t = useText();
  const [filter, setFilter] = useState("");
  const levels: Record<string, string> = {
    critical: "严重",
    warn: "警告",
    info: "信息",
  };
  const [historical, setHistorical] = useState(false);
  const history = snapshot.history?.[robot.model];
  const events = historical
    ? (history ?? [])
    : snapshot.events.filter(
        (e) => !snapshot.public_demo || !e.robot_id || e.robot_id === robot.id,
      );
  const rows = events.filter((e) => !filter || e.level === filter);
  return (
    <section className="panel event-panel" aria-labelledby="event-title">
      <div className="panel-head">
        <div className="panel-title">
          <Icon name="list" />
          <div>
            <h2 id="event-title">{t("运行日志")}</h2>
            <p>{t("链路变化、算法告警及停机回执")}</p>
          </div>
        </div>
        <div className="log-selectors">
          {snapshot.public_demo && (
            <Select
              label={t("日志来源")}
              value={historical ? "history" : "demo"}
              onChange={(value) => setHistorical(value === "history")}
              options={[
                { value: "demo", label: t("本机型模拟日志") },
                { value: "history", label: t("实机历史日志") },
              ]}
            />
          )}
          <Select
            id="event-filter"
            label={t("日志级别")}
            value={filter}
            onChange={setFilter}
            options={[
              { value: "", label: t("全部级别") },
              ...Object.entries(levels).map(([value, name]) => ({
                value,
                label: t(name),
              })),
            ]}
          />
        </div>
      </div>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              {[t("时间"), t("级别"), t("设备"), t("事件")].map((s) => (
                <th key={s}>{s}</th>
              ))}
            </tr>
          </thead>
          <tbody id="events">
            {rows.map((e) => (
              <tr key={e.id}>
                <td>{time(e.ts_ms)}</td>
                <td>
                  <span
                    className={
                      "pill " + (e.level === "info" ? "neutral" : e.level)
                    }
                  >
                    {t(levels[e.level] ?? e.level)}
                  </span>
                </td>
                <td>
                  {snapshot.robots.find((r) => r.id === e.robot_id)?.name ??
                    e.robot_id ??
                    t("网关")}
                </td>
                <td>
                  {t(e.text)}
                  {e.request_id && (
                    <small className="event-id" title={e.request_id}>
                      {e.request_id.slice(0, 8)}
                    </small>
                  )}
                </td>
              </tr>
            ))}
            {!rows.length && (
              <tr>
                <td colSpan={4}>
                  {t(
                    historical && !history
                      ? "当前未接入该机型的历史数据库"
                      : "当前筛选下没有日志",
                  )}
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}

const hardwareLabels = {
  matched: "登记硬件已匹配",
  absent: "等待登记硬件接入",
  ambiguous: "多个设备匹配同一登记",
  mismatch: "硬件身份不匹配",
  probe_error: "硬件探测失败",
  unknown: "等待硬件探测",
};

function Dashboard() {
  const algorithmsPage = window.location.pathname === "/algorithms";
  const t = useText();
  const { snapshot, connected, age } = useGateway();
  const [topologyOpen, setTopologyOpen] = useState(false);
  const [inlineTopology, setInlineTopology] = useState(
    () => window.matchMedia("(min-width: 1024px)").matches,
  );
  useEffect(() => {
    const layout = window.matchMedia("(min-width: 1024px)");
    const sync = () => setInlineTopology(layout.matches);
    sync();
    layout.addEventListener("change", sync);
    return () => layout.removeEventListener("change", sync);
  }, []);
  const showTopology = inlineTopology || topologyOpen;
  const [pending, setPending] = useState<string[]>([]);
  const [compactNav, setCompactNav] = useState(() => {
    try {
      const saved = localStorage.getItem("embsafe.nav");
      if (saved !== null) return saved === "compact";
    } catch {
      /* Storage may be disabled. */
    }
    return window.matchMedia("(max-width: 800px)").matches;
  });
  function toggleNavigation() {
    const next = !compactNav;
    setCompactNav(next);
    try {
      localStorage.setItem("embsafe.nav", next ? "compact" : "expanded");
    } catch {
      /* Keep the selection for this visit. */
    }
  }
  const [selected, select] = useState("");
  const devices = [
    ...(snapshot?.robots ?? []),
    ...(snapshot?.model_previews ?? []),
  ];
  const robot = devices.find((r) => r.id === selected) ?? devices[0];
  const preview = !!snapshot?.model_previews?.some((r) => r.id === robot?.id);
  const s =
    robot && snapshot && !preview
      ? deviceStatus(robot, snapshot, connected, age)
      : undefined;
  const demo = !!snapshot?.demo;
  const manufacturer = robot?.name.match(/^(Unitree|AgileX) (?=\S)/)?.[0];
  const mode = preview
    ? "机型预览"
    : demo
      ? "模拟模式"
      : s?.mixed
        ? "实机画面 · 模拟停机"
        : s?.rosOnly
          ? "真机 · 仅联锁 ROS cmd_vel"
          : s?.positionHold
            ? "真机 · PiPER 关节与夹爪联锁"
            : "真机模式";
  return (
    <div className="shell" data-nav={compactNav ? "compact" : "expanded"}>
      <aside className="sidebar" aria-label={t("设备")}>
        <div className="brand">
          <img className="brand-full" src="/embsafe-logo.png" alt="EMBSAFE" />
          <img className="brand-symbol" src="/embsafe-icon.png" alt="EMBSAFE" />
          <button
            type="button"
            className="nav-toggle"
            onClick={toggleNavigation}
            aria-controls="sidebar-navigation"
            aria-expanded={!compactNav}
            aria-label={compactNav ? t("展开导航") : t("收起导航")}
            title={compactNav ? t("展开导航") : t("收起导航")}
          >
            <Icon name="sidebar" />
          </button>
        </div>
        <div className="sidebar-content" id="sidebar-navigation">
          <div className="side-heading">
            {t(snapshot?.model_previews?.length ? "机器人机型" : "监控设备")}{" "}
            <span>{devices.length}</span>
          </div>
          <nav id="devices" aria-label={t("选择机器人")}>
            {devices.map((r) => (
              <button
                type="button"
                key={r.id}
                className="device"
                aria-current={r.id === robot?.id}
                aria-label={r.name}
                title={r.name + " · " + t(r.transport)}
                onClick={() => select(r.id)}
              >
                <span className="device-icon">
                  <Icon name={r.model} />
                </span>
                <span className="device-copy">
                  <strong>{r.name}</strong>
                  <small>
                    {t(
                      snapshot?.model_previews?.includes(r)
                        ? "机型预览"
                        : r.category,
                    )}
                  </small>
                </span>
                <i
                  aria-hidden="true"
                  className={r.stop ? "halted" : demo ? "simulated" : ""}
                />
              </button>
            ))}
          </nav>
          <nav className="sections" aria-label={t("工作区导航")}>
            <a
              href="/#overview-title"
              title={t("设备总览")}
              aria-label={t("设备总览")}
            >
              <Icon name="grid" />
              <span>{t("设备总览")}</span>
            </a>
            <a
              href="/#video-title"
              title={t("感知画面")}
              aria-label={t("感知画面")}
            >
              <Icon name="camera" />
              <span>{t("感知画面")}</span>
            </a>
            <a
              href="/#event-title"
              title={t("运行日志")}
              aria-label={t("运行日志")}
            >
              <Icon name="list" />
              <span>{t("运行日志")}</span>
            </a>
            <a href="/algorithms" title={t("安全算法")} aria-label={t("安全算法")} aria-current={algorithmsPage ? "page" : undefined}>
              <Icon name="shield" /><span>{t("安全算法")}</span>
            </a>
          </nav>
        </div>
        <div className="sidebar-bottom">
          <span className="footer-icon">
            <Icon name="network" />
          </span>
          <div>
            <strong>{t("安全箍网关")}</strong>
            <small>{t("控制协议 v1")}</small>
          </div>
        </div>
      </aside>
      <main>
        <header className="topbar">
          <span className="breadcrumb">
            <Icon name="grid" />
            {t("运行监控")} <span className="divider">/</span>{" "}
            <strong>{t(algorithmsPage ? "安全算法" : "设备总览")}</strong>
          </span>
          <div className="top-tags">
            {(!!snapshot?.model_previews?.length || snapshot?.public_demo) &&
              robot && (
                <Select
                  label={t("切换机型")}
                  value={robot.id}
                  onChange={select}
                  options={devices.map((r) => ({ value: r.id, label: r.name }))}
                />
              )}
            <a className="algorithm-shortcut account-trigger" href={algorithmsPage ? "/" : "/algorithms"}>{t(algorithmsPage ? "设备总览" : "安全算法")}</a>
            <LanguageSwitch />
            {snapshot?.user && <Account user={snapshot.user} />}
            {snapshot?.view_only && (
              <span className="pill neutral">{t("远程只读")}</span>
            )}
            {robot && (
              <span id="mode" className={"pill " + (demo ? "neutral" : "warn")}>
                {t(mode)}
              </span>
            )}
            <span
              id="connection"
              className={"connection" + (connected ? " online" : "")}
            >
              <i />
              {connected ? t(" 控制台在线") : t(" 网关连接中")}
            </span>
          </div>
        </header>
        <div className="content">
          {algorithmsPage ? <Algorithms robot={robot} /> : <>
          <section className="overview" aria-labelledby="overview-title">
            <div className="title-row">
              <div>
                <h1 id="overview-title">
                  {manufacturer && (
                    <span className="manufacturer">{manufacturer}</span>
                  )}
                  {robot
                    ? robot.name.slice(manufacturer?.length ?? 0)
                    : t("设备总览")}
                </h1>
                <p className="device-meta">
                  {robot ? (
                    <>
                      <span>{t(robot.category)}</span>
                      <span className="transport">{t(robot.transport)}</span>
                      {!preview && (!demo || robot.id !== robot.model) && (
                        <span>
                          {t("设备 ID")} <code>{robot.id}</code>
                        </span>
                      )}
                    </>
                  ) : (
                    t("等待网关连接")
                  )}
                  {robot && !demo && !preview && (
                    <span className="hardware-status" id="hardware-state">
                      {robot.hardware_state
                        ? t(hardwareLabels[robot.hardware_state])
                        : t("当前网关未报告硬件绑定")}
                    </span>
                  )}
                </p>
              </div>
              {!inlineTopology && s && robot && (
                <button
                  className="topology-toggle"
                  type="button"
                  aria-expanded={topologyOpen}
                  aria-controls="topology-detail"
                  onClick={() => setTopologyOpen(!topologyOpen)}
                >
                  <span className="mini-route" aria-hidden="true">
                    <Icon name="camera" />
                    <i data-active={s.topologyModes.camera === "live"} />
                    <Icon name="shield" />
                    <i data-active={s.control} />
                    <img src={"/models/" + robot.model + ".webp"} alt="" />
                  </span>
                  <span>{t("链路拓扑")}</span>
                  <span className="disclosure-arrow" aria-hidden="true" />
                </button>
              )}
              <div id="topology-detail" hidden={!showTopology || !robot}>
                {showTopology && s && robot && (
                  <Topology s={s} robot={robot} connected={connected} />
                )}
              </div>
            </div>
          </section>
          {preview && robot && (
            <section className="panel model-preview">
              <img src={"/models/" + robot.model + ".webp"} alt={robot.name} />
              <div>
                <h2>{t("机型预览")}</h2>
                <p>{t("此机型未接入当前公网入口，暂无实时状态和相机画面。")}</p>
              </div>
            </section>
          )}
          {s && robot && snapshot && (
            <>
              <div className="monitor">
                <Decision
                  robot={robot}
                  s={s}
                  connected={connected}
                  links={snapshot.links}
                >
                  {!snapshot.view_only && (
                    <Controls
                      key={robot.id}
                      status={s}
                      pending={pending}
                      setPending={setPending}
                      robot={robot}
                      demo={demo}
                      connected={connected}
                      scenarioReady={
                        !!(
                          s.control &&
                          snapshot.links.perception &&
                          s.camera &&
                          snapshot.links.last_sent_frame
                        )
                      }
                    />
                  )}
                </Decision>
                <Cameras
                  status={s}
                  connected={connected}
                  age={age}
                  sent={snapshot.links.last_sent_frame}
                />
              </div>
              <Events snapshot={snapshot} robot={robot} />
            </>
          )}
          </>}
          <footer>
            <span>{t("安全箍网关")}</span>
            <span>{t("软件停机需配合独立硬件急停回路")}</span>
          </footer>
        </div>
      </main>
    </div>
  );
}
createRoot(document.getElementById("root")!).render(
  <LanguageProvider>
    <Dashboard />
  </LanguageProvider>,
);
