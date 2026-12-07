import {
  createContext,
  useContext,
  useEffect,
  useState,
  type ReactNode,
} from "react";
import { english } from "./messages";

type Language = "zh-CN" | "en";
const Locale = createContext<{
  language: Language;
  select: (value: Language) => void;
}>({
  language: "zh-CN",
  select: () => {},
});

export function LanguageProvider({ children }: { children: ReactNode }) {
  const [language, select] = useState<Language>(() => {
    try {
      return localStorage.getItem("embsafe.language") === "en" ? "en" : "zh-CN";
    } catch {
      return "zh-CN";
    }
  });
  useEffect(() => {
    document.documentElement.lang = language;
    document.title =
      language === "en"
        ? "EMBSAFE · Robot Safety Console"
        : "EMBSAFE 安全箍 · 机器人安全控制台";
    try {
      localStorage.setItem("embsafe.language", language);
    } catch {
      /* Storage is optional. */
    }
  }, [language]);
  return (
    <Locale.Provider value={{ language, select }}>{children}</Locale.Provider>
  );
}

export function LanguageSwitch() {
  const { language, select } = useContext(Locale);
  return (
    <div
      className="language-switch"
      role="group"
      aria-label={language === "en" ? "Language" : "界面语言"}
    >
      <button
        type="button"
        lang="zh-CN"
        aria-label="中文"
        aria-pressed={language === "zh-CN"}
        onClick={() => select("zh-CN")}
      >
        中文
      </button>
      <button
        type="button"
        lang="en"
        aria-label="English"
        aria-pressed={language === "en"}
        onClick={() => select("en")}
      >
        EN
      </button>
    </div>
  );
}
export function useText() {
  return useContext(Locale).language === "en"
    ? english
    : (s?: string | null) => s ?? "";
}
