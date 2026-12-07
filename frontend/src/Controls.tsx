import { LanguageSwitch, useText } from "./language";
import { useEffect, useRef, useState } from "react";
import { sendAction, type Action } from "./gateway";
import { Icon } from "./Icon";
import type { Robot } from "./protocol";
import type { DeviceStatus } from "./status";

type Dialog =
  | { kind: "stop"; takeover: boolean }
  | { kind: "release"; requestId: string };
interface Props {
  robot: Robot;
  status: DeviceStatus;
  demo: boolean;
  connected: boolean;
  scenarioReady: boolean;
  pending: string[];
  setPending: React.Dispatch<React.SetStateAction<string[]>>;
}
export function Controls({
  robot,
  status: s,
  connected,
  demo,
  scenarioReady,
  pending,
  setPending,
}: Props) {
  const t = useText();
  const [dialog, setDialog] = useState<Dialog | null>(null);
  const stopping = pending.includes("stop:" + robot.id);
  const writing = pending.includes("write:" + robot.id);
  const [notice, setNotice] = useState<{
    message: string;
    tone: string;
  } | null>(null);
  const modal = useRef<HTMLDialogElement>(null);
  const requestId = robot.interlock?.request_id;
  const takeover = !!(
    robot.motion_capabilities?.takeover &&
    s.motion?.control_mode === 2 &&
    s.motion.teach_status === 2
  );
  const stopDisabled =
    stopping ||
    !connected ||
    robot.chassis_feedback?.status === "unconfigured" ||
    robot.stop?.state === "pending";
  const releaseDisabled =
    writing ||
    stopping ||
    !connected ||
    s.feedbackUnavailable ||
    s.needsRecheck ||
    s.lock.phase !== "locked" ||
    !requestId;
  const label = s.mixed
    ? "模拟软件停机"
    : s.rosOnly
      ? "锁定 ROS 运动"
      : s.positionHold
        ? "保持姿势并锁定"
        : s.lock.phase === "unavailable"
          ? "软件停走"
          : "软件急停";

  useEffect(() => {
    if (!dialog) return;
    if (
      !connected ||
      (dialog.kind === "release" &&
        (dialog.requestId !== requestId || releaseDisabled)) ||
      (dialog.kind === "stop" && dialog.takeover !== takeover)
    ) {
      setDialog(null);
      return;
    }
    if (!modal.current?.open) modal.current?.showModal();
  }, [dialog, connected, requestId, releaseDisabled, takeover]);
  useEffect(() => {
    if (!notice) return;
    const id = setTimeout(() => setNotice(null), 4500);
    return () => clearTimeout(id);
  }, [notice]);
  async function run(
    kind: Action,
    fields: Parameters<typeof sendAction>[2] = {},
  ) {
    const key = (kind === "stop" ? "stop:" : "write:") + robot.id;
    setPending((keys) => [...keys, key]);
    try {
      await sendAction(kind, robot.id, fields);
      const messages = {
        stop: fields.takeover
          ? "已请求接管 CAN，等待保持姿势回执"
          : "网关已受理，等待执行回执",
        scenario: "模拟场景已提交",
        recheck: "已确认停稳，可人工审核放行",
        release: "审核已放行，等待新的操作指令",
      };
      setNotice({ message: messages[kind], tone: "good" });
    } catch (error) {
      setNotice({
        message: error instanceof Error ? error.message : "请求失败",
        tone: "critical",
      });
    } finally {
      setPending((keys) => keys.filter((entry) => entry !== key));
    }
  }
  const mode = s.motion?.control_mode;
  const modeText =
    mode === 0
      ? "待机"
      : mode === 1
        ? "CAN 控制"
        : mode === 2
          ? s.motion?.teach_status === 2
            ? "示教已结束，等待确认接管 CAN"
            : "示教中"
          : "等待反馈";
  return (
    <>
      <div className="actions">
        <button
          id="stop"
          className="button danger"
          disabled={stopDisabled}
          onClick={() => setDialog({ kind: "stop", takeover })}
        >
          <Icon name="stop" />
          {t(label)}
        </button>
        <button
          id="release"
          className="button secondary"
          disabled={!!releaseDisabled}
          onClick={() => requestId && setDialog({ kind: "release", requestId })}
        >
          {t("人工审核放行")}{" "}
        </button>
        {s.canRecheck && (
          <button
            id="recheck"
            className="button secondary"
            disabled={writing || stopping || !connected}
            onClick={() =>
              requestId && run("recheck", { request_id: requestId })
            }
          >
            {s.positionHold ? t("复核保持状态") : t("复核停稳")}
          </button>
        )}
        {demo && (
          <button
            id="scenario"
            className="button secondary"
            disabled={writing || stopping || !scenarioReady || stopDisabled}
            onClick={() => run("scenario")}
          >
            <Icon name="flash" />
            {t("模拟入侵")}{" "}
          </button>
        )}
      </div>
      {s.positionHold && (
        <p className="title-description">
          {t("主控模式 ·")} {t(modeText)}
        </p>
      )}
      {s.limitState && (
        <p className="title-description" role="status">
          {t(s.limitState)}
        </p>
      )}
      {(s.motionHint || s.canRecheck) && (
        <p className="title-description" role="status">
          {t(s.motionHint) ||
            (s.positionHold
              ? t(
                  "复核会检查六轴使能和停稳。若当前记录来自旧版急停，需现场恢复后重新保持姿势。",
                )
              : t("确认实车停稳后，复核当前锁定。"))}
        </p>
      )}
      {notice && (
        <div id="notice" className={"notice " + notice.tone} role="status">
          {t(notice.message)}
        </div>
      )}
      {dialog && (
        <dialog
          ref={modal}
          id={dialog.kind + "-dialog"}
          onCancel={() => setDialog(null)}
        >
          <form
            id={dialog.kind + "-form"}
            onSubmit={(event) => {
              event.preventDefault();
              const data = new FormData(event.currentTarget);
              if (
                dialog.kind === "stop" &&
                !stopDisabled &&
                dialog.takeover === takeover
              ) {
                void run(
                  "stop",
                  takeover
                    ? { takeover: true, confirmed: data.has("confirmed") }
                    : {},
                );
              } else if (
                dialog.kind === "release" &&
                !releaseDisabled &&
                requestId === dialog.requestId
              ) {
                const note = String(data.get("note") ?? "").trim();
                if (!note) {
                  event.currentTarget.querySelector("textarea")?.focus();
                  return;
                }
                void run("release", {
                  request_id: requestId,
                  note,
                  confirmed: data.has("confirmed"),
                  limit_motion: robot.motion_capabilities?.linear_limit_mm_s
                    ? data.has("limit")
                    : undefined,
                });
              }
              setDialog(null);
            }}
          >
            <div className="dialog-heading">
              <h2>
                {dialog.kind === "release"
                  ? t("人工审核放行")
                  : takeover
                    ? t("接管 CAN 并保持姿势")
                    : s.positionHold
                      ? t("保持姿势并锁定")
                      : t("发送软件停机")}
              </h2>
              <LanguageSwitch />
            </div>
            <p>
              {t("目标设备")} <strong>{robot.name}</strong>
              {dialog.kind === "release" &&
                t("。放行后由操作员重新发出新的运动指令。")}
            </p>
            {dialog.kind === "release" ? (
              <>
                {s.rosOnly && (
                  <p>{t("先发送新的 ROS 零速指令，再发出新的运动指令。")}</p>
                )}
                {s.positionHold && (
                  <p>
                    {t(
                      "审核通过后机械臂继续保持当前位置，控制程序获取新的运动许可后才能发送新指令。",
                    )}
                  </p>
                )}
                {!!robot.motion_capabilities?.linear_limit_mm_s && (
                  <label className="review-check">
                    <input
                      id="review-limit"
                      name="limit"
                      type="checkbox"
                      defaultChecked={s.motion?.linear_limit_prepared}
                    />
                    {t("本次前移上限 10 mm/s")}{" "}
                  </label>
                )}
                <label className="review-note">
                  {t("审核原因")}{" "}
                  <textarea
                    id="review-note"
                    name="note"
                    maxLength={160}
                    rows={3}
                    required
                  />
                </label>
                <label className="review-check">
                  <input
                    id="review-confirmed"
                    type="checkbox"
                    name="confirmed"
                    required
                  />
                  {s.positionHold
                    ? t("已确认现场安全、机械臂保持姿势且停稳")
                    : t("已确认现场安全、设备停稳、遥控器回中")}
                </label>
              </>
            ) : (
              takeover && (
                <label className="review-check">
                  <input
                    id="takeover-confirmed"
                    name="confirmed"
                    type="checkbox"
                    required
                  />
                  {t(
                    "我已结束示教录制，确认机械臂已停稳、工作区内无人，且独立急停可用。",
                  )}
                </label>
              )
            )}
            <div className="actions">
              <button
                type="button"
                autoFocus
                className="button secondary"
                onClick={() => setDialog(null)}
              >
                {t("取消")}{" "}
              </button>
              <button
                id={dialog.kind + "-confirm"}
                type="submit"
                className={
                  "button " +
                  (dialog.kind === "release" ? "secondary" : "danger")
                }
              >
                {dialog.kind === "release"
                  ? t("确认放行")
                  : takeover
                    ? t("确认接管")
                    : t("确认停机")}
              </button>
            </div>
          </form>
        </dialog>
      )}
    </>
  );
}
