import { useEffect, useRef, useState, type FormEvent } from "react";
import { useText } from "./language";
import { post } from "./gateway";

export interface User {
  username: string;
  display_name: string;
  email: string;
  organization: string;
  created_at: number;
  last_login: number | null;
}

export function Account({ user }: { user: User }) {
  const t = useText();
  const [open, setOpen] = useState(false);
  return (
    <>
      <button
        className="account-trigger"
        type="button"
        onClick={() => setOpen(true)}
        aria-label={t("个人信息")}
      >
        {user.display_name || user.username}
      </button>
      {open && <Profile user={user} close={() => setOpen(false)} />}
    </>
  );
}

function Profile({ user, close }: { user: User; close: () => void }) {
  const t = useText();
  const modal = useRef<HTMLDialogElement>(null);
  const [tab, setTab] = useState("profile");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    modal.current?.showModal();
  }, []);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data: Record<string, FormDataEntryValue> = {};
    new FormData(form).forEach((value, key) => {
      data[key] = value;
    });
    if (tab === "password" && data.new_password !== data.confirm_password) {
      setMessage("两次输入的新密码不一致");
      return;
    }
    setBusy(true);
    setMessage("");
    try {
      await post("account/" + tab, data);
      setMessage(
        tab === "profile" ? "个人资料已保存" : "密码已更新，其他登录会话已退出",
      );
      if (tab === "password") form.reset();
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "请求失败");
    } finally {
      setBusy(false);
    }
  }
  async function logout() {
    setBusy(true);
    try {
      await post("account/logout", {});
      location.replace("/");
    } catch {
      setMessage("退出失败，请重试");
      setBusy(false);
    }
  }
  const date = (stamp: number | null) =>
    stamp
      ? new Date(stamp * 1000).toLocaleString(document.documentElement.lang)
      : "—";
  return (
    <dialog
      className="account-dialog"
      ref={modal}
      onCancel={close}
      aria-labelledby="account-heading"
    >
      <div className="account-heading">
        <div>
          <small>EMBSAFE</small>
          <h2 id="account-heading">{t("个人信息")}</h2>
        </div>
        <button type="button" className="button secondary" onClick={close}>
          {t("关闭")}
        </button>
      </div>
      <div className="account-tabs" role="tablist" aria-label={t("账户设置")}>
        {[
          ["profile", "基本资料"],
          ["password", "修改密码"],
        ].map(([key, label]) => (
          <button
            key={key}
            type="button"
            role="tab"
            aria-selected={tab === key}
            disabled={busy}
            onClick={() => {
              setTab(key);
              setMessage("");
            }}
          >
            {t(label)}
          </button>
        ))}
      </div>
      <form key={tab} onSubmit={submit} className="account-form">
        {tab === "profile" ? (
          <>
            <label>
              {t("登录账号")}
              <input value={user.username} readOnly autoComplete="username" />
            </label>
            <label>
              {t("显示名称")}
              <input
                name="display_name"
                defaultValue={user.display_name}
                maxLength={60}
                required
                autoComplete="nickname"
              />
            </label>
            <label>
              {t("邮箱")}
              <input
                name="email"
                defaultValue={user.email}
                type="email"
                maxLength={160}
                autoComplete="email"
              />
            </label>
            <label>
              {t("所属组织")}
              <input
                name="organization"
                defaultValue={user.organization}
                maxLength={100}
                autoComplete="organization"
              />
            </label>
            <dl className="account-dates">
              <div>
                <dt>{t("创建时间")}</dt>
                <dd>{date(user.created_at)}</dd>
              </div>
              <div>
                <dt>{t("最近登录")}</dt>
                <dd>{date(user.last_login)}</dd>
              </div>
            </dl>
          </>
        ) : (
          <>
            <input
              type="text"
              value={user.username}
              autoComplete="username"
              hidden
              readOnly
            />
            <label>
              {t("当前密码")}
              <input
                name="current_password"
                type="password"
                autoComplete="current-password"
                required
                maxLength={128}
              />
            </label>
            <label>
              {t("新密码")}
              <input
                name="new_password"
                type="password"
                autoComplete="new-password"
                required
                minLength={12}
                maxLength={128}
              />
            </label>
            <small>{t("新密码须为 12 至 128 个字符")}</small>
            <label>
              {t("确认新密码")}
              <input
                name="confirm_password"
                type="password"
                autoComplete="new-password"
                required
                minLength={12}
                maxLength={128}
              />
            </label>
          </>
        )}
        <div className="account-actions">
          <button
            className="button secondary"
            type="button"
            disabled={busy}
            onClick={logout}
          >
            {t("退出登录")}
          </button>
          <button className="button account-save" type="submit" disabled={busy}>
            {t(busy ? "保存中" : "保存修改")}
          </button>
        </div>
      </form>
      {message && (
        <p className="account-message" role="status">
          {t(message)}
        </p>
      )}
    </dialog>
  );
}
