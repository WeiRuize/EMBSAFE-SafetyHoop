import { useEffect, useId, useRef, useState } from "react";
import { createPortal } from "react-dom";

interface Props {
  id?: string;
  label: string;
  value: string;
  options: { value: string; label: string }[];
  onChange: (value: string) => void;
}

export function Select({ id, label, value, options, onChange }: Props) {
  const listId = useId();
  const trigger = useRef<HTMLButtonElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  const [position, setPosition] = useState<{
    left: number;
    top: number;
    width: number;
  }>();
  const [active, setActive] = useState(0);
  const selected = Math.max(
    0,
    options.findIndex((option) => option.value === value),
  );
  function open() {
    const rect = trigger.current!.getBoundingClientRect();
    const width = Math.min(Math.max(rect.width, 180), innerWidth - 24);
    const height = Math.min(options.length * 44 + 12, innerHeight - 24);
    setActive(selected);
    setPosition({
      left: Math.max(12, Math.min(rect.left, innerWidth - width - 12)),
      top: rect.bottom + height + 6 <= innerHeight - 12 ? rect.bottom + 6 : Math.max(12, rect.top - height - 6),
      width,
    });
  }
  function choose(index: number) {
    onChange(options[index].value);
    setPosition(undefined);
    trigger.current?.focus();
  }
  useEffect(() => {
    if (!position) return;
    function close(event: PointerEvent) {
      const node = event.target as Node;
      if (!trigger.current?.contains(node) && !menu.current?.contains(node))
        setPosition(undefined);
    }
    const dismiss = (event: Event) => {
      if (event.target instanceof Node && menu.current?.contains(event.target)) return;
      setPosition(undefined);
    };
    document.addEventListener("pointerdown", close);
    window.addEventListener("resize", dismiss);
    window.addEventListener("wheel", dismiss, { passive: true });
    window.addEventListener("touchmove", dismiss, { passive: true });
    return () => {
      document.removeEventListener("pointerdown", close);
      window.removeEventListener("resize", dismiss);
      window.removeEventListener("wheel", dismiss);
      window.removeEventListener("touchmove", dismiss);
    };
  }, [position]);
  return (
    <>
      <button
        id={id}
        ref={trigger}
        type="button"
        className="glass-select"
        role="combobox"
        aria-label={label}
        aria-expanded={!!position}
        aria-controls={position ? listId : undefined}
        aria-haspopup="listbox"
        aria-activedescendant={position ? listId + "-" + active : undefined}
        onClick={() => (position ? setPosition(undefined) : open())}
        onKeyDown={(event) => {
          if (event.key === "Escape" || event.key === "Tab") {
            setPosition(undefined);
            return;
          }
          if (["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) {
            event.preventDefault();
            if (!position) open();
            else
              setActive(
                event.key === "Home"
                  ? 0
                  : event.key === "End"
                    ? options.length - 1
                    : (active +
                        (event.key === "ArrowDown" ? 1 : -1) +
                        options.length) %
                      options.length,
              );
          }
          if (position && (event.key === "Enter" || event.key === " ")) {
            event.preventDefault();
            choose(active);
          }
        }}
      >
        <span>{options[selected]?.label}</span>
        <span className="select-chevron" aria-hidden="true" />
      </button>
      {position &&
        createPortal(
          <div
            ref={menu}
            id={listId}
            role="listbox"
            aria-label={label}
            className="glass-options"
            style={{
              left: position.left,
              top: position.top,
              width: position.width,
              maxHeight: Math.max(80, innerHeight - position.top - 12),
            }}
          >
            {options.map((option, index) => (
              <div
                key={option.value}
                id={listId + "-" + index}
                role="option"
                aria-selected={option.value === value}
                className={active === index ? "active" : ""}
                onPointerMove={() => setActive(index)}
                onPointerDown={(e) => e.preventDefault()}
                onClick={() => choose(index)}
              >
                {option.label}
              </div>
            ))}
          </div>,
          document.body,
        )}
    </>
  );
}
