import { useEffect, useRef, useState, type FormEvent } from "react";
import { useText } from "./language";
import { Select } from "./Select";
import { post } from "./gateway";
import type { Robot } from "./protocol";

interface Algorithm {
  id: string;
  name: string;
  version: string;
  filename: string;
  model: string;
  size: number;
  sha256: string;
  uploaded_by: string;
  created_ms: number;
}
interface Library {
  algorithms: Algorithm[];
  selections: Record<string, { algorithm_id: string }>;
  writable: boolean;
}
const models = [
  { value: "all", label: "全部机型" },
  { value: "go2", label: "Unitree Go2" },
  { value: "g1d", label: "Unitree G1-D" },
  { value: "piper", label: "AgileX PiPER" },
  { value: "ranger-mini", label: "RANGER MINI V3" },
];

export function Algorithms({ robot }: { robot?: Robot }) {
  const t = useText();
  const [library, setLibrary] = useState<Library>();
  const [file, setFile] = useState<File>();
  const [model, setModel] = useState("all");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [dragging, setDragging] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const selected = library?.algorithms.find(
    (a) => a.id === library.selections[robot?.id ?? ""]?.algorithm_id,
  );
  const compatible = (a: Algorithm) =>
    !!robot && (a.model === "all" || a.model === robot.model);
  async function refresh() {
    const response = await fetch("/api/algorithms", { cache: "no-store" });
    if (!response.ok) throw new Error("算法列表加载失败，请刷新后重试");
    setLibrary(await response.json());
  }
  useEffect(() => {
    void refresh().catch((e) => setError(e.message));
  }, []);
  function chooseFile(next?: File) {
    setError("");
    setNotice("");
    if (
      next &&
      (!/\.(py|onnx|zip)$/i.test(next.name) ||
        next.size === 0 ||
        next.size > 20 * 1024 * 1024)
    ) {
      setFile(undefined);
      if (input.current) input.current.value = "";
      setError("请选择非空的 .py、.onnx 或 .zip 文件，最大 20 MB");
      return;
    }
    setFile(next);
  }
  async function upload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!file) {
      setError("请先选择算法文件");
      return;
    }
    const form = event.currentTarget;
    const data = new FormData(form);
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const query = new URLSearchParams({
        name: String(data.get("name")),
        version: String(data.get("version")),
        model,
        filename: file.name,
      });
      const response = await fetch("/api/algorithms?" + query, {
        method: "POST",
        body: file,
        headers: { "Content-Type": "application/octet-stream" },
      });
      if (!response.ok) {
        const result = await response.json().catch(() => ({}));
        throw new Error(result.error || "上传失败，请重试");
      }
      form.reset();
      setFile(undefined);
      setNotice("算法已上传，请在算法库中选择");
      await refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : "上传失败，请重试");
    } finally {
      setBusy(false);
    }
  }
  async function select(id: string | null) {
    if (!robot) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await post("algorithms/selection", {
        robot_id: robot.id,
        algorithm_id: id,
      });
      await refresh();
      setNotice(id ? "选择已保存，尚未接入算法执行" : "已清除算法选择");
    } catch (e) {
      setError(e instanceof Error ? e.message : "选择保存失败");
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="algorithms-page">
      <div className="algorithms-heading">
        <div>
          <p className="algorithms-eyebrow">ALGORITHM WORKSPACE</p>
          <h1>{t("安全算法")}</h1>
          <p>{t("管理算法文件，为不同机器人选择安全算法。")}</p>
        </div>
        <span className="pill neutral">{t("执行接口待接入")}</span>
      </div>
      <section
        className="algorithm-current panel"
        aria-label={t("当前算法配置")}
      >
        <div>
          <small>{t("当前机器人")}</small>
          <strong>{robot?.name ?? t("等待设备信息")}</strong>
        </div>
        <div>
          <small>{t("已选择算法")}</small>
          <strong>
            {selected ? `${selected.name} · ${selected.version}` : t("未选择")}
          </strong>
          <p>{t("仅保存配置，不改变当前联锁与停机行为。")}</p>
        </div>
        {selected && library?.writable && (
          <button
            className="button"
            disabled={busy}
            onClick={() => void select(null)}
          >
            {t("清除选择")}
          </button>
        )}
      </section>
      <div
        role="status"
        aria-live="polite"
        className={error ? "algorithm-notice error" : "algorithm-notice"}
        hidden={!notice && !error}
      >
        {t(error || notice)}
      </div>
      <div className="algorithm-workspace">
        <section className="panel algorithm-library">
          <header className="panel-head">
            <div>
              <h2>{t("算法库")}</h2>
              <p>{t("选择仅对当前机器人保存")}</p>
            </div>
            <span className="pill neutral">
              {library?.algorithms.length ?? "—"}
            </span>
          </header>
          <div className="algorithm-list">
            {!library && !error && (
              <div className="algorithm-empty">{t("正在加载算法库")}</div>
            )}
            {library?.algorithms.length === 0 && (
              <div className="algorithm-empty">
                <span>01 / UPLOAD</span>
                <h3>{t("上传第一个安全算法")}</h3>
                <p>{t("上传算法文件后，即可为当前机器人保存选择。")}</p>
              </div>
            )}
            {library?.algorithms.map((a) => (
              <article
                className="algorithm-card"
                key={a.id}
                data-selected={selected?.id === a.id}
              >
                <div className="algorithm-card-title">
                  <h3>{a.name}</h3>
                  <span className="pill neutral">{a.version}</span>
                </div>
                <p className="algorithm-filename">{a.filename}</p>
                <div className="algorithm-meta">
                  <span>
                    {t(
                      models.find((m) => m.value === a.model)?.label ?? a.model,
                    )}
                  </span>
                  <span>
                    {a.size < 1024
                      ? `${a.size} B`
                      : `${(a.size / 1024).toFixed(1)} KB`}
                  </span>
                  <span>{new Date(a.created_ms).toLocaleDateString()}</span>
                </div>
                <div className="algorithm-checksum" title={a.sha256}>
                  SHA-256 <code>{a.sha256.slice(0, 16)}…</code>
                </div>
                <div className="algorithm-card-bottom">
                  <small>
                    {t("上传者")} · {a.uploaded_by}
                  </small>
                  <button
                    className="button"
                    disabled={
                      busy ||
                      !library.writable ||
                      !compatible(a) ||
                      selected?.id === a.id
                    }
                    onClick={() => void select(a.id)}
                  >
                    {t(
                      selected?.id === a.id
                        ? "已选择"
                        : compatible(a)
                          ? "选择此算法"
                          : "不适用当前机型",
                    )}
                  </button>
                </div>
              </article>
            ))}
          </div>
        </section>
        <section className="panel algorithm-upload">
          <header className="panel-head">
            <div>
              <h2>{t("上传算法")}</h2>
              <p>{t("文件与配置持久化保存")}</p>
            </div>
          </header>
          <form onSubmit={upload}>
            <fieldset disabled={busy || !library?.writable}>
              <label
                className="algorithm-drop"
                data-dragging={dragging}
                onDragOver={(e) => {
                  e.preventDefault();
                  setDragging(true);
                }}
                onDragLeave={() => setDragging(false)}
                onDrop={(e) => {
                  e.preventDefault();
                  setDragging(false);
                  if (!busy && library?.writable)
                    chooseFile(e.dataTransfer.files[0]);
                }}
              >
                <strong>{file?.name ?? t("点击选择或拖入算法文件")}</strong>
                <span>.py / .onnx / .zip · {t("最大 20 MB")}</span>
                <input
                  ref={input}
                  aria-label={t("算法文件")}
                  type="file"
                  accept=".py,.onnx,.zip"
                  onChange={(e) => chooseFile(e.target.files?.[0])}
                />
              </label>
              <label>
                {t("算法名称")}
                <input
                  name="name"
                  required
                  maxLength={120}
                  placeholder={t("例如：人体接近检测")}
                />
              </label>
              <label>
                {t("版本")}
                <input
                  name="version"
                  required
                  maxLength={120}
                  placeholder="1.0.0"
                />
              </label>
              <div className="algorithm-model">
                <span>{t("适用机型")}</span>
                <Select
                  label={t("适用机型")}
                  value={model}
                  onChange={setModel}
                  options={models.map((m) => ({ ...m, label: t(m.label) }))}
                />
              </div>
              <button
                className="button primary"
                type="submit"
                disabled={!file || busy || !library?.writable}
              >
                {t(busy ? "处理中" : "上传至算法库")}
              </button>
            </fieldset>
            <p className="algorithm-note">
              {t("上传仅存档；不会执行代码、加载模型或解压文件。")}
            </p>
            {library && !library.writable && (
              <p className="algorithm-note">{t("当前入口只读")}</p>
            )}
          </form>
        </section>
      </div>
    </div>
  );
}
