import { useText } from "./language";
import { useEffect, useRef, useState } from "react";
import type { Camera } from "./protocol";
import type { DeviceStatus } from "./status";
import { Icon } from "./Icon";

function CameraCard({
  camera,
  active,
  age,
}: {
  camera: Camera;
  active: boolean;
  age: number;
}) {
  const t = useText();
  const { id, label, primary, frame } = camera;
  const [failed, setFailed] = useState(false);
  const [ready, setReady] = useState(false);
  const image = useRef<HTMLImageElement>(null);
  const pending = useRef(false);
  const previous = useRef("");
  useEffect(() => {
    if (!image.current) return;
    if (!active || !frame) {
      image.current.removeAttribute("src");
      pending.current = false;
      previous.current = "";
      setReady(false);
      setFailed(false);
      return;
    }
    const key = frame.simulated ? id : frame.frame_id;
    if (pending.current || previous.current === key) return;
    previous.current = key;
    pending.current = true;
    const query = new URLSearchParams({ frame: frame.frame_id });
    if (!camera.legacy) query.set("camera", id);
    image.current.src = "/api/frame.jpg?" + query;
  }, [active, frame, camera.legacy, id, age]);
  return (
    <article className="camera-card">
      <header>
        <strong>{t(label)}</strong>
        <span className={"pill " + (active ? "good" : "warn")}>
          {active
            ? frame?.simulated
              ? t("模拟")
              : t("实时")
            : frame
              ? t("中断")
              : t("等待")}
        </span>
      </header>
      <div className="screen">
        <img
          ref={image}
          alt={t(label) + t("画面")}
          hidden={!active || !ready}
          onLoad={() => {
            pending.current = false;
            setReady(true);
            setFailed(false);
          }}
          onError={() => {
            pending.current = false;
            previous.current = "";
            setReady(false);
            setFailed(true);
          }}
        />
        <div className="screen-empty" hidden={active && ready}>
          {failed
            ? t("画面暂不可用")
            : active
              ? t("正在加载画面")
              : frame
                ? t("画面连接中断")
                : t("等待相机帧")}
        </div>
      </div>
      <small>
        <span>{primary ? t("算法输入") : t("监看")}</span>
        <span>
          {active && frame
            ? `${frame.fps.toFixed(1)} FPS · ${Math.round(frame.age_ms + age)} ms`
            : "—"}
        </span>
      </small>
    </article>
  );
}

export function Cameras({
  status,
  connected,
  age,
  sent,
}: {
  status: DeviceStatus;
  connected: boolean;
  age: number;
  sent?: string | null;
}) {
  const t = useText();
  const { cameras, primary, frame, camera, control } = status;
  const isLive = (c: Camera) =>
    Boolean(connected && c.frame && c.frame.age_ms + age < 2000);
  const online = cameras.filter(isLive).length;
  return (
    <section className="panel video-panel" aria-labelledby="video-title">
      <div className="panel-head">
        <div className="panel-title">
          <Icon name="camera" />
          <div>
            <h2 id="video-title">{t("感知画面")}</h2>
            <p>
              {primary ? t("算法输入 · ") + t(primary.label) : t("设备相机")}
            </p>
          </div>
        </div>
        <span
          id="feed-status"
          className={
            "pill " + (online && online === cameras.length ? "good" : "warn")
          }
        >
          {cameras.length
            ? `${online} / ${cameras.length} ${t("路在线")}`
            : t("暂无相机")}
        </span>
      </div>
      <div id="camera-grid" className="camera-grid">
        {cameras.map((c) => (
          <CameraCard key={c.id} camera={c} active={isLive(c)} age={age} />
        ))}
      </div>
      {!cameras.length && <p className="camera-empty">{t("暂无相机配置")}</p>}
      {primary && (
        <div id="feed-footer" className="feed-footer">
          <span>
            <Icon name="stack" />
            {frame ? t("帧 #") + String(frame.seq).padStart(5, "0") : t("帧 —")}
          </span>
          <span>
            {camera && control && sent
              ? t("已发送 #") + sent.split(":").at(-1)
              : t("待转发")}
          </span>
          <span>
            {camera && frame ? Math.round(frame.age_ms + age) + " ms" : "— ms"}
          </span>
        </div>
      )}
    </section>
  );
}
