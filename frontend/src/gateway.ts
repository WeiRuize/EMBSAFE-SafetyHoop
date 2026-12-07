import { useEffect, useState } from "react";
import type { Snapshot } from "./protocol";

export function useGateway() {
  const [snapshot, setSnapshot] = useState<Snapshot>();
  const [connected, setConnected] = useState(false);
  const [receivedAt, setReceivedAt] = useState(0);
  const [now, setNow] = useState(0);
  useEffect(() => {
    const url = new URL("/ws/dashboard", location.href);
    url.protocol = location.protocol === "https:" ? "wss:" : "ws:";
    let socket: WebSocket | undefined;
    let retry: number;
    let closed = false;
    let latest = 0;
    function received(next: Snapshot) {
      if (closed) return;
      latest = performance.now();
      setReceivedAt(latest);
      setNow(latest);
      setSnapshot(next);
      setConnected(true);
    }
    async function pollViewer() {
      if (closed) return;
      try {
        const response = await fetch("/api/viewer/snapshot", {
          cache: "no-store",
          signal: AbortSignal.timeout(2500),
        });
        if (response.status === 401 && !closed) {
          location.replace("/");
          return;
        }
        if (!response.ok) throw new Error();
        const snapshot: Snapshot = await response.json();
        if (!snapshot.view_only && !(snapshot.public_demo && snapshot.demo))
          throw new Error();
        received(snapshot);
      } catch {
        if (!closed) setConnected(false);
      }
      if (!closed) retry = window.setTimeout(pollViewer, 1000);
    }
    function connect() {
      latest = performance.now();
      socket = new WebSocket(url);
      socket.onmessage = ({ data }) => received(JSON.parse(data));
      socket.onclose = () => {
        if (closed) return;
        setConnected(false);
        retry = window.setTimeout(connect, 1000);
      };
    }
    if (document.documentElement.hasAttribute("data-view-only"))
      void pollViewer();
    else connect();
    const timer = window.setInterval(() => {
      const stamp = performance.now();
      setNow(stamp);
      if (socket?.readyState === WebSocket.OPEN && stamp - latest > 2500)
        socket.close();
    }, 500);
    return () => {
      closed = true;
      clearInterval(timer);
      clearTimeout(retry);
      socket?.close();
    };
  }, []);
  return { snapshot, connected, age: Math.max(0, now - receivedAt) };
}

export type Action = "stop" | "release" | "scenario" | "recheck";
interface Fields {
  request_id?: string;
  takeover?: boolean;
  confirmed?: boolean;
  limit_motion?: boolean;
  note?: string;
}
export async function post(path: string, payload: object) {
  let response: Response;
  try {
    response = await fetch("/api/" + path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      signal: AbortSignal.timeout(path === "release" ? 11000 : 5000),
    });
  } catch (error) {
    if (
      error instanceof DOMException &&
      ["TimeoutError", "AbortError"].includes(error.name)
    )
      throw new Error("请求超时，请查看执行回执");
    if (error instanceof TypeError) throw new Error("无法连接网关");
    throw error;
  }
  const result = await response.json().catch(() => ({}));
  if (!response.ok)
    throw new Error(result.error || "请求返回 " + response.status);
  return result;
}
export async function sendAction(
  kind: Action,
  id: string,
  fields: Fields = {},
) {
  const payload = { robot_id: id, ...fields };
  if (kind === "stop" || kind === "release") {
    if (kind === "stop") payload.request_id = crypto.randomUUID();
    const challenge =
      kind === "release"
        ? {
            robot_id: id,
            request_id: fields.request_id,
            limit_motion: fields.limit_motion,
          }
        : payload;
    const { nonce } = await post(kind + "-challenge", challenge);
    await post(kind, { ...payload, nonce });
  } else {
    await post(kind, payload);
  }
}
